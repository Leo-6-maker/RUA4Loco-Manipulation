"""R17 fixed G slots, never resumes an attempt. No command or motion stages."""

import sys
import time
import traceback
from functools import partial
from pathlib import Path
from uuid import uuid4

import r13_batch as legacy
from r7_common import WS, git, lines, read, require, sha, write
from r7_exit import ownership
from r10_campaign import index
from r13_registry import BIN, frozen_installation
from r14_audit import OLD as R13
from r14_audit import PREVIOUS, build_identity
from r14_score import qualify, runpath
from r15_batch import FIXED
from r17_island import OUT as FIRST

from rua.evaluation.r1 import restarts
from rua.studio.feed import own

BASE = "5ad400a0df6b38ce9bb2aa1504224b7170901594"
SLOTS = ("G1", "G2")
OUT = FIRST.parent / "c02"
LOCK = OUT / "registration.json"


def preflight():
    require(
        index(FIRST / "G1") == read(FIRST / "G1.seal")
        and not read(FIRST / "G1/verdict.json")["qualified"]
        and not (FIRST / "G2").exists()
        and "KeyError: 'binary'" in (runpath(FIRST / "G1") / "probe.log").read_text()
        and read(OUT / "authority.json")
        == dict(
            group="R17.1",
            slots=list(SLOTS),
            stop_on_failure=True,
            authority="授权 R17.1 独立 G1、G2 两槽",
        ),
        "original group closed",
    )
    require(
        git("branch", "--show-current") == "research/sys0-r17-reference-handoff"
        and git("merge-base", BASE, "HEAD") == BASE
        and not git(
            "diff",
            BASE,
            "--",
            *FIXED,
            "scripts/r16_feed*",
            "scripts/r14_score.py",
            "src/rua/harness/continuous.py",
        )
        and not git("status", "--porcelain"),
        "version",
    )
    spec = legacy.inherited(frozen_installation(), PREVIOUS, R13 / "scripts")
    prior = read(Path("../rua-sys0-r14/outputs/SYS0-R14.2/c03/registration.json"))
    pin = sha(FIRST / "inputs/SYS0-R17-Codex-Plan.md")
    require(
        prior["binary"] == sha(BIN)
        and prior["manager"] == legacy.LIFE
        and prior["listener"] == sha(Path("scripts/r14_observer.py"))
        and pin == "ee43c67f7d93cb40ddc1727ee3934553130f631cccb672773ea7622d7ae44627",
        "provider",
    )
    proof = read(FIRST / "r17_feed-f02/summary.json")
    f = lines(FIRST / "r16_feedback-f01/runs.jsonl")
    require(
        len(f) == 16
        and all(("ban" in r) == (r["case"] != "busy") for r in f if r["split"])
        and proof["count"] == 64
        and len(proof["stopped"]) == len(proof["child"]) == 1
        and read(FIRST / "r17_feed-f02/inputs.json")["inputs"]["scripts/r17_feed.py"]
        == sha(Path("scripts/r17_feed.py"))
        and "passed" in (OUT / "checks/ready.log").read_text(),
        "F",
    )
    return spec, dict(
        seed=spec["seed"],
        revision=git("rev-parse", "HEAD"),
        plan=pin,
        identity=build_identity(),
        startup=dict(version="SYS0-R14.2", entry="r14_online.py"),
        entry="r17_online.py",
        slots=list(SLOTS),
        native_order=list(SLOTS),
        group="R17.1",
        authority=sha(OUT / "authority.json"),
        previous=sha(FIRST / "G1.seal"),
        protocol=sha(Path("docs/protocols/SYS0_R17.md")),
        scope="normal load stand only",
        proofs=[index(FIRST / k) for k in ("r17_feed-f02", "r16_feedback-f01")],
        stop="one attempt, stop on failure, no refill",
        clock="monotonic + local writer realtime",
    )


def confirm(slot):
    v = qualify(slot)
    p = runpath(slot)
    ev = lines(p / "supervision.jsonl")
    require(
        not any(x["event"] == "TRIP" for x in ev)
        and not any(k in ("hand_sent", "send") for t, k, v0 in lines(p / "ros.jsonl")),
        "stop or motion",
    )
    (arm,) = [r for r in ev if r["event"] == "ARM"]
    (end,) = [r for r in ev if r["event"] == "RELEASE"]
    checks = [x for x in ev if x["event"] in ("GUARD", "WATCH", "RELEASE")]
    require(
        any(x["event"] == "HOLD" and x["ns"] > end["ns"] for x in ev)
        and end["ns"] - arm["ns"] >= 4e9
        and sum(x["event"] == "GUARD" for x in ev) > 5
        and any(x["event"] == "WATCH" for x in ev),
        "coverage",
    )
    for ch in ("ac", "bc"):
        data = [x for x in ev if x["event"] == "COMMIT" and x["key"] == ch]
        require(
            all(
                x["gid"] == arm["gids"][ch] and x["source"] <= x["take"] <= x["callback"] <= x["ns"]
                for x in data
            ),
            "provenance",
        )
        v[ch] = dict(
            messages=len(data),
            max_age_ms=max(max(r["ages"][ch], r["real_ages"][ch]) for r in checks) / 1e6,
            missing_seq=data[-1]["seq"] - data[0]["seq"] + 1 - len(data),
            original_peak_ms=1000 * max(r["age"][ch] for r in ev if r["event"] == "ORIGINAL"),
        )
        require(v[ch]["max_age_ms"] <= 100 and v[ch]["original_peak_ms"] <= 100, "age")
    if slot.name == "G2":
        v["pairs"] = restarts([read(runpath(OUT / s) / "metrics.json") for s in SLOTS])
        write(slot / "restart.json", v["pairs"])
        require(v["pairs"][0]["status"] == "PASS", "F restart")
    return v


def run(k):
    pos = SLOTS.index(k)
    spec, ctx = preflight()
    require(
        ctx == read(LOCK) and not any((OUT / j).exists() for j in SLOTS[pos:]),
        "occupied or changed",
    )
    for j in SLOTS[:pos]:
        require(
            index(OUT / j) == read(OUT / (j + ".seal"))
            and read(OUT / j / "verdict.json")["qualified"],
            "prior stop",
        )
    slot = OUT / k
    intent = dict(
        version="SYS0-R17",
        entry=ctx["entry"],
        startup=ctx["startup"],
        stage17=k,
        slot="D0",
        gate="READY",
        run_id=uuid4().hex,
        revision=ctx["revision"],
        binary=str(BIN),
        stamp=time.monotonic(),
        identity=sha(LOCK),
    )
    with own(WS, legacy.native.r3.r2.OUT):
        slot.mkdir()
        write(slot / "admission.json", intent)
        spec.update(experiment_id=str(slot.relative_to("outputs")), r13=intent, r17=ctx)
        spec["sys0"]["stage"] = "stand"
        try:
            legacy.native.r3.r2.run(
                WS,
                spec,
                BIN,
                "H0",
                "confirm",
                pos + 1,
                "batch",
                group=k,
                executor=partial(legacy.execute, root=PREVIOUS, entry=ctx["entry"]),
                count=2,
            )
        except BaseException:
            (slot / "interrupted.txt").write_text(traceback.format_exc())
            raise
    write(slot / "after.json", ownership())
    try:
        verdict = confirm(slot)
    except Exception as exc:
        (slot / "failure.txt").write_text(traceback.format_exc())
        verdict = dict(slot=k, qualified=False, error=str(exc))
    write(slot / "verdict.json", verdict)
    write(OUT / (k + ".seal"), index(slot))
    print(verdict)
    require(verdict["qualified"], "stop cohort")


if __name__ == "__main__":
    if sys.argv[1] == "register":
        require(not LOCK.exists() and not any((OUT / k).exists() for k in SLOTS), "closed")
        _, ctx = preflight()
        legacy.dry_run(OUT, PREVIOUS)
        write(LOCK, ctx)
        print(ctx["revision"])
    else:
        run(sys.argv[1])
