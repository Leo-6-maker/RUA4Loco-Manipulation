"""Versioned R34 telemetry, one socket writer and an optional command host."""

from __future__ import annotations

import socket
import struct
import threading
import time
import uuid
from pathlib import Path

from rua.backends.go2x5_wire import FrameError, SafetyStop, receive_frame
from rua.harness.receipts import Journal, Unresolved

COMMAND = struct.Struct("<12d")


class System0Session:
    """Holds the plant credential. Only a validated, pending action can reach send()."""

    def __init__(
        self, channel: socket.socket, credential: int, folder: Path, *, async_rt=False, delay_ms=0
    ):
        self.channel = channel
        self._credential = credential
        self.folder = folder
        self.session_id = uuid.uuid4().hex
        self.peer_eof = False
        self.async_rt = async_rt
        self.delay_ms = delay_ms
        self.host = None
        self._owner = "direct"
        self._pending = None
        self._bound = False
        self._revoked = False
        self.terminal = None
        self.previous = -1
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
            or (not self.async_rt and tick != self.previous + 1)
        ):
            raise FrameError("invalid tick sequence")
        if self.previous < 0:
            self.channel.settimeout(8.0)
        self.previous = tick
        return row, time.monotonic_ns()

    def _drain(self):
        try:
            while True:
                sample = self._read()
                with self.cv:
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
        self.frame = row
        return row

    def _pack(self, p):
        return COMMAND.pack(*p[:8], self._credential, *p[9:])

    def _write(self, raw):
        """Called by the host only after authorization. Recheck the live epoch."""
        if self._revoked or raw != self._pending or self._pending is None:
            raise PermissionError("no live send permit")
        self._pending = None
        if self.delay_ms:
            time.sleep(self.delay_ms * 0.001)
        packet = COMMAND.unpack(raw)
        with self.cv:
            last = self.rows[-1][0]
            if (
                self.terminal
                or last[29]
                or last[5] != packet[2]
                or last[4] != 2
                or (last[0] >= 4200 and packet[0] not in (2, 4))
            ):
                raise Unresolved("stale, closed, or protected before write")
            ns = time.monotonic_ns()
            if self.channel.send(raw) != len(raw):
                return False
            self.sent[int(packet[1])] = {
                "send_ns": ns,
                "end_ns": time.monotonic_ns(),
                "latest_tick": int(last[0]),
            }
            return True

    def dispatch_callback(self, raw: bytes) -> bool:
        return self._write(raw)

    def propose(self, row, packet, phase):
        if row is not self.frame or not self._bound:
            raise ValueError("observation mismatch")
        self.frame = None
        tick = int(row[0])
        self.decisions.append((tick, self.arrival, time.monotonic_ns(), phase, tuple(packet)))
        if packet[0] == 0:
            if not self.async_rt:
                if self.channel.send(self._pack((0.0,) * 12)) != COMMAND.size:
                    raise OSError("short idle")
            return

        def send():
            raw = self._pack(packet)
            self._pending = raw
            try:
                ok = self.host.submit(raw) if self.host else self._write(raw)
                return ok is True and int(packet[1]) in self.sent
            finally:
                self._pending = None

        result = self.journal.issue(
            packet, owner=self._owner, epoch=int(row[5]), tick=tick, send=send
        )
        if result != "sent":
            raise Unresolved("unexpected duplicate proposal")

    def fence(self, probe):
        self._revoked = True
        self.revocation = dict(
            old_owner=self._owner,
            prior_ids=sorted(self.sent),
            last_possible=max(self.sent, default=None),
            denied_id=int(probe[1]),
            fence_ns=time.monotonic_ns(),
        )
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
            self._owner = self.host.owner
        else:
            self._owner = "direct-cancel"
        if self._owner == self.revocation["old_owner"]:
            raise PermissionError("owner reused")
        self.revocation["new_owner"] = self._owner
        self._revoked = False

    def close(self):
        if self.thread is not None and self.thread.is_alive():
            self.channel.shutdown(socket.SHUT_RDWR)
            self.thread.join(2)
        self.channel.close()
        if self.journal:
            self.journal.close()
