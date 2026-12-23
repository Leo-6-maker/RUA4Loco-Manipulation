"""Reconcile R10's evidence. No test launch functionality."""

import json
import sys
from pathlib import Path

from r7_common import git, lines, rows
from r7_exit import ownership
from r8_campaign import table
from r10_campaign import AUTH, ROOT, index, inspect, ledger, read, require, save, sha, stage
from r10_identity import snapshot
from r10_review import assemble

T = ROOT / "tests"


def verify():
    history = ledger()
    require(read(ROOT / "state.json")["pending"] == [], "pending")
    starts = [e["slot"] for e in history if e["kind"] == "start"]
    require(
        [k for k in starts if k.startswith("client-")] == ["client-A", "client-B"], "reservations"
    )
    require(len(starts) == len(set(starts)) and not ownership()["processes"], "resources")
    require(snapshot() == read(ROOT / "A0/identity.json"), "input drift")
    require(
        assemble() == read(T / "review.json")
        and "verified 10 comparisons, 319 positions" in (T / "windows.log").read_text(),
        "Windows",
    )
    require(read(ROOT / "L1/gate.json")["ONLINE_GATE"] == "BLOCKED", "review gate")
    require(
        len(lines(ROOT / "E1/cycles.jsonl")) == 131 and len(table(ROOT / "E0/historical.csv")) == 8,
        "cohort",
    )
    require(
        all(
            e["accepted"] is None
            and e["actual_after"] is None
            and e["original_gate"] == "REFERENCE_CONTINUOUS / CURRENT_GATE_FAIL"
            for e in lines(ROOT / "E2/proposals.jsonl")
        ),
        "evidence",
    )
    for name, part in dict(
        lint_final="All checks passed",
        format_final="already formatted",
        suite="430 passed",
        replay="Verified 90",
        headless='"steps": 20000',
        mock='"retries": 1',
        history="Byte-identical E0",
        fixtures="Byte-identical E1",
        prefix="Byte-identical E2",
    ).items():
        require(part in (T / (name + ".log")).read_text(), name)
    suite = [json.loads(s) for s in (T / "e002.log").read_text().splitlines() if s.startswith("{")]
    require(
        len(suite) == 10 and all(r["task_success"] and not r["safety_stop"] for r in suite), "E002"
    )
    return starts


def accounting(out, starts):
    slots = []
    for spec in read(AUTH / "SYS0_R10_QUEUE.json")["stages"]:
        for slot in spec["slots"]:
            active = slot in starts
            outcome = read(ROOT / slot / "coverage.json") if active else {}
            reason = dict(
                L1="NO_OUTPUT_FREE_MODE",
                X2="L1_BLOCKED",
                Q0="X2_NOT_QUALIFIED",
                P0="Q0_NOT_QUALIFIED",
            )[spec["id"]]
            slots.append(
                dict(
                    stage=spec["id"],
                    slot=slot,
                    resource=spec["resource"],
                    started=active,
                    result=outcome.get("result", reason),
                    callbacks=outcome.get("callbacks"),
                    exit_leaf=outcome.get("leaf"),
                    native_opportunity=False,
                    native_receipts="NA",
                    physical_score="NA",
                    episode_success="NA",
                )
            )
    require(len(slots) == 18 and sum(x["started"] for x in slots) == 2, "slot reconciliation")
    rows(out / "trials.csv", slots)
    rows(
        out / "pairs.csv",
        [
            dict(
                pair=i + 1,
                first=slots[10 + 2 * i]["slot"],
                second=slots[11 + 2 * i]["slot"],
                starts=0,
                seed="NOT_ENROLLED",
                comparable=False,
                cost="NA",
                effect="NA",
                reason="Q0_NOT_QUALIFIED",
            )
            for i in range(4)
        ],
    )
    save(
        out / "summary.json",
        dict(
            diagnostic_starts=2,
            original_node_starts=0,
            native_starts=0,
            macro_requests=0,
            native_denials=0,
            native_admissions=0,
            native_receipts_observable=0,
            physical_trials=0,
            completed_pairs=0,
            task_rate=None,
            physical_failure_detection=None,
            shadow_decisions=8,
            shadow_denials=8,
            attribution="no activity at the native entry",
        ),
    )
    save(out / "identity_post.json", snapshot())
    save(out / "tests.json", index(T))
    save(
        out / "reports.json",
        {
            k: sha(Path(k))
            for k in git(
                "ls-files",
                "reports/SYS0_R10*",
                "docs/protocols/SYS0_R10.md",
                "docs/STUDIO.md",
                "docs/CURRENT_STATUS.md",
                "ROADMAP.md",
            ).splitlines()
        },
    )


if __name__ == "__main__":
    starts = verify()
    if sys.argv[1:] == ["seal"]:
        with stage("Z0") as (out, result):
            accounting(out, starts)
            result.append(
                "CLOSED. Native 0/12. Verify original-node output isolation and reference alignment separately. No resume."
            )
        save(ROOT / "seal.json", index(ROOT))
    inspect()
