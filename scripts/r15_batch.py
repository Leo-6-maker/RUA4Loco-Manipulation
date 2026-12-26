"""One native attempt per registered slot. No retry, migration or refill operation."""

import sys
import time
import traceback
from functools import partial
from pathlib import Path
from uuid import uuid4

import r13_batch as legacy
from r7_common import WS, git, read, require, sha, write
from r7_exit import ownership
from r10_campaign import FROZEN, index
from r13_registry import BIN, frozen_installation
from r14_audit import OLD as R13
from r14_audit import PREVIOUS, build_identity
from r15_audit import BASE, BRANCH, OUT, PIN, PLAN, existing
from r15_online import SLOTS, condition
from r15_score import score

from rua.studio.feed import own

LOCK = OUT / "manifest.json"
PROTOCOL = Path("docs/protocols/SYS0_R15.md")
FIXED = (
    *FROZEN,
    "scripts/r14_online.py",
    "scripts/r14_cursor.py",
    "scripts/r14_ready.py",
    "scripts/r14_observer.py",
    "scripts/r13_trial.py",
    "scripts/r13_manager.py",
    "scripts/r13_stage.py",
    "scripts/r13_batch.py",
    "scripts/r9_macro.py",
    "scripts/review_sys0.py",
    "src/rua/harness/handoff.py",
    "configs/experiments/E003.json",
)


def confirm():
    require(
        git("branch", "--show-current") == BRANCH
        and git("merge-base", BASE, "HEAD") == BASE
        and not git("diff", BASE, "--", *FIXED)
        and not git("status", "--porcelain"),
        "tree",
    )
    prior = existing()
    require(
        read(OUT / "S0/identity.json")["build"] == build_identity()
        and prior["listener"] == sha(Path("scripts/r14_observer.py"))
        and prior["manager"] == legacy.LIFE
        and prior["binary"] == sha(BIN),
        "provider",
    )
    spec = legacy.inherited(frozen_installation(), PREVIOUS, R13 / "scripts")
    contract = read(OUT / "contract.json")
    require(
        contract["order"] == list(SLOTS)
        and contract["plan"] == PLAN
        and contract["seed"] == spec["seed"]
        and contract["assignments"] == {k: condition(k) for k in SLOTS}
        and "39 passed" in (OUT / "tests/ready.log").read_text()
        and "S0 verified" in (OUT / "tests/audit.log").read_text(),
        "prior checks",
    )
    return spec, dict(
        version="SYS0-R15",
        base=BASE,
        plan=PLAN,
        prior=PIN,
        branch=BRANCH,
        slots=list(SLOTS),
        seed=spec["seed"],
        entry="r15_online.py",
        startup={"version": "SYS0-R14.2", "entry": "r14_online.py"},
        tree=git("rev-parse", "HEAD^{tree}"),
        revision=git("rev-parse", "HEAD"),
        listener=prior["listener"],
        protocol=sha(PROTOCOL),
        contract=sha(OUT / "contract.json"),
        binary=sha(BIN),
        audit=index(OUT / "S0"),
        development=2,
        formal=8,
        stop="one attempt per slot; stop on contract interruption",
    )


def register():
    require(not LOCK.exists() and not any((OUT / k).exists() for k in SLOTS), "used")
    _, record = confirm()
    legacy.dry_run(OUT, PREVIOUS)
    write(LOCK, record)
    print("registered", record["revision"], record["slots"])


def run(k):
    pos = SLOTS.index(k)
    manifest = read(LOCK)
    require(not any((OUT / j).exists() for j in SLOTS[pos:]), "occupied")
    for j in SLOTS[:pos]:
        require(
            index(OUT / j) == read(OUT / (j + ".seal"))
            and read(OUT / j / "verdict.json")["qualified"],
            "prior stop " + j,
        )
    spec, context = confirm()
    require(context == manifest, "campaign changed")
    slot = OUT / k
    intent = dict(
        version=manifest["version"],
        entry=manifest["entry"],
        startup=manifest["startup"],
        slot=k,
        case=condition(k),
        gate="READY",
        run_id=uuid4().hex,
        revision=manifest["revision"],
        binary=str(BIN),
        stamp=time.monotonic(),
        identity=sha(LOCK),
    )
    with own(WS, legacy.native.r3.r2.OUT):
        slot.mkdir()
        write(slot / "admission.json", intent)
        spec.update(experiment_id=str(slot.relative_to("outputs")), r13=intent, r15=context)
        spec["sys0"]["stage"] = "fingers"
        try:
            result = legacy.native.r3.r2.run(
                WS,
                spec,
                BIN,
                "H0",
                "preflight" if pos < 2 else "confirm",
                pos + 1 if pos < 2 else pos - 1,
                "batch",
                group=k,
                executor=partial(legacy.execute, root=PREVIOUS, entry=context["entry"]),
                count=2 if pos < 2 else 8,
            )
        except BaseException:
            (slot / "interrupted.txt").write_text(traceback.format_exc())
            raise
    write(slot / "after.json", ownership())
    try:
        verdict = score(slot)
        if pos < 2:
            a = verdict["audit"]
            require(
                a["issues"] == ["STALE"] and a["rereads"] == a["receipts"] == pos,
                "development gate",
            )
    except Exception as exc:
        (slot / "failure.txt").write_text(traceback.format_exc())
        verdict = dict(
            qualified=False, slot=k, run=result["run"], native=result["status"], error=str(exc)
        )
    write(slot / "verdict.json", verdict)
    write(OUT / (k + ".seal"), index(slot))
    print(
        k,
        verdict.get("audit", verdict),
        [round(x["physical_ms"], 3) for x in verdict.get("effects", [])],
        flush=True,
    )
    require(verdict["qualified"], "stop cohort")


if __name__ == "__main__":
    if sys.argv[1] == "register":
        register()
    else:
        run(sys.argv[1])
