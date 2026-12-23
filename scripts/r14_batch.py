"""Registered, serialized, one-shot R14 batches only. No restart or resume operation."""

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
from r10_read import definitions
from r13_registry import BIN, frozen_installation
from r14_audit import (
    ARCHIVE,
    BASE,
    BRANCH,
    OLD,
    PIN,
    PLAN,
    PREVIOUS,
    PROBE,
    build_identity,
)
from r14_audit import OUT as FIRST
from r14_score import qualify

from rua.studio.feed import own

OUT = Path("outputs/SYS0-R14.2/c03")
SLOTS = ("D0", "X1", "X2", "Q-D", "Q-A")
PROTOCOL = Path("docs/protocols/SYS0_R14.md")
LOCK = OUT / "registration.json"


def preflight():
    require(
        git("branch", "--show-current") == BRANCH
        and git("merge-base", BASE, "HEAD") == BASE
        and not git("diff", BASE, "--", *FROZEN)
        and not git("status", "--porcelain"),
        "worktree",
    )
    require(
        sha(ARCHIVE / "seal.json") == PIN
        and {k: v for k, v in index(ARCHIVE).items() if k != "seal.json"}
        == read(ARCHIVE / "seal.json"),
        "prior archive",
    )
    old = read(ARCHIVE / "management.json")
    require(
        old["appointed"] == legacy.LIFE
        and old["node"] == legacy.NODE
        and old["r01"] == legacy.APPOINTED,
        "designation",
    )
    require(
        git("-C", str(OLD), "rev-parse", "HEAD") == BASE
        and not git("-C", str(OLD), "status", "--porcelain"),
        "previous checkout",
    )
    require(
        sha(FIRST / "D0.seal") == "5d51bdb1e3fc50ca8a14ecb83a830d32936873266ebb97bf623c9b2e80e72125"
        and index(FIRST / "D0") == read(FIRST / "D0.seal")
        and not read(FIRST / "D0/verdict.json")["qualified"]
        and not any((FIRST / k).exists() for k in SLOTS[1:]),
        "prior stop",
    )
    prior = FIRST.parent
    second = prior / "c02"
    require(
        sha(prior / "seal.json")
        == "46f0c63b3375b08954b764e1b60b00b9ed27dd2647108de184fc61fb50ee90a3"
        and {k: v for k, v in index(prior).items() if k != "seal.json"} == read(prior / "seal.json")
        and read(second / "D0/verdict.json")["qualified"]
        and not read(second / "X1/verdict.json")["qualified"]
        and not any((second / k).exists() for k in SLOTS[2:])
        and sha(second / "observer.csv")
        == "0c2ccc19c3838283ba9f7c0ffdc5cd23a6854aa45492da07a5807903d287ebbb",
        "prior cohorts closed",
    )
    grant = read(OUT / "authority.json")
    require(
        grant["version"] == "SYS0-R14.2"
        and grant["limit"] == len(SLOTS)
        and grant["authority"] == "授权 R14.2，独立最多 5 次，若再失败即停组汇报",
        "budget",
    )
    require(
        read(OUT / "authority.json")["slots"] == list(SLOTS)
        and read(FIRST / "development/summary.json")["projections_identical"]
        and "24 passed" in (OUT / "tests/ready.log").read_text(),
        "revised tests",
    )
    audit = read(FIRST / "audit/identity.json")
    require(audit == dict(plan=PLAN, probe=PROBE, base=BASE, **build_identity()), "pinned source")
    require(
        "OK" in (FIRST / "audit/probe.log").read_text()
        and "22 passed" in (FIRST / "tests/ready.log").read_text(),
        "probe",
    )
    ref = frozen_installation()
    spec = legacy.inherited(ref, PREVIOUS, OLD / "scripts")
    require(
        spec["config"]["warmup_stand_s"] == 4 and spec["protocol"]["feedback_s"] == 0.1, "timeouts"
    )
    decision = definitions("scripts/r9_exit.py", ("decision",)).decision(
        distinct=True, matched=True, shared=False, common=True
    )
    require(decision["ONLINE_GATE"] == "ELIGIBLE_FOR_X2", "managed path")
    return spec, dict(
        version="SYS0-R14.2",
        previous_group=sha(prior / "seal.json"),
        listener=sha(Path("scripts/r14_observer.py")),
        previous_dev=sha(FIRST / "D0.seal"),
        authority=sha(OUT / "authority.json"),
        base=BASE,
        revision=git("rev-parse", "HEAD"),
        entry="r14_online.py",
        old=PIN,
        protocol=sha(PROTOCOL),
        plan=PLAN,
        seed=spec["seed"],
        tree=git("rev-parse", "HEAD^{tree}"),
        decision=decision,
        audit=index(FIRST / "audit"),
        slots=list(SLOTS),
        manager=old["appointed"],
        binary=sha(BIN),
    )


def register():
    require(not LOCK.exists() and not any((OUT / k).exists() for k in SLOTS), "already started")
    _, context = preflight()
    legacy.dry_run(OUT, PREVIOUS)
    write(LOCK, context)
    print("registered", context["revision"], context["slots"])


def run(slot):
    require(read(LOCK)["slots"] == list(SLOTS), "order")
    pos = SLOTS.index(slot)
    require(not any((OUT / k).exists() for k in SLOTS[pos:]), "occupied")
    for k in SLOTS[:pos]:
        require(
            index(OUT / k) == read(OUT / (k + ".seal"))
            and read(OUT / k / "verdict.json")["qualified"] is True,
            "unqualified " + k,
        )
    spec, context = preflight()
    require(context == read(LOCK), "registration changed")
    out = OUT / slot
    intent = dict(
        slot=slot,
        version=context["version"],
        entry=context["entry"],
        run_id=uuid4().hex,
        gate="READY",
        revision=context["revision"],
        binary=str(BIN),
        stamp=time.monotonic(),
        identity=sha(LOCK),
        change=[
            "initial event release",
            "confirm standing",
            "replicate standing",
            "withdraw one macro",
            "permit same macro",
        ][pos],
        exclude=[
            "elapsed-time startup",
            "development only",
            "one clean session",
            "no opportunity",
            "no physical effect",
        ][pos],
        next=SLOTS[pos + 1] if pos + 1 < len(SLOTS) else "report",
        on_failure="stop online group",
    )
    with own(WS, legacy.native.r3.r2.OUT):
        out.mkdir()
        write(out / "admission.json", intent)
        spec.update(experiment_id=str(out.relative_to("outputs")), r13=intent, r14=context)
        spec["sys0"]["stage"] = "stand" if pos < 3 else "fingers"
        try:
            result = legacy.native.r3.r2.run(
                WS,
                spec,
                BIN,
                "H0",
                "preflight" if not pos else "confirm",
                max(1, pos),
                "batch",
                group=slot,
                executor=partial(legacy.execute, root=PREVIOUS, entry=context["entry"]),
                count=4 if pos else 1,
            )
        except BaseException:
            (out / "interrupted.txt").write_text(traceback.format_exc())
            raise
    write(out / "after.json", ownership())
    try:
        verdict = qualify(out)
    except Exception as exc:
        (out / "failure.txt").write_text(traceback.format_exc())
        verdict = dict(
            qualified=False, slot=slot, run=result["run"], native=result["status"], error=str(exc)
        )
    write(out / "verdict.json", verdict)
    write(OUT / (slot + ".seal"), index(out))
    print(verdict, flush=True)
    require(verdict["qualified"], "stop, no repeat")


if __name__ == "__main__":
    if sys.argv[1] == "register":
        register()
    else:
        run(sys.argv[1])
