"""Immutable first-session horizon enforced in a separate parent process.

The R36 monitor owns the process group and cooperative cancel/kill sequence.
Only the budgets and new admission horizon are defined here. No wall-clock
substitution, restarting the session, shell supervisor, or detached children.
"""

from __future__ import annotations

import math
import os
import stat
from datetime import UTC, datetime
from pathlib import Path

from research.r36_joint import watch

from .design import CAMPAIGN, STATE, H, M, phase
from .records import check, data, sha

SESSION_SHA = "0f699d9e9c5294d60848f48d24ceca5ee9c6e57fc828d61910799b95a723c4d4"
T0 = 1798508617
END = T0 + 43200
FREEZE = T0 + 41400
LAST = T0 + 37500
EXIT = T0 + 37800


def utc(seconds):
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def session():
    p = STATE / "session.json"
    for path, mode in ((STATE, 0o700), (p, 0o600)):
        item = path.lstat()
        check(
            path.resolve() == path
            and item.st_uid == os.geteuid()
            and stat.S_IMODE(item.st_mode) == mode,
            "unbound session root",
        )
    check(p.stat().st_nlink == 1 and sha(p) == SESSION_SHA, "session changed")
    s = data(p)
    check(
        s["t0"] == T0
        and s["M"] == M
        and s["H"] == H
        and s["operator"] == "Codex"
        and s["campaign"] == CAMPAIGN
        and s["t0_utc"] == utc(T0)
        and s["deadlines"]
        == dict(
            last_start_exclusive=utc(LAST),
            plant_exit=utc(EXIT),
            freeze=utc(FREEZE),
            finish=utc(END),
        )
        and s["clock_boot_id"] == Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "different physical clock origin",
    )
    return s


def budget(stage, elapsed_d=()):
    n = phase(stage)[0]["cells"]
    check(
        len(elapsed_d) == (32 if stage == "V" else 0) and all(0 < v < math.inf for v in elapsed_d),
        "missing D cost",
    )
    p90 = sorted(elapsed_d)[math.ceil(0.9 * len(elapsed_d)) - 1] if elapsed_d else None
    c = math.ceil(max(75, *elapsed_d, p90 or 0))
    return dict(
        stage=stage, cells=n, d_p90_s=p90, c_s=c, minimum_s=300 + n * c, latest=EXIT - 300 - n * c
    )


def elapsed(s, clocks):
    w, m, b = clocks
    # The anchor predates this WSL boot. Its extrapolated value is negative.
    direct = w - T0
    boot = b - s["relative_boot_origin_ns"] / 1e9
    mono = m - (s["monotonic_ns"] - s["clock_sample_ns"] + T0 * 10**9) / 1e9
    check(
        min(direct, boot, mono) >= 0
        and max(direct, boot, mono) - min(direct, boot, mono) < watch.DRIFT,
        "session rollback, sleep or drift",
    )
    return max(direct, boot, mono)


class Horizon:
    def __init__(self, stage, elapsed_d=()):
        self.start = session()
        self.plan = budget(stage, elapsed_d)
        self.previous = watch.clocks()
        self.cell = None
        self.sealed = 0
        self.first_due = True
        self.cutoff = self.previous[1] + 600

    def now(self):
        clocks = watch.clocks()
        check(all(x >= y for x, y in zip(clocks, self.previous, strict=True)), "clock rollback")
        self.previous = clocks
        return T0 + elapsed(self.start, clocks), clocks[1]

    def admit(self, reserve=0):
        now, _ = self.now()
        check(now + reserve <= self.plan["latest"], "insufficient complete-stage time")

    def before(self, order):
        now, _ = self.now()
        if order == 1:
            self.admit(1)
        check(now + 1 < LAST and now + watch.CELL_LIMIT + watch.ABORT_MARGIN < EXIT, "no new cell")

    def event(self, stage, order):
        _, mono = self.now()
        check(type(order) is int and 1 <= order <= self.plan["cells"], "invalid ordinal")
        if stage == "begin":
            self.before(order)
            check(self.cell is None and order == self.sealed + 1, "overlap or wrong order")
            self.cell = order
            self.cutoff = mono + watch.CELL_LIMIT
        elif stage == "spawn":
            self.before(order)
            check(self.cell == order, "unexpected start")
            self.first_due = False
        elif stage == "sealed":
            check(self.cell == order, "unexpected seal")
            self.sealed = order
            self.cell = None
            self.cutoff = mono + 120
        else:
            raise ValueError("unknown stage")

    def check(self):
        now, mono = self.now()
        check(not self.first_due or now <= self.plan["latest"], "expired first start")
        check(mono < self.cutoff and now < EXIT - watch.ABORT_MARGIN, "execution timeout")


def supervise(clock, worker):
    """All paths after fork retain death signaling. Never targets a foreign group."""
    import mmap
    import select
    import signal
    import socket
    from contextlib import suppress

    from research.r36_joint.island import _syscall

    check(len(list(Path("/proc/self/task").iterdir())) == 1, "unexpected threads")
    clock.admit()
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with a, b, mmap.mmap(-1, 2) as flag:
        parent = os.pidfd_open(os.getpid())
        pid = os.fork()
        if pid == 0:
            ok = False
            try:
                a.close()
                _syscall("prctl", 1, signal.SIGKILL, 0, 0, 0)
                check(not select.select([parent], [], [], 0)[0], "lost parent")
                os.close(parent)
                os.setsid()
                ok = worker(watch.Channel(clock, b, flag)) is True
            except BaseException as exc:
                watch.log("stopped", error=type(exc).__name__, reason=str(exc)[:180])
            finally:
                os._exit(0 if ok else 1)
        b.close()
        os.close(parent)
        try:
            return watch._monitor(pid, clock, a, flag)
        except BaseException:
            with suppress(ProcessLookupError, ChildProcessError):
                watch._hard_stop(pid)
                os.waitpid(pid, 0)
            raise
