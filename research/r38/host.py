"""R38-specific limits and registration on the original R37 process monitor."""

import math
import os
import time
from pathlib import Path

from research.r36_joint import host, watch
from research.r37 import authority, deadline, island, lock, seal
from research.r37.baseline import SPENT
from research.r37.records import ROOT, check, data, digest, sha

from . import camera, opening, policy, recovery, tail
from .design import BRANCH, PLAN, REPORT, STAGES, STATE, TABLE, H, M, matrix, spent, target

T0 = 1798536929
LAST = T0 + 37500
EXIT = T0 + 37800
END = T0 + 43200
SESSION = "2541377f3da56fca1ffe811adb7e89f429814cd9959402d34ef7bc55dd0fc30a"
LEGACY = {
    "STOP": "6eddd15fa7536783f66349e84b2c0fb523294225756f1a531a2bb1c7ee6e3a0b",
    "D.spent": "1a9bc5d071cf24de3130ab31dff1647a2e9c125ca86fb97437f331ecdc3c8683",
    "V.spent": "0610c914e954dfbafc151b5b1fe9490a55d3ea5ded686108ad718f088f9229ae",
}


def session():
    p = STATE / "session.json"
    check(
        STATE.resolve() == STATE
        and p.resolve() == p
        and sha(p) == SESSION
        and not os.path.lexists(STATE / "STOP"),
        "different or stopped session",
    )
    s = data(p)
    check(
        (s["M"], s["H"], s["branch"], s["t0"]) == (M, H, BRANCH, T0)
        and s["boot_id"] == Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "session boot",
    )
    return s


def budget(n, costs):
    check(all(0 < x < math.inf for x in costs), "previous duration")
    p90 = sorted(costs)[math.ceil(0.9 * len(costs)) - 1] if costs else None
    per = math.ceil(max(75, p90 or 0, *costs))
    return dict(cells=n, p90=p90, per=per, minimum_s=per * n + 300, latest=EXIT - per * n - 300)


class Clock(deadline.Horizon):
    def __init__(self, n, costs):
        s = session()
        # WSL monotonic and CLOCK_BOOTTIME have a common zero on the continuously running host.
        self.zero = s["start_monotonic_ns"] / 1e9 - (s["started_at"] - T0)
        self.plan = budget(n, costs)
        self.previous = watch.clocks()
        self.sealed = 0
        self.cell = None
        self.first_due = True
        self.cutoff = self.previous[1] + 600

    def now(self):
        clocks = watch.clocks()
        check(all(a >= b for a, b in zip(clocks, self.previous, strict=True)), "clock rollback")
        self.previous = clocks
        w, m, b = clocks
        elapsed = (w - T0, m - self.zero, b - self.zero)
        check(min(elapsed) >= 0 and max(elapsed) - min(elapsed) < watch.DRIFT, "session drift")
        return T0 + max(elapsed), m

    def before(self, order):
        now, _ = self.now()
        if order == 1:
            self.admit(1)
        check(now + 1 < LAST and now + watch.CELL_LIMIT + watch.ABORT_MARGIN < EXIT, "no new cell")

    def check(self):
        now, mono = self.now()
        check(not self.first_due or now <= self.plan["latest"], "late group")
        check(
            mono < self.cutoff
            and now < EXIT - watch.ABORT_MARGIN
            and not os.path.lexists(STATE / "STOP"),
            "stopped or timed out",
        )


def previous(stage):
    session()
    check(
        sha(authority.OLD) == SPENT and all(sha(island.STATE / n) == h for n, h in LEGACY.items()),
        "historical closure",
    )
    costs = []
    for i, g in enumerate(STAGES):
        if i >= STAGES.index(stage):
            check(
                not os.path.lexists(target(g)) and not os.path.lexists(spent(g)),
                "already allocated",
            )
            continue
        if not spent(g).exists():
            check(
                not target(g).exists() and data(REPORT / (g + ".skip.json"))["stage"] == g,
                "missing prior group",
            )
            continue
        check(not (REPORT / (g + ".skip.json")).exists(), "invalid skip")
        costs.extend(x["cost_s"] for x in seal.verify_batch(g))
    check(not (REPORT / (stage + ".skip.json")).exists(), "skipped stage")
    return costs


def version(e):
    lock.detached(e)
    check(
        lock.ref("rev-parse", "refs/remotes/origin/" + BRANCH) == e
        and lock.ref("merge-base", H, e) == H
        and lock.ref("remote", "get-url", "origin") == lock.ORIGIN,
        "execution ref",
    )
    lock.live()
    for module in (camera, opening, policy, recovery, tail):
        lock._compare_code(module)
    check(sha(tail.PLANT) == tail.BINARY_SHA, "wrong simulator")


def preflight(stage, e):
    costs = previous(stage)
    version(e)
    for f in (PLAN, TABLE):
        check(f.read_bytes() == lock.git("show", M + ":" + str(f.relative_to(ROOT))), "plan import")
    check(lock.ref("ls-remote", "origin", "refs/heads/" + BRANCH).split()[0] == e, "remote E")
    island.linux.preflight(target(stage))
    check(len(list(Path("/proc/self/task").iterdir())) == 1, "host threads")
    c = matrix(stage)
    perf = host.capacity()
    proof = dict(
        session=SESSION,
        M=M,
        H=H,
        E=e,
        stage=stage,
        clock=budget(len(c), costs),
        assets=tail.verify_build(),
        host=lock.environment_proof(),
        matrix=digest(c),
        endpoint=sha(ROOT / "reports/r37/ENDPOINTS.md"),
        resources={
            k: perf[k]
            for k in (
                "available_cpus",
                "load_1m",
                "mem_available",
                "free_bytes",
                "min_backing_free",
            )
        },
        started_utc=deadline.utc(time.time()),
    )
    if stage == "38V":
        proof["ci"] = host.check_ci(e, BRANCH)
    return proof, Clock(len(c), costs)
