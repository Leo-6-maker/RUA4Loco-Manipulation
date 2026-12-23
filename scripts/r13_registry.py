"""R13 single-use campaign identity, admission dependencies and slot metadata."""

import sys
import time
from pathlib import Path
from uuid import uuid4

from r7_common import R6, WS, git, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import FROZEN, index
from r12_stream import LIFE, NODE
from wbc_ledger import BIN

ROOT = Path("outputs/SYS0-R13/r01")
BASE = "591addfe4e93b0feb436e026fc54b0277f3c0ea2"
PLAN = "2d859c48ab1c2cb139a299f671e3b57124506ae26f1ca2979b048e70ef0b22fc"
R12 = Path("../rua-sys0-r12/outputs/SYS0-R12/h01")
HIST = "be742f62e744b9322dbd1a6c2b86a86af83b10f7"
ORIGINAL = WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory_node.py"
PHASES = {
    "A1-1": ("original", "active", "a995d665"),
    "A1-2": ("managed", "active", "a995d665"),
    "A1-3": ("original", "drain", "83e643a0"),
    "A1-4": ("managed", "drain", "83e643a0"),
}
BUDGET = ["X1", "X2", "Q-D", "Q-A", "B2-1", "B2-2", "B2-3", "B2-4", "B3", "B4"]
GATES = [
    (
        "native",
        "shared",
        "SYS0.json + native/ros_probe.py",
        "owners, health, HOLD, actual leaves, safety",
        "all original checks, no residuals",
        "online",
        "clean audited close",
    ),
    (
        "interface",
        "A1",
        "R13 sec 4 A1",
        "graph, take, target, receiver, cleanup",
        "isolated, both streams, >=1 matched hold, no control peer",
        "A2",
        "complete trace",
    ),
    (
        "interface",
        "A2",
        "R9 sec 2",
        "caller fault or supported independent management",
        "version, distinct teardown, matched load, stop and pending",
        "X",
        "verified installed management path",
    ),
    (
        "interface",
        "X",
        "R9 X2",
        "standing and all leaves",
        "two clean cold starts",
        "Q",
        "two independent records",
    ),
    (
        "budget",
        "Q",
        "R13 A3 and R9 M0",
        "Trial.exercise, validity",
        "one opportunity per D then A, no repeats",
        "Q-A",
        "veto qualified first",
    ),
    (
        "score",
        "Q",
        "sys0_probe.Trial.action and R9",
        "actual joint positions, gap, duration",
        "open/close/open, 2 mm, 150 ms; 200 ms shadow",
        "effect",
        "independent complete sampling",
    ),
    (
        "interface",
        "B1",
        "R13 B1",
        "clock and receipt state",
        "zero tick offset, valid identity and wall supervision",
        "B2",
        "two independent sessions",
    ),
    (
        "native",
        "B2",
        "R13 B2, rl_sim_mujoco.cpp",
        "new binary, watchdog, policy/FSM clocks",
        "own admission, no stale control, no policy evolution on pause",
        "B3",
        "same-build support and protection",
    ),
    (
        "interface",
        "B3",
        "R13 B3",
        "accepted, installed, canceled, stopped",
        "exclusive transaction and 0 integrations",
        "B4",
        "four independent acknowledgments",
    ),
    (
        "budget",
        "B4",
        "R13 B4",
        "fresh EE and observation, 14D hold",
        "25 ms, fixed world, initial 25 ticks, then 19 installs max",
        "hold",
        "qualified control, step and stop",
    ),
    (
        "native",
        "reach",
        "harness/evidence.py admission",
        "full path relative to M",
        "max 0.010 m; no reach authorized",
        "motion",
        "separate qualification",
    ),
]


def freeze():
    require(
        git("branch", "--show-current") == "research/sys0-r13-runtime"
        and git("merge-base", BASE, "HEAD") == BASE
        and not git("diff", BASE, "--", *FROZEN),
        "worktree",
    )
    return frozen_installation()


def frozen_installation():
    require(
        sha(R12 / "seal.json")
        == "cc17695344b08528845e11ef322f15884e252cca963e82960beb5e552d9fb690",
        "prior identity",
    )
    provider = read(R6 / "provider.json")
    require(sha(ORIGINAL) == NODE and sha(BIN) == provider["build"]["native"], "provider")
    require(all(sha(WS / k) == v for k, v in provider["inputs"].items()), "frozen inputs")
    require(not ownership()["processes"], "occupied")
    return provider


def reserve(slot, kind, question):
    require(len(question) == 3 and all(question), "change, exclusion and consequence required")
    require(
        not git("status", "--porcelain") and sha(ROOT / "plan.md") == PLAN, "unregistered revision"
    )
    freeze()
    key = uuid4().hex
    path = ROOT / slot
    path.mkdir()
    write(
        path / "reservation.json",
        dict(
            slot=slot,
            type=kind,
            change=question[0],
            exclude=question[1],
            consequence=question[2],
            revision=git("rev-parse", "HEAD"),
            dirty=False,
            run_id=key,
            namespace="r13_" + key[:12],
            campaign=sha(ROOT / "capability.json"),
            time_ns=time.time_ns(),
            seed=None,
        ),
    )
    return path


def init(plan):
    require(sha(plan) == PLAN, "plan")
    provider = freeze()
    require(
        {k: v for k, v in index(R12).items() if k != "seal.json"} == read(R12 / "seal.json"),
        "R12 seal",
    )
    ROOT.mkdir(parents=True)
    write(
        ROOT / "capability.json",
        dict(
            plan=PLAN,
            base=BASE,
            revision=git("rev-parse", "HEAD"),
            campaign=uuid4().hex,
            node=NODE,
            managed=LIFE,
            history=HIST,
            existing=provider,
            isolated=PHASES,
            native_ceiling=BUDGET,
            online_initial="NOT_ADMITTED",
            allowed="isolated runtime and recorded HOLD targets with no actuator consumers",
            blocked="no automatic inference from A1 or old X to new scheduler",
        ),
    )
    rows(
        ROOT / "gate_map.csv",
        [
            dict(
                zip(
                    ("class", "stage", "source", "observable", "rule", "blocks", "release"),
                    g,
                    strict=True,
                )
            )
            for g in GATES
        ],
    )
    rows(
        ROOT / "ownership.csv",
        [
            dict(resource=r, only_writer=w, scope=s)
            for r, w, s in [
                ("state replay", "historical source", "private A1 only"),
                ("target", "installed marker manager", "A1 recorder only"),
                ("physics", "single integration thread", "B1 private model"),
                ("reference intent", "one registered client", "B preview only"),
                ("leg", "native RL/PD", "conditional X/Q"),
                ("arm", "native WBC/PD", "conditional X/Q"),
                ("finger pair", "existing sys0 hand driver", "conditional Q"),
                ("shutdown", "owned process supervisor", "all"),
                ("studio", "none", "read only"),
            ]
        ],
    )
    (ROOT / "plan.md").write_bytes(plan.read_bytes())
    for k in ("source", "tests"):
        (ROOT / k).mkdir()


if __name__ == "__main__":
    init(Path(sys.argv[1]))
