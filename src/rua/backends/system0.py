"""Versioned R34 telemetry, one socket writer and an optional command host."""

from __future__ import annotations

import hashlib
import os
import socket
import struct
import threading
import time
import uuid
from pathlib import Path

from rua.backends.admission import PriorArm, before_write, stance_failures
from rua.backends.go2x5_wire import FrameError, SafetyStop, receive_frame
from rua.harness.receipts import Journal, Unresolved, Withdrawn

COMMAND = struct.Struct("<12d")


class System0Session:
    """Holds the plant credential. Only a validated, pending action can reach send()."""

    def __init__(
        self,
        channel: socket.socket,
        credential: int,
        folder: Path,
        *,
        async_rt=False,
        delay_ms=0,
        scheduler="R0",
    ):
        self.channel = channel
        self._credential = credential
        self.folder = folder
        self.session_id = uuid.uuid4().hex
        self.peer_eof = False
        self.async_rt = async_rt
        self.delay_ms = delay_ms
        if (
            scheduler not in ("R0", "R1")
            or (scheduler == "R1" and not async_rt)
            or not 0 <= delay_ms <= 10000
        ):
            raise ValueError("invalid schedule")
        self.scheduler = scheduler
        self._interrupt = threading.Event()
        self._permit_owner = None
        self.checks = {}
        self.initial_owner = None
        self.visibility_ns = []
        self.observed = []
        self.fences = []
        self.terminal_ns = None
        self.terminal_cause = None
        self._permit_ns = None
        self.withdrawn = {}
        self._prior_arm = None
        self.host = None
        self._owner = "direct"
        self._pending = None
        self._bound = False
        self._revoked = False
        self.terminal = None
        self.previous = -1
        self._clock = -1.0
        self._epoch = -1
        self.latest = None
        self.rows = []
        self.decisions = []
        self.sent = {}
        self.revocation = {}
        self.cv = threading.Condition()
        self.thread = None
        self.journal = None
        channel.settimeout(60.0)

    def bind(self, task_id):
        if self._bound:
            raise RuntimeError("session already assigned")
        self._bound = True
        self.task_id = task_id
        with (self.folder / "receipts.sqlite").open("xb"):
            pass
        self.journal = Journal(self.folder / "receipts.sqlite", self.session_id)
        if self.journal.entries():
            raise Unresolved("existing task, reconcile first")
        if self.host:
            self._owner = self.host.owner
        self.initial_owner = self._owner
        if self.async_rt:
            self.thread = threading.Thread(target=self._drain, daemon=True)
            self.thread.start()

    def _read(self):
        try:
            row = receive_frame(self.channel, 34)
        except SafetyStop as stop:
            return stop.row, time.monotonic_ns()
        arrived = time.monotonic_ns()
        tick = int(row[0])
        if (
            row[0] != tick
            or tick <= self.previous
            or row[1] <= self._clock
            or row[5] < self._epoch
            or (not self.async_rt and tick != self.previous + 1)
        ):
            raise FrameError("invalid tick sequence")
        if self.previous < 0:
            self.channel.settimeout(8.0)
        self.previous = tick
        self._clock, self._epoch = row[1], row[5]
        return row, arrived

    def _publish(self, sample):
        # Called under cv. Arrival can precede publication if a send is
        # holding the lock. Only published frames are available to a voter.
        row, arrival = sample
        visible = time.monotonic_ns()
        if arrival > visible or (
            self.rows and (arrival < self.rows[-1][1] or visible <= self.visibility_ns[-1])
        ):
            raise FrameError("feedback clock regression")
        if self._prior_arm:
            self._prior_arm = self._prior_arm.observe(row, arrival)
        self.latest = sample
        self.rows.append(sample)
        self.visibility_ns.append(visible)
        self.cv.notify_all()

    def _end(self, exc):
        with self.cv:
            self.terminal = exc
            self.peer_eof = isinstance(exc, EOFError)
            self.terminal_ns = time.monotonic_ns()
            self.terminal_cause = str(exc) if isinstance(exc, FrameError) else type(exc).__name__
            self.cv.notify_all()

    def _drain(self):
        try:
            while True:
                sample = self._read()
                with self.cv:
                    self._publish(sample)
                if sample[0][29]:
                    return
        except Exception as exc:
            self._end(exc)

    def observe(self):
        if not self.async_rt:
            try:
                sample = self._read()
                with self.cv:
                    self._publish(sample)
            except Exception as exc:
                self._end(exc)
                raise
        with self.cv:
            if not self.cv.wait_for(
                lambda: self.latest is not None or self.terminal is not None,
                timeout=8.0 if self.rows else 60.0,
            ):
                raise TimeoutError
            if self.latest is None:
                raise self.terminal
            row, self.arrival = self.latest
            self.latest = None
            self.observed.append((int(row[0]), self.arrival, time.monotonic_ns()))
            self.frame = row
            return row

    def _pack(self, p):
        return COMMAND.pack(*p[:8], self._credential, *p[9:])

    def _wait_before_write(self):
        # Event wakes on cancellation. Neither the feedback nor the authority
        # lock is held over delay, XR RPC or a policy evaluation.
        if self.delay_ms:
            self._interrupt.wait(self.delay_ms * 0.001)

    def _vote(self, p, owner, permit_ns, wait_start=None, wait_end=None, *, stage="writer"):
        """Sample under the same lock as publication, authorization, fence and write."""
        cid = int(p[1])
        last, arrival = self.rows[-1]
        now = time.monotonic_ns()
        prior = self._prior_arm
        host_owner = self.host.owner if self.host else None
        rev = self.revocation
        authorized = (
            not self._revoked and self._owner == owner and (not self.host or host_owner == owner)
        )
        gate = self.checks[cid] = dict(
            cid=cid,
            op=int(p[0]),
            session_id=self.session_id,
            task_id=self.task_id,
            proposal_tick=self._proposal_tick,
            latest_tick=int(last[0]),
            sensor_age_ms=(last[1] - last[2]) * 1000,
            frame_advance_ms=(last[0] - self._proposal_tick) * 10,
            latest_wall_age_ms=(now - arrival) / 1e6,
            arrival_ns=arrival,
            visible_ns=self.visibility_ns[-1],
            owner=owner,
            active_owner=self._owner,
            host_owner=host_owner,
            epoch=int(p[2]),
            current_epoch=int(last[5]),
            gate_ns=now,
            wait_start_ns=wait_start,
            wait_end_ns=wait_end,
            permit_ns=permit_ns,
            authorized=authorized,
            locked=True,
            stage=stage,
            fence_ns=rev.get("fence_ns"),
            stop_only=bool(rev.get("new_owner")),
            terminal_ns=self.terminal_ns,
            terminal_cause=self.terminal_cause,
            prior_id=prior.request if prior else None,
            prior_seen=prior.seen if prior else None,
            seen_tick=prior.seen_tick if prior else None,
            sim_s=last[1],
            capture_s=last[2],
            control_mode=last[4],
            active_cmd=last[6],
            arm_busy=last[7],
            walk_busy=last[38],
            protection=last[29],
            feet=last[28],
            settled=last[45],
            speed=last[43],
            yaw_rate=last[41],
            stance_failed=stance_failures(last),
            packet_sha256=hashlib.sha256(COMMAND.pack(*p[:8], 0, *p[9:])).hexdigest(),
            state="unknown",
        )
        reason = None
        if last[29]:
            reason = "protected"
        elif self._revoked or owner != self._owner:
            reason = "owner_fenced"
        elif self.host and host_owner != owner:
            reason = "host_owner_changed"
        elif self.terminal or self.peer_eof:
            reason = "terminal_before_send"
        elif stage == "no_callback":
            reason = "no_callback"
        elif (
            arrival > now
            or arrival < self.arrival
            or self.visibility_ns[-1] > now
            or last[0] < self._proposal_tick
            or not (
                self.observed[-1][2]
                <= self.decisions[-1][2]
                <= permit_ns
                <= wait_start
                <= wait_end
                <= now
            )
        ):
            reason = "clock_regression"
        elif rev:
            if rev.get("released"):
                reason = "already_released"
            elif rev.get("new_owner") != owner:
                reason = "owner_fenced"
            elif p[0] != (4 if "stop_epoch" in rev else 2):
                reason = "stop_only"
            elif p[0] == 4 and p[2] != rev["stop_epoch"] + 1:
                reason = "release_epoch"
        for scheduler, key in (("R0", "r0"), ("R1", "r1")):
            vote = reason
            if not vote:
                try:
                    before_write(
                        last,
                        p,
                        scheduler=scheduler,
                        prior=prior,
                        frame_age_ns=now - arrival,
                        async_rt=self.async_rt,
                    )
                except Unresolved as exc:
                    vote = str(exc)
            gate[key] = vote or "allow"
        gate["reason"] = gate[self.scheduler.lower()]
        return gate["reason"]

    def _write(self, raw):
        with self.cv:
            if raw != self._pending or self._pending is None:
                raise PermissionError("no live send permit")
            self._pending = None
            owner = self._permit_owner
            permit_ns = self._permit_ns
            self._permit_owner = None
            self._permit_ns = None
        wait_start = time.monotonic_ns()
        self._wait_before_write()
        wait_end = time.monotonic_ns()
        p = COMMAND.unpack(raw)
        cid = int(p[1])
        with self.cv:
            if owner is None or p[8] != self._credential or cid in self.sent:
                raise Unresolved("invalid write permit")
            reason = self._vote(p, owner, permit_ns, wait_start, wait_end)
            if reason != "allow":
                raise Withdrawn(reason)
            ns = time.monotonic_ns()
            # Positive timeout sockets are nonblocking at the fd level. Do not
            # perform Python's timeout poll while serializing fence and send.
            if isinstance(self.channel, socket.socket):
                size = os.write(self.channel.fileno(), raw)
            else:
                size = self.channel.send(raw)
            if size != len(raw):
                return False
            self.sent[cid] = dict(
                send_ns=ns, end_ns=time.monotonic_ns(), latest_tick=int(self.rows[-1][0][0])
            )
            if self.revocation and p[0] == 4:
                self.revocation["released"] = True
            if self.revocation and p[0] == 2:
                self.revocation["stop_epoch"] = int(p[2])
            if p[0] == 1:
                self._prior_arm = PriorArm(cid, int(p[2]), int(self.rows[-1][0][0]), write_ns=ns)
            return True

    def dispatch_callback(self, raw: bytes) -> bool:
        return self._write(raw)

    def _idle(self):
        if not self.async_rt and self.channel.send(self._pack((0.0,) * 12)) != COMMAND.size:
            raise OSError("short idle")

    def propose(self, row, packet, phase):
        if row is not self.frame or not self._bound:
            raise ValueError("observation mismatch")
        self.frame = None
        tick = int(row[0])
        self.decisions.append((tick, self.arrival, time.monotonic_ns(), phase, tuple(packet)))
        if packet[0] == 0:
            self._idle()
            return
        cid = int(packet[1])
        with self.cv:
            owner = self._owner
            self._proposal_tick = tick

        def send():
            raw = self._pack(packet)
            with self.cv:
                if self._revoked or owner != self._owner:
                    raise Withdrawn(self._vote(packet, owner, None, stage="before_permit"))
                if self._pending is not None:
                    raise Unresolved("dispatch in progress")
                self._pending = raw
                self._permit_owner = owner
                self._permit_ns = time.monotonic_ns()
            try:
                ok = self.host.submit(raw) if self.host else self._write(raw)
                return ok is True and cid in self.sent
            except Withdrawn as exc:
                if cid in self.sent:
                    raise Unresolved("possible send cannot be withdrawn") from exc
                raise
            finally:
                with self.cv:
                    self._pending = None
                    self._permit_owner = None
                    self._permit_ns = None

        try:
            result = self.journal.issue(
                packet,
                owner=owner,
                epoch=int(row[5]),
                tick=tick,
                send=send,
                retired_owner=self.revocation.get("old_owner")
                if owner == self.revocation.get("new_owner")
                else None,
            )
        except Withdrawn as exc:
            self.withdrawn[cid] = dict(
                reason=str(exc), tick=tick, owner=owner, epoch=int(row[5]), ns=time.monotonic_ns()
            )
            if cid in self.checks:
                self.checks[cid]["state"] = "withdrawn"
            if not self.terminal and not self.peer_eof and str(exc) != "protected":
                self._idle()
            raise
        finally:
            if cid not in self.checks:
                with self.cv:
                    self._vote(packet, owner, None, stage="no_callback")
        if result != "sent":
            raise Unresolved("unexpected duplicate proposal")
        self.checks[cid]["state"] = "sent"

    def request_fence(self):
        requested = time.monotonic_ns()
        with self.cv:
            if self.revocation:
                return
            self._revoked = True
            self._interrupt.set()
            self.revocation = dict(
                old_owner=self._owner,
                prior_ids=list(self.sent),
                last_possible=max(self.sent, default=None),
                requested_ns=requested,
                fence_ns=time.monotonic_ns(),
                awaiting_reconciliation=list(self.sent),
            )
            self.fences.append(
                dict(kind="fence", owner=self._owner, ns=self.revocation["fence_ns"])
            )
            self.cv.notify_all()

    def fence(self, probe):
        self.request_fence()
        with self.cv:
            if "denied_id" in self.revocation:
                raise Unresolved("fence already processed")
            self.revocation["denied_id"] = int(probe[1])
        if self.host:
            self.host.revoke()
            try:
                self.host.submit(self._pack(probe))
            except PermissionError as exc:
                if str(exc) != "PERMISSION_DENIED" or not self.host.denied:
                    raise
                self.revocation["denial"] = str(exc)
            else:
                raise PermissionError("old owner accepted")
            self.host.reauthorize()
            next_owner = self.host.owner
        else:
            next_owner = "direct-cancel"
        with self.cv:
            if next_owner == self.revocation["old_owner"]:
                raise PermissionError("owner reused")
            self._owner = next_owner
            self.revocation["new_owner"] = next_owner
            self.revocation["reauthorized_ns"] = time.monotonic_ns()
            self.fences.append(
                dict(kind="stop_only", owner=next_owner, ns=self.revocation["reauthorized_ns"])
            )
            self._revoked = False
            self._interrupt.clear()

    def close(self):
        if self.thread is not None and self.thread.is_alive():
            self.channel.shutdown(socket.SHUT_RDWR)
            self.thread.join(2)
        self.channel.close()
        if self.journal:
            self.journal.close()
