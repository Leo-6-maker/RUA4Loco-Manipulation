"""Independent process supervisor. No thread in the gate/namespace fork path."""

import json
import mmap
import os
import select
import signal
import socket
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from research.r35b.b2.intake import require

from . import island

GATHER = 160 * 60
REPORT = 45 * 60
CELL_LIMIT = 150
ABORT_MARGIN = 45
DRIFT = 2.0
INTERRUPT = 12
FORCE = 25


def clocks():
    return time.time(), time.monotonic(), time.clock_gettime(time.CLOCK_BOOTTIME)


class Horizon:
    def __init__(self, times):
        self.t = {k: datetime.fromisoformat(v).timestamp() for k, v in times.items() if k != "tz"}
        self.anchor = self.previous = clocks()
        self.cell = None
        self.cutoff = self.anchor[1] + 360
        self.first_due = True

    def now(self):
        values = clocks()
        wall, mono, boot = values
        w, m, b = self.anchor
        require(all(x >= y for x, y in zip(values, self.previous, strict=True)), "clock rollback")
        require(
            abs(wall - w - (mono - m)) < DRIFT and abs(boot - b - (mono - m)) < DRIFT, "clock drift"
        )
        self.previous = values
        # Take the earlier deadline, even if wall time is slewed within tolerance.
        return max(wall, w + mono - m, w + boot - b), mono

    def admit(self, reserve=0):
        now, _ = self.now()
        require(
            self.t["not_before"] <= now <= self.t["latest_batch_start"] - reserve, "first deadline"
        )
        require(
            now + GATHER <= self.t["last_new_cell_before"]
            and now + GATHER + REPORT <= self.t["freeze_work_by"],
            "insufficient time",
        )

    def before(self, order):
        now, _ = self.now()
        if order == 1:
            self.admit(1)
        require(now + 1 < self.t["last_new_cell_before"], "new cell deadline")
        require(
            now + CELL_LIMIT + ABORT_MARGIN < self.t["simulation_stop_by"], "insufficient drain"
        )

    def event(self, stage, order):
        _, mono = self.now()
        if stage == "begin":
            require(self.cell is None, "overlapping cells")
            self.cell = order
            self.cutoff = mono + CELL_LIMIT
        elif stage == "spawn":
            require(self.cell == order, "unexpected start")
            self.first_due = False
        elif stage == "sealed":
            require(self.cell == order, "unexpected seal")
            self.cell = None
            self.cutoff = mono + 60
        else:
            raise ValueError("invalid watchdog message")

    def check(self):
        now, mono = self.now()
        require(not self.first_due or now <= self.t["latest_batch_start"], "late first")
        require(mono < self.cutoff, "stalled coordinator or collector")
        require(now < self.t["simulation_stop_by"] - ABORT_MARGIN, "shutdown deadline")


def log(stage, **facts):
    print(
        json.dumps(
            dict(
                at_utc=datetime.now(UTC).isoformat(),
                mono_ns=time.monotonic_ns(),
                stage=stage,
                **facts,
            ),
            sort_keys=True,
            allow_nan=False,
        ),
        flush=True,
    )


class Channel:
    def __init__(self, clock, wire, flag):
        self.clock, self.wire, self.flag = clock, wire, flag

    def cancelled(self, *_):
        return bool(self.flag[0])

    def ready(self):
        require(not self.cancelled(), "supervisor stop")
        if self.flag[1]:
            self.clock.first_due = False
        self.clock.check()

    def progress(self, stage, order, fd):
        self.ready()
        if stage in ("begin", "spawn"):
            self.clock.before(order)
        island.old.lock_fd(fd)
        self.clock.event(stage, order)
        if stage == "spawn":
            self.flag[1] = 1
        st = os.fstat(fd)
        self.wire.sendall(json.dumps([stage, order, st.st_dev, st.st_ino]).encode())
        log(stage, order=order)


def _locked(ident):
    import fcntl

    with island.old.LOCK.open("rb") as probe:
        st = os.fstat(probe.fileno())
        require(ident == [st.st_dev, st.st_ino], "lost lock path")
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        raise RuntimeError("lost exclusive lock")


def _hard_stop(pid):
    # PID is our direct unreaped child, the sole leader of the session we created.
    # A failure before setsid must never signal the parent's group.
    if os.getsid(pid) == os.getpgid(pid) == pid and pid != os.getpgrp():
        os.killpg(pid, signal.SIGKILL)
    else:
        os.kill(pid, signal.SIGKILL)


def _monitor(pid, clock, sock, flag):
    # Interrupt the coordinator first. The original island
    # prctl death chain and private PID init own and reap the other processes.
    ident = abort = None
    interrupted = False
    while True:
        child, status = os.waitpid(pid, os.WNOHANG)
        if child:
            return os.waitstatus_to_exitcode(status) == 0 and abort is None
        try:
            if select.select([sock], [], [], 0.15)[0]:
                msg = sock.recv(1024)
                if msg:
                    stage, order, *proof = json.loads(msg)
                    clock.event(stage, order)
                    ident = proof if stage != "sealed" else None
                else:
                    # The final waitpid must remain bounded even after EOF.
                    time.sleep(0.01)
            clock.check()
            if ident and abort is None:
                _locked(ident)
        except BaseException as exc:
            if abort is None:
                flag[0] = 1
                abort = time.monotonic()
                log("cancel", reason=str(exc)[:140])
        if abort is not None:
            dt = time.monotonic() - abort
            if dt >= INTERRUPT and not interrupted:
                interrupted = True
                with suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGINT)
            if dt >= FORCE:
                with suppress(ProcessLookupError):
                    _hard_stop(pid)
                os.waitpid(pid, 0)
                return False


def supervise(times, worker):
    require(len(list(Path("/proc/self/task").iterdir())) == 1, "multithreaded host")
    clock = Horizon(times)
    clock.admit()
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with a, b, mmap.mmap(-1, 2) as flag:
        parent = os.pidfd_open(os.getpid())
        pid = os.fork()
        if pid == 0:
            passed = False
            try:
                a.close()
                island._syscall("prctl", 1, signal.SIGKILL, 0, 0, 0)
                require(not select.select([parent], [], [], 0)[0], "lost watchdog")
                os.close(parent)
                os.setsid()
                passed = worker(Channel(clock, b, flag)) is True
            except BaseException as exc:
                log("stopped", error=type(exc).__name__, reason=str(exc)[:180])
            finally:
                os._exit(0 if passed else 1)
        b.close()
        os.close(parent)
        try:
            return _monitor(pid, clock, a, flag)
        except BaseException:
            with suppress(ProcessLookupError, ChildProcessError):
                _hard_stop(pid)
                os.waitpid(pid, 0)
            raise
