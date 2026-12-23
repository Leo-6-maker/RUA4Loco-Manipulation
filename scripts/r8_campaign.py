"""R8 sealed local activities. No native dispatch command exists here."""

import csv
import fcntl
import os
import time
from contextlib import contextmanager
from pathlib import Path

from r7_common import R6, WS, digest, git, read, require, sha
from r7_exit import ownership

from rua.harness.evidence import canonical

PLAN_SHA = "5ff6505e95faaafcdfc54431b4a87ac67b4beb8f"
BASE = "72bde55134f615802d9f134813a55bd6af03cb72"
PREVIOUS = Path("../rua-sys0-r7/outputs/SYS0-R7/g01")
ROOT = Path("outputs/SYS0-R8/v01")
AUTH = ROOT / "authority"
QUEUE = "SYS0_R8_QUEUE.json"
DOCS = (
    "plans/SYS0_R8_VERIFIED_HANDOFF.md",
    "protocols/SYS0_R8_VALIDATION.md",
    "plans/" + QUEUE,
    "plans/SYS0_R8_CASES.json",
)
FROZEN = (
    "scripts/native",
    "scripts/run_sys0.py",
    "scripts/run_wbc_harness.py",
    "scripts/r7_physics.py",
    "configs/experiments/SYS0.json",
    "scripts/run_e003.py",
)
LOCKED = "103949caffdf3cca606f94d0df724b93b5b74aed27779b16952ec19849b1da4e"
ROS = Path("/opt/ros/jazzy/lib/python3.12/site-packages/rclpy")
NODE = WS / "install/lib/go2_x5_planning/ee_trajectory_node"
LAUNCH = WS / "install/share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py"


def table(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def save(path, value, replace=False):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("x") as f:
        f.write(value if isinstance(value, str) else canonical(value) + "\n")
        f.flush()
        os.fsync(f.fileno())
    if replace:
        temp.replace(path)
    else:
        os.link(temp, path)
        temp.unlink()
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def anchor():
    queue = read(AUTH / QUEUE)
    require(
        git("branch", "--show-current") == queue["local_branch"]
        and git("rev-parse", "research/sys0-r7-effect-harness")
        == BASE
        == queue["research_base"]
        == git("merge-base", "HEAD", BASE),
        "worktree",
    )
    require(
        (AUTH / "PLAN_SHA").read_text().strip() == PLAN_SHA == os.environ.get("PLAN_SHA", PLAN_SHA),
        "plan",
    )
    for d in DOCS:
        require(
            git("rev-parse", PLAN_SHA + ":docs/" + d)
            == git("hash-object", str(AUTH / Path(d).name)),
            d,
        )
    require(not git("diff", "--name-only", BASE, "--", *FROZEN), "frozen source")
    require(sha(PREVIOUS / "SHA256SUMS.txt") == LOCKED, "old manifest")
    old = read(next(PREVIOUS.glob("X0audit/*/boundary.json")))
    require(sha(ROS / "executors.py") == old["executor_current_only"], "executor")
    system = [
        NODE,
        LAUNCH,
        Path("/usr/bin/python3"),
        WS / "env.sh",
        WS / "local_mujoco/env-local.sh",
        ROS / "__init__.py",
        ROS / "task.py",
        ROS / "executors.py",
        *ROS.glob("_rclpy*.so"),
    ]
    frozen = {str(p): sha(p) for p in system}
    pins = read(R6 / "provider.json")
    for name, h in pins["inputs"].items():
        require(sha(WS / name) == h, name)
    return dict(
        campaign="v01",
        schema=queue["schema"],
        plan_sha=PLAN_SHA,
        base=BASE,
        documents={k.name: sha(k) for k in sorted(AUTH.iterdir())},
        r7=LOCKED,
        frozen_identity=digest([pins["inputs"], frozen]),
        system=frozen,
    )


def index(folder):
    return {str(p.relative_to(folder)): sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def ledger():
    fixed = anchor()
    history = []
    for n, p in enumerate(sorted((ROOT / "ledger").glob("*.json"))):
        e = read(p)
        require(
            p.name == f"{n:03}.json" and e["previous"] == digest(history) and e["scope"] == fixed, p
        )
        for k, v in e["proof"].items():
            require(sha(ROOT / k) == v, k)
        history.append(e)
    return history


def record(kind, slot, folder=None, **details):
    history = ledger()
    proof = (
        {}
        if folder is None
        else {str(folder.relative_to(ROOT) / k): v for k, v in index(folder).items()}
    )
    e = dict(
        index=len(history),
        kind=kind,
        slot=slot,
        mono=time.monotonic(),
        unix=time.time(),
        scope=anchor(),
        previous=digest(history),
        experiment_revision=git("rev-parse", "HEAD"),
        proof=proof,
        **details,
    )
    save(ROOT / f"ledger/{len(history):03}.json", e)
    state = history + [e]
    used = [x["slot"] for x in state if x["kind"] == "reserve"]
    done = {x["slot"]: x["result"] for x in state if x["kind"] == "finish"}
    pending = [x for x in used if x not in done]
    save(
        ROOT / "state.json",
        dict(
            campaign="v01",
            plan=PLAN_SHA,
            ledger=digest(state),
            used=used,
            results=done,
            pending=pending,
            native=0,
            diag=sum(x.startswith("D-") for x in used),
        ),
        True,
    )
    doc = [
        "# SYS0-R8 · v01",
        "本地只读核验命令 `uv run --locked python scripts/r8_campaign.py inspect`",
        "X0 未取得原生资格。禁止恢复在途许可或复用旧槽位。",
        f"诊断已占 {sum(x.startswith('D-') for x in used)}/8，原生 0/18。未决 {pending}。",
    ]
    save(ROOT / "NEXT.md", "\n\n".join(doc + [f"- {k}　{v}" for k, v in done.items()]) + "\n", True)


@contextmanager
def stage(slot, needs=(), contract=None):
    (ROOT / "ledger").mkdir(exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        events = ledger()
        require(not git("status", "--porcelain"), "commit before recording")
        if events:
            state = read(ROOT / "state.json")
            require(
                state["ledger"] == digest(events)
                and not state["pending"]
                and "Z0" not in state["used"],
                "closed or pending",
            )
            require(
                all(
                    x in state["results"] and not state["results"][x].startswith("INTERRUPTED")
                    for x in needs
                ),
                "dependency",
            )
        else:
            require(slot == "A0", "origin")
        require(not any(e["slot"] == slot for e in events), "slot unavailable")
        if slot.startswith("D-"):
            require(slot in [f"D-{i}" for i in range(1, 5)], "no qualified repair")
        health = ownership()
        require(not health["processes"], "other native process")
        out = ROOT / slot
        require(not out.exists(), "path already used")
        record("reserve", slot, health=health, contract=contract)
        out.mkdir()
        result = []
        try:
            yield out, result
            require(len(result) == 1, "missing result")
        except BaseException as err:
            import traceback

            save(out / "exception.txt", traceback.format_exc())
            record("finish", slot, out, result="INTERRUPTED " + type(err).__name__)
            raise
        record("finish", slot, out, result=result[0])
        print(slot, result[0], flush=True)


def inspect():
    events = ledger()
    s = read(ROOT / "state.json")
    require(
        digest(events) == s["ledger"] and s["campaign"] == "v01" and s["plan"] == PLAN_SHA, "state"
    )
    print((ROOT / "NEXT.md").read_text())
    print("resources", ownership())
    if (ROOT / "seal.json").exists():
        seal = read(ROOT / "seal.json")
        actual = index(ROOT)
        actual.pop("seal.json")
        require(actual == seal, "archive")
        print("R8 verified", len(actual), sha(ROOT / "seal.json"))


if __name__ == "__main__":
    inspect()
