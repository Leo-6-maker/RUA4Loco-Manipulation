"""Versioned R34 telemetry, one socket writer and an optional command host."""

from __future__ import annotations

import os
import socket
import struct
import threading
import time
import uuid
from pathlib import Path

from rua.backends.admission import PriorArm, before_write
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
        if self.async_rt:
            self.thread = threading.Thread(target=self._drain, daemon=True)
            self.thread.start()

    def _read(self):
        try:
            row = receive_frame(self.channel, 34)
        except EOFError:
            self.peer_eof = True
            raise
        except SafetyStop as stop:
            return stop.row, time.monotonic_ns()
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
        return row, time.monotonic_ns()

    def _drain(self):
        try:
            while True:
                sample = self._read()
                with self.cv:
                    if self._prior_arm:
                        self._prior_arm = self._prior_arm.observe(sample[0])
                    self.latest = sample
                    self.rows.append(sample)
                    self.cv.notify_all()
                if sample[0][29]:
                    return
        except Exception as exc:
            with self.cv:
                self.terminal = exc
                self.cv.notify_all()

    def observe(self):
        if self.async_rt:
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
        else:
            row, self.arrival = self._read()
            self.rows.append((row, self.arrival))
            if self._prior_arm:
                self._prior_arm = self._prior_arm.observe(row)
        self.frame = row
        return row

    def _pack(self, p):
        return COMMAND.pack(*p[:8], self._credential, *p[9:])

    def _wait_before_write(self):
        # Event wakes on cancellation. Neither the feedback nor the authority
        # lock is held over delay, XR RPC or a policy evaluation.
        if self.delay_ms:
            self._interrupt.wait(self.delay_ms * 0.001)

    def _write(self, raw):
        with self.cv:
            if raw != self._pending or self._pending is None:
                raise PermissionError("no live send permit")
            self._pending = None
            owner = self._permit_owner
            self._permit_owner = None
        wait_start = time.monotonic_ns()
        self._wait_before_write()
        wait_end = time.monotonic_ns()
        p = COMMAND.unpack(raw)
        cid = int(p[1])
        with self.cv:
            if owner is None or p[8] != self._credential or cid in self.sent:
                raise Unresolved("invalid write permit")
            if self._revoked or owner != self._owner:
                raise Withdrawn("owner_fenced")
            if self.host and self.host.owner != owner:
                raise Withdrawn("host owner changed")
            if self.terminal or self.peer_eof or not self.rows:
                raise Withdrawn("terminal before send")
            last, arrival = self.rows[-1]
            now = time.monotonic_ns()
            if arrival > now or arrival < self.arrival or last[0] < self._proposal_tick:
                raise Withdrawn("clock regression")
            self.checks[cid] = dict(
                proposal_tick=self._proposal_tick,
                latest_tick=int(last[0]),
                sensor_age_ms=(last[1] - last[2]) * 1000,
                frame_advance_ms=(last[0] - self._proposal_tick) * 10,
                latest_wall_age_ms=(now - arrival) / 1e6,
                owner=owner,
                epoch=int(p[2]),
                gate_ns=now,
                wait_start_ns=wait_start,
                wait_end_ns=wait_end,
            )
            if last[29]:
                raise Withdrawn("protected")
            if self.revocation:
                if self.revocation.get("released"):
                    raise Withdrawn("already_released")
                if self.revocation.get("new_owner") != owner:
                    raise Withdrawn("owner_fenced")
                if p[0] != (4 if "stop_epoch" in self.revocation else 2):
                    raise Withdrawn("stop_only")
                if p[0] == 4 and p[2] != self.revocation["stop_epoch"] + 1:
                    raise Withdrawn("release_epoch")
            try:
                before_write(last, p, scheduler=self.scheduler, prior=self._prior_arm)
            except Withdrawn:
                raise
            except Unresolved as exc:
                raise Withdrawn(str(exc)) from exc
            ns = time.monotonic_ns()
            # Positive timeout sockets are nonblocking at the fd level. Do not
            # perform Python's timeout poll while serializing fence and send.
            if isinstance(self.channel, socket.socket):
                size = os.write(self.channel.fileno(), raw)
            else:
                size = self.channel.send(raw)
            if size != len(raw):
                return False
            self.sent[cid] = dict(send_ns=ns, end_ns=time.monotonic_ns(), latest_tick=int(last[0]))
            if self.revocation and p[0] == 4:
                self.revocation["released"] = True
            if self.revocation and p[0] == 2:
                self.revocation["stop_epoch"] = int(p[2])
            if p[0] == 1:
                self._prior_arm = PriorArm(cid, int(p[2]), int(last[0]))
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
                    raise Withdrawn("owner_fenced")
                if self._pending is not None:
                    raise Unresolved("dispatch in progress")
                self._pending = raw
                self._permit_owner = owner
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
            if not self.terminal and not self.peer_eof and str(exc) != "protected":
                self._idle()
            raise
        if result != "sent":
            raise Unresolved("unexpected duplicate proposal")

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
            self._revoked = False
            self._interrupt.clear()

    def close(self):
        if self.thread is not None and self.thread.is_alive():
            self.channel.shutdown(socket.SHUT_RDWR)
            self.thread.join(2)
        self.channel.close()
        if self.journal:
            self.journal.close()
