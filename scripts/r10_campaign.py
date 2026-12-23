"""Local R10 evidence and single-use reservation. No native launcher."""

import fcntl
import os
import sys
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

from r7_common import R6, WS, digest, git, read, require, sha
from r10_read import BASE, archive

index, save = archive.index, archive.save
FROZEN = (
    "scripts/native",
    "scripts/run_sys0.py",
    "scripts/run_wbc_harness.py",
    "scripts/r7_physics.py",
    "configs/experiments/SYS0.json",
    "scripts/run_e003.py",
    "scripts/wbc_prefix.py",
)

ROOT = Path("outputs/SYS0-R10/e01")
AUTH = ROOT / "authority"
SRC = ROOT / "source"
OLD = Path("../rua-sys0-r9/outputs/SYS0-R9/m01")
PLANNER = WS / "install/lib/python3.12/site-packages/go2_x5_planning"
PLAN = "aaed02f82de8736fbe4917cc30770004e4a38692"

HIST = "be742f62e744b9322dbd1a6c2b86a86af83b10f7"
GLOBAL = "c2b245cb6da251833cfc9cf9813f4e01e9da2d85"
REPORT = "dbf222b41cb666bff4dd5412b864d023aec69399"
PINS = "b676136ca1d2de07751afc4189634b75e0fe8643bf69475f9ea44d06f4b811e4"
R9 = "bef1fd8e625646a73f9098cb2ac8da06afeb48a03210163663b08fc418fa2c89"
R6SUM = "ace33a85a4307ab9038595b1a12840f929903b789a149612d63d86efc167b385"
NEEDS = {
    "A0": [],
    "E0": ["A0"],
    "E1": ["E0"],
    "E2": ["E1"],
    "L0": ["A0"],
    "client-A": ["L0"],
    "client-B": ["client-A"],
    "L1": ["L0"],
    "Z0": [],
}


def authority():
    require(
        os.environ.get("PLAN_SHA", PLAN) == (AUTH / "PLAN_SHA").read_text().strip() == PLAN, "plan"
    )
    require(
        git("branch", "--show-current") == "research/sys0-r10-local-expert"
        and git("merge-base", BASE, "HEAD") == BASE,
        "worktree",
    )
    files = sorted(p for p in AUTH.iterdir() if p.name != "PLAN_SHA")
    require(len(files) == 6, "authority files")
    for p in files:
        sub = (
            "research" if "TRACE" in p.name else "protocols" if "VALIDATION" in p.name else "plans"
        )
        require(git("rev-parse", f"{PLAN}:docs/{sub}/{p.name}") == git("hash-object", str(p)), p)
    require(
        digest(index(SRC)) == PINS
        and sha(OLD / "seal.json") == R9
        and sha(R6 / "SHA256SUMS.txt") == R6SUM,
        "baseline",
    )
    require(
        not git(
            "diff",
            "--name-only",
            BASE,
            "--",
            *FROZEN,
            "scripts/r9*",
            "scripts/r8*",
            "src/rua/harness",
        ),
        "frozen",
    )
    for path, h in read(R6 / "provider.json")["inputs"].items():
        require(sha(WS / path) == h, path)
    return dict(
        plan=PLAN,
        base=BASE,
        campaign="e01",
        source=PINS,
        environment=digest(
            dict(
                python=sys.version,
                lock=sha(Path("uv.lock")),
                inputs=read(R6 / "provider.json")["inputs"],
                manager=index_py(),
                ros=read(OLD / "D2-A/identity.json")["binaries"],
            )
        ),
    )


def index_py():
    return {name: sha(PLANNER / name) for name in ("ee_trajectory.py", "ee_trajectory_node.py")}


def ledger():
    scope = authority()
    events = []
    for p in sorted((ROOT / "ledger").glob("*.json")):
        event = read(p)
        require(
            event["scope"] == scope
            and p.name == f"{len(events):03}.json"
            and event["prev"] == digest(events),
            p,
        )
        if event["kind"] == "end":
            require(event["files"] == index(ROOT / event["slot"]), event["slot"])
        events.append(event)
    return events


def append(events, slot, kind, **extra):
    entry = dict(
        scope=authority(),
        slot=slot,
        kind=kind,
        prev=digest(events),
        revision=git("rev-parse", "HEAD"),
        mono_ns=time.monotonic_ns(),
        utc_ns=time.time_ns(),
        **extra,
    )
    save(ROOT / "ledger" / f"{len(events):03}.json", entry)
    events.append(entry)
    results = {e["slot"]: e["result"] for e in events if e["kind"] == "end"}
    pending = [e["slot"] for e in events if e["kind"] == "start" and e["slot"] not in results]
    save(
        ROOT / "state.json",
        dict(scope=entry["scope"], ledger=digest(events), results=results, pending=pending),
        True,
    )
    text = [
        "# SYS0-R10 · e01",
        "只读复核 `uv run --locked python scripts/r10_campaign.py inspect`。",
        "没有原生派发入口。不得恢复在途动作、重占槽位或使用旧活动。",
        f"未结清 {pending}。",
    ] + [f"- {k}　{v}" for k, v in results.items()]
    save(ROOT / "NEXT.md", "\n\n".join(text) + "\n", True)


@contextmanager
def stage(slot):
    (ROOT / "ledger").mkdir(exist_ok=True)
    with (ROOT / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        events = ledger()
        require(
            not git("status", "--porcelain")
            and slot in NEEDS
            and not (ROOT / "seal.json").exists(),
            "closed/dirty",
        )
        if events:
            state = read(ROOT / "state.json")
            require(
                state["ledger"] == digest(events)
                and not state["pending"]
                and state["scope"] == authority(),
                "pending",
            )
        done = {e["slot"]: e["result"] for e in events if e["kind"] == "end"}
        require(
            "Z0" not in done
            and slot not in done
            and all(k in done and not done[k].startswith("INTERRUPTED") for k in NEEDS[slot]),
            "ineligible",
        )
        account = {}
        if slot.startswith("client-"):
            from r7_exit import ownership

            account = ownership()
            require(not account["processes"], "other instance")
            require(
                git("rev-parse", "HEAD")
                == next(e["revision"] for e in events if e["slot"] == "L0"),
                "version drift",
            )
            if slot == "client-B":
                require(done["client-A"].startswith("CLEAN"), "suspended")
        out = ROOT / slot
        require(not out.exists(), "existing")
        append(events, slot, "start", ownership=account)
        out.mkdir()
        result = []
        try:
            yield out, result
            require(len(result) == 1, "missing outcome")
        except BaseException as exc:
            save(out / "exception.txt", traceback.format_exc())
            append(
                events, slot, "end", files=index(out), result="INTERRUPTED " + type(exc).__name__
            )
            raise
        append(events, slot, "end", files=index(out), result=result[0])
        print(slot, result[0])


def inspect():
    events = ledger()
    require(read(ROOT / "state.json")["ledger"] == digest(events), "ledger")
    print((ROOT / "NEXT.md").read_text())
    if (ROOT / "seal.json").exists():
        files = index(ROOT)
        seal = files.pop("seal.json")
        require(files == read(ROOT / "seal.json"), "seal")
        print(len(files), "files", seal)


if __name__ == "__main__":
    inspect()
