"""Separate authorization for four unused R15 slots. The first ledger remains closed."""

import sys
import time
import traceback
from functools import partial
from uuid import uuid4

import r13_batch as legacy
from r7_common import WS, git, read, require, sha, write
from r7_exit import ownership
from r10_campaign import index
from r13_registry import BIN
from r14_audit import PREVIOUS
from r14_score import qualify
from r15_audit import OUT as FIRST
from r15_batch import confirm as original_check
from r15_online import SLOTS as ORDER
from r15_online import condition
from r15_score import audit

from rua.studio.feed import own

FROZEN_REVISION = "845d1a7589cabc860c043adfc17a02e19ef89091"
OUT = FIRST.parent / "g02"
LOCK = OUT / "manifest.json"
SLOTS = ORDER[6:]


def confirm():
    spec, context = original_check()
    grant = read(OUT / "authority.json")
    require(
        git("diff", "--name-only", FROZEN_REVISION, "HEAD") == "scripts/r15_second.py",
        "frozen execution",
    )
    require(
        grant["text"] == "授权独立执行剩余 P3、P4 四槽，原条件不变"
        and grant["slots"] == list(SLOTS) == ["P3-A", "P3-B", "P4-B", "P4-A"]
        and grant["max_starts"] == len(SLOTS),
        "scope",
    )
    old = read(FIRST / "closed.json")
    require(
        grant["original"] == sha(FIRST / "closed.json")
        and old["previous"] == sha(FIRST / "manifest.json")
        and read(FIRST / "manifest.json")["revision"] == FROZEN_REVISION
        and old["stop"]["error"] == "modes"
        and not old["stop"]["qualified"]
        and all(
            sha(FIRST / (k + ".seal")) == old["executed"][k]
            and index(FIRST / k) == read(FIRST / (k + ".seal"))
            for k in ORDER[:6]
        )
        and all(read(FIRST / k / "verdict.json")["qualified"] for k in ORDER[:5])
        and not any((FIRST / j).exists() for j in SLOTS),
        "first campaign",
    )
    require(sha(OUT / "contract.json") == context["contract"], "unchanged contract")
    context.update(
        slots=list(SLOTS),
        development=0,
        formal=4,
        initial_version=FROZEN_REVISION,
        authority=sha(OUT / "authority.json"),
        group="g02",
    )
    return spec, context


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
                "confirm",
                pos + 1,
                "batch",
                group=k,
                executor=partial(legacy.execute, root=PREVIOUS, entry=context["entry"]),
                count=4,
            )
        except BaseException:
            (slot / "interrupted.txt").write_text(traceback.format_exc())
            raise
    write(slot / "after.json", ownership())
    try:
        verdict = qualify(slot, observation_anchor=FIRST / "D-A")
        verdict["audit"] = audit(slot)
        require(verdict["audit"]["receipts"] == verdict["actual_macro"], "coverage")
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
