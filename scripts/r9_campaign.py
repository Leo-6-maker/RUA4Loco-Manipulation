"""R9 single-instance ledger. Older campaigns are read-only."""

import fcntl
import os
import time
from contextlib import contextmanager
from pathlib import Path

from r7_common import R6, WS, digest, git, read, require, sha
from r7_exit import ownership
from r8_campaign import FROZEN, LAUNCH, NODE, ROS, index, save

PLAN_SHA = "6541ff0de56e53047a28f1967f3d31bd2abc8dfc"
BASE = "7d044cdc76a963df3bafe013c0a8b3a39634d1b3"
PREVIOUS = Path("../rua-sys0-r8/outputs/SYS0-R8/v01")
ROOT = Path("outputs/SYS0-R9/m01")
AUTH = ROOT / "authority"
LOCKED = "85b6110489a79bf80cfe0c582c1bcf66907056d7ff2fc138309a478d17453f36"
DOCS = [
    "plans/SYS0_R9_MACRO_DISPATCH.md",
    "protocols/SYS0_R9_VALIDATION.md",
    "plans/SYS0_R9_QUEUE.json",
    "plans/SYS0_R9_CASES.json",
]
QUEUE = read(AUTH / "SYS0_R9_QUEUE.json")
INST = WS / "install/lib/python3.12/site-packages"
MANAGER = INST / "go2_x5_planning/ee_trajectory_node.py"
DIAGNOSTICS = ("D1-S", "D2-D", "D2-A")
SLOTS = ("A0", "M0", "X0", *DIAGNOSTICS, "X1", "M1", "M1-f1", "Z0")


def previous():
    require(sha(PREVIOUS / "seal.json") == LOCKED, "R8 seal")
    files = read(PREVIOUS / "seal.json")
    require(len(files) == 341, "seal size")
    return files


def anchor():
    require(
        git("branch", "--show-current") == QUEUE["local_research_branch"]
        and git("merge-base", BASE, "HEAD")
        == git("rev-parse", "research/sys0-r8-verified-handoff")
        == QUEUE["local_research_base"]
        == BASE,
        "research branch",
    )
    require(
        os.environ.get("PLAN_SHA", PLAN_SHA) == (AUTH / "PLAN_SHA").read_text().strip() == PLAN_SHA,
        "plan",
    )
    for d in DOCS:
        require(
            git("hash-object", str(AUTH / Path(d).name))
            == git("rev-parse", f"{PLAN_SHA}:docs/{d}"),
            d,
        )
    require(
        not git(
            "diff",
            "--name-only",
            BASE,
            "--",
            *FROZEN,
            "scripts/r8_campaign.py",
            "scripts/r8_life.py",
            "scripts/r8_diagnostics.py",
            "scripts/r8_trace.py",
        ),
        "frozen",
    )
    require(sha(PREVIOUS / "A0/provenance.json") == previous()["A0/provenance.json"], "provenance")
    prov = read(PREVIOUS / "A0/provenance.json")
    for name, h in prov["system"].items():
        require(sha(Path(name)) == h, name)
    provider = read(R6 / "provider.json")
    for name, h in provider["inputs"].items():
        require(sha(WS / name) == h, name)
    require(digest([provider["inputs"], prov["system"]]) == prov["frozen_identity"], "provider")
    files = [
        NODE,
        MANAGER,
        LAUNCH,
        ROS / "executors.py",
        INST / "ocs2_msgs/msg/_mpc_observation.py",
        *sorted((INST / "ocs2_msgs").glob("*.so")),
        WS / "local_mujoco/env-local.sh",
    ]
    return dict(
        campaign="m01",
        schema=QUEUE["schema"],
        plan=PLAN_SHA,
        base=BASE,
        authority=index(AUTH),
        provider=prov["frozen_identity"],
        extra={f.name: sha(f) for f in files},
        previous=LOCKED,
    )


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
            campaign="m01",
            plan=PLAN_SHA,
            ledger=digest(state),
            used=used,
            results=done,
            pending=pending,
            native=0,
            diag=sum(x in DIAGNOSTICS for x in used),
        ),
        True,
    )
    doc = [
        "# SYS0-R9 · m01",
        "本地只读核验命令 `uv run --locked python scripts/r9_campaign.py inspect`",
        "X1 未授予原生资格。禁止恢复在途许可或复用旧槽位。",
        f"诊断已占 {sum(x in DIAGNOSTICS for x in used)}/8，原生 0/12。未决 {pending}。",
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
        require(slot in SLOTS, "unregistered trial")
        if slot in DIAGNOSTICS:
            require(contract == sha(ROOT / "M0/contract.json"), "contract")
            require(
                all(
                    e.get("result", "").startswith("CLEAN")
                    for e in events
                    if e["slot"] in DIAGNOSTICS and e["kind"] == "finish"
                ),
                "diagnostic stop",
            )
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
        digest(events) == s["ledger"] and s["campaign"] == "m01" and s["plan"] == PLAN_SHA, "state"
    )
    print((ROOT / "NEXT.md").read_text())
    print("resources", ownership())
    if (ROOT / "seal.json").exists():
        seal = read(ROOT / "seal.json")
        actual = index(ROOT)
        actual.pop("seal.json")
        require(actual == seal, "archive")
        print("R9 verified", len(actual), sha(ROOT / "seal.json"))


if __name__ == "__main__":
    inspect()
