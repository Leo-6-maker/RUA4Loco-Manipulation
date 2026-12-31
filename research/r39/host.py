"""R39-specific limits and registration on the original R37 process monitor."""

import math
import os
import time
from pathlib import Path

from research.r36_joint import host, watch
from research.r37 import authority, deadline, island, lock, seal
from research.r37.baseline import SPENT
from research.r37.records import ROOT, check, data, digest, sha
from research.r38 import camera, policy, recovery, tail

from . import stance
from .design import (
    BRANCH,
    GRANT,
    PERMIT,
    PLAN,
    REPORT,
    STAGES,
    STATE,
    TABLE,
    H,
    M,
    matrix,
    spent,
    target,
)

T0 = 1798542876
LAST = T0 + 37500
EXIT = T0 + 37800
END = T0 + 43200
SESSION = "7139250f703c08c39a989f201e60f5a7fcb5e1aa8b6a925a6d1d50b031f3f2ad"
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
        and s["grant"] == GRANT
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
        clock = STATE / "preflight_clock.json"
        check(
            sha(clock) == "76a8480e5e42e06ee5f9b99e034b0edd183bc63f21df07e5f2a596919b8b283a",
            "observer origin",
        )
        self.anchor = self.previous = tuple(data(clock)["clocks"])
        self.sealed = 0
        self.cell = None
        self.first_due = True
        self.cutoff = self.previous[1] + 600

    def now(self):
        # R36's process monitor measures running drift from the fixed preflight sample.
        # Keep the earlier absolute and original elapsed deadlines, including WSL startup.
        monitored, _ = watch.Horizon.now(self)
        w, m, b = self.previous
        elapsed = (w - T0, m - self.zero, b - self.zero)
        check(min(elapsed) >= 0 and abs(m - b) < watch.DRIFT, "elapsed clock")
        return max(monitored, T0 + max(elapsed)), m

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
        sha(authority.OLD) == SPENT
        and sha(tail.STATE / "STOP")
        == "d570f6be9071e24e883f0de6179bae3798f235e1d46b7f53b04350e4a3c719ca"
        and all(sha(island.STATE / n) == h for n, h in LEGACY.items()),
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
        check(spent(g).exists(), "missing prior stage")
        costs.extend(x["cost_s"] for x in seal.verify_batch(g))
    if stage != "39G0":
        check(data(REPORT / "G0.json")["common"] == stance.COMMON, "stance not frozen")
        from . import overlap

        lock._compare_code(overlap)
    if stage in ("39G2a", "39G2b", "39G3"):
        check(
            sha(ROOT / "research/r39/overlap.py") == data(REPORT / "G1.json")["frozen"],
            "timing not frozen",
        )
    if stage == "39G3":
        g = data(REPORT / "G2.json")
        check(
            g["admitted"]
            and g["frozen_effects"] >= 2
            and g["g2_effects"] >= 1
            and g["wins"] >= g["losses"],
            "holdout not admitted",
        )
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
    for module in (camera, stance, policy, recovery, tail):
        lock._compare_code(module)
    check(sha(tail.PLANT) == tail.BINARY_SHA, "wrong simulator")


def preflight(stage, e):
    costs = previous(stage)
    version(e)
    for f in (PLAN, TABLE, PERMIT):
        check(f.read_bytes() == lock.git("show", M + ":" + str(f.relative_to(ROOT))), "plan import")
    check(lock.ref("ls-remote", "origin", "refs/heads/" + BRANCH).split()[0] == e, "remote E")
    check(
        lock.ref("ls-remote", "origin", "refs/heads/main").split()[0] == M, "authority superseded"
    )
    island.linux.preflight(target(stage))
    check(len(list(Path("/proc/self/task").iterdir())) == 1, "host threads")
    c = matrix(stage)
    perf = host.capacity()
    proof = dict(
        session=SESSION,
        grant=GRANT,
        clock_check=data(STATE / "preflight_clock.json"),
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
    if stage == "39G3":
        proof["ci"] = host.check_ci(e, BRANCH)
    return proof, Clock(len(c), costs)
