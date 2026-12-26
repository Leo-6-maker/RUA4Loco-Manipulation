"""Read-only analysis of a closed R13 campaign. Does not launch anything."""

import csv
import sys
from pathlib import Path

from r7_common import git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import index
from r10_read import definitions
from r13_clock import verify as check_clock
from r13_hold import discovery_regression, inspect
from r13_registry import BASE, BUDGET, HIST, LIFE, NODE, ORIGINAL, PHASES, PLAN, R12, ROOT, freeze
from r13_review import archive
from r13_stage import CONTRACT, PREFIX, SCRIPT, validate
from r13_wall import CPP, HEADER


def coverage():
    discovery_regression()
    result = []
    for slot, (entry, phase, history) in PHASES.items():
        d = ROOT / slot
        require(index(d) == read(ROOT / (slot + ".seal")), "modified slot")
        ident = read(d / "identity.json")
        require(
            ident["binaries"] == read(ROOT / "A1-2/identity.json")["binaries"], "library mismatch"
        )
        acct = read(d / "account.json")
        if slot == "A1-1":
            item = dict(
                slot=slot,
                entry=entry,
                phase=phase,
                history=history,
                status="ABORT_DISCOVERY",
                sent=0,
                targets=0,
                matched=0,
                ee=0,
                obs=0,
                disabled=0,
            )
        else:
            item = inspect(d, report_missing=(slot == "A1-3"))
            path = ROOT / "A1-3.review.json" if slot == "A1-3" else d / "result.json"
            require(item == read(path), slot)
        result.append(
            {
                **item,
                **{k + "_rc": v for k, v in acct["codes"].items()},
                "revision": read(d / "reservation.json")["revision"],
                "run_id": read(d / "reservation.json")["run_id"],
                "node_pid": ident["pid"],
                "launch_pid": acct["pids"]["launch"],
                "input": sha(d / "samples.json"),
                "seal": sha(ROOT / (slot + ".seal")),
            }
        )
    require(
        result[0]["input"] == result[1]["input"] and result[2]["input"] == result[3]["input"],
        "pair files",
    )
    return result


def limits():
    entries = (
        (
            "src/rua/evaluation/native.py",
            "check_motion",
            84,
            "post",
            "world",
            "requested delta 10 mm vs actual progress >=4 mm",
            "require applied, WBC duration and progress",
        ),
        (
            "src/rua/evaluation/native.py",
            "check_motion",
            95,
            "post",
            "world",
            "same-time tracking RMS <=10 mm, peak <=20 mm",
            "score only",
        ),
        (
            "src/rua/evaluation/r1.py",
            "motion",
            391,
            "post",
            "world",
            "aligned reference RMS <=10 mm, peak <=20 mm",
            "EEF tracking qualification",
        ),
        (
            "src/rua/evaluation/r1_request.py",
            "request",
            18,
            "plan",
            "relative",
            "C2/E2 +/-10 mm, G separate base",
            "generate desired travel only",
        ),
        (
            "src/rua/skills/feedback_reach.py",
            "inspect_path",
            107,
            "before grant",
            "world",
            "all preview points vs measured origin <=10 mm",
            "reject, also check orientation and clearance",
        ),
        (
            "src/rua/skills/feedback_reach.py",
            "inspect_path",
            114,
            "before grant",
            "world",
            "adjacent points / dt",
            "rate and acceleration bounds, no generic 10 mm jump waiver",
        ),
        (
            "src/rua/skills/feedback_reach.py",
            "FeedbackReach._decide",
            171,
            "each grant",
            "world",
            "current reference vs measurement <=10 mm",
            "cancel on violation",
        ),
        (
            "src/rua/skills/feedback_reach.py",
            "FeedbackReach._decide",
            220,
            "each grant",
            "world",
            "consumed reference travel <=10 mm, step <=5 mm",
            "stop at exhausted budget",
        ),
        (
            "src/rua/skills/feedback_reach.py",
            "FeedbackReach._decide",
            204,
            "terminal",
            "world",
            "measured goal residual <=4 mm",
            "settle 1 s, never substitute 10 mm",
        ),
        (
            "src/rua/skills/native_grasp.py",
            "OracleGrasp.decide",
            118,
            "online decision",
            "world",
            "reference vs measured <=10 mm",
            "stop, task residual separate",
        ),
        (
            "scripts/wbc_prefix.py",
            "preview",
            46,
            "preflight",
            "world",
            "prior + all 26 windows vs M, 10 mm goal",
            "construct offsets and D",
        ),
        (
            "src/rua/harness/evidence.py",
            "admission",
            140,
            "preflight",
            "world",
            "max offsets including prior <=10 mm",
            "REFERENCE_OUT_OF_BOUNDS",
        ),
        (
            "src/rua/harness/dual_hold.py",
            "HoldSeed.propose",
            59,
            "offline",
            "world",
            "41 knots + visible prior vs M <=10 mm",
            "deny proposal, no online authority",
        ),
        (
            "scripts/r10_shadow.py",
            "one",
            127,
            "post",
            "world",
            "near-zero first jump yet full distance >10 mm",
            "counterexample only",
        ),
        (
            "scripts/r11_handoff.py",
            "study",
            334,
            "post",
            "world",
            "first measured crossing >10 mm",
            "diagnostic",
        ),
        (
            "scripts/r12_opportunity.py",
            "series",
            228,
            "post",
            "world",
            "first visible crossing >10 mm",
            "opportunity in A only",
        ),
        (
            "src/rua/harness/checks.py",
            "verify",
            44,
            "post",
            "task world",
            "goal residual <10 mm in mock/simplified backend",
            "separate task effect",
        ),
        (
            "src/rua/harness/adaptive.py",
            "choose",
            48,
            "recovery",
            "task world",
            "gap <=10 mm",
            "omit reach in E005 only",
        ),
        (
            "src/rua/harness/temporal.py",
            "released",
            85,
            "post",
            "support",
            "offset <=10 mm",
            "release scoring only",
        ),
    )
    for p, fn, n, when, frame, value, action in entries:
        first = git("blame", "--porcelain", "-L", f"{n},{n}", BASE, "--", p).split()[0]
        yield dict(
            file=p,
            function=fn,
            line=n,
            line_revision=first,
            when=when,
            frame=frame,
            units="SI metres, shown in mm",
            measurement=value,
            action=action,
        )


def review():
    provider = freeze()
    validate()
    info = read(PREFIX / "sources.json")
    require(
        all(sha(SCRIPT / k) == v for k, v in info["scripts"].items())
        and index(PREFIX / "overlay") == info["overlay"],
        "overlay changed",
    )
    require(
        sha(ROOT / "source/receiver_lifecycle.py") == LIFE and sha(ROOT / "plan.md") == PLAN,
        "authority",
    )
    for row in (ROOT / "source_blobs.txt").read_text().splitlines():
        expected, k = row.split()
        require(git("hash-object", str(ROOT / "source" / k)) == expected, k)
    old = index(R12)
    old.pop("seal.json")
    require(old == read(R12 / "seal.json"), "R12 raw inputs changed")
    require(
        read(ROOT / "A0/counterexamples.json")
        == [dict(leaf=0, parent=0, result="CLEAN"), dict(leaf=1, parent=0, result="FAILED")],
        "supervision",
    )
    cases = coverage()
    success = all(cases[i]["status"] == "CLEAN" and cases[i]["matched"] > 0 for i in (1, 3))
    require(success and read(ROOT / "studio-v2.json") == archive(), "projection")
    check_clock()
    sched = read(ROOT / "scheduler-dev/result.json")
    require(min(sched["views"].values()) > 1 and not sched["controller"], "scheduler")
    require(
        all(sha(Path(k)) == v for k, v in read(ROOT / "scheduler-dev/build.json")["pins"].items()),
        "scheduler pins",
    )
    folder = ROOT / "reference-dev-ns"
    with (folder / "schedule.csv").open() as f:
        timeline = list(csv.DictReader(f))
    require(
        len(timeline) == 128
        and all(
            int(t["step"]) == 2503 + 25 * i
            and int(t["lease"]) == i // 7 + 1
            and float(t["expiry_margin_s"]) > 0
            for i, t in enumerate(timeline)
        ),
        "window",
    )
    events = lines(folder / "receipts.jsonl")
    require(
        [e["kind"] for e in events]
        == ["accepted", "installed"] * 19 + ["accepted", "canceled", "stop"]
        and all(
            e["step"] == 2503 + j * 175 and e["seq"] == j + 1 for j, e in enumerate(events[:38:2])
        )
        and all(
            a["key"] == b["key"] and a["receipt"] == b["receipt"] and a["step"] == b["step"]
            for a, b in zip(events[:-1:2], events[1::2], strict=True)
        )
        and all(e["step"] == 5703 for e in events[-3:]),
        "local receipts",
    )
    require(read(ROOT / "reference-dev/failure.json")["stamp"]["step"] == 5128, "lost defect")
    (entry,) = ORIGINAL.parent.parent.glob("go2_x5_planning*info/entry_points.txt")
    require(
        "go2_x5_planning.ee_trajectory_node:main" in entry.read_text()
        and "receiver_lifecycle" not in entry.read_text(),
        "re-evaluate new installation",
    )
    require(not any((ROOT / k).exists() for k in BUDGET), "unexpected native slot")
    # R13 r01 is closed without a designation for a same-version supported entry.
    # This statement is scoped to the reviewed evidence. It cannot authorize a future run.
    gate = definitions("scripts/r9_exit.py", ("decision",)).decision(
        distinct=False, matched=success, shared=False, common=False
    )
    return cases, dict(
        base=BASE,
        plan=PLAN,
        history=HIST,
        manager=NODE,
        life=LIFE,
        campaign=read(ROOT / "capability.json")["campaign"],
        build=provider["build"]["native"],
        native_source=sha(CPP),
        loop=sha(HEADER),
        installed_entry=sha(entry),
        overlay=sha(PREFIX / "sources.json"),
        bindings=sha(CONTRACT),
        selection=gate,
        incident="a995d665 SAFETY_STOP",
        native_starts=0,
        formal_entry_evidence=None,
        unresolved="R9 section 2, no formal installed-version supported entry in r01",
        scheduler="No frozen FSM/leg history quiescence, early return skips watchdog",
        profile=ownership(),
    )


def tables(cases):
    trials = []
    for p in sorted(ROOT.glob("*/reservation.json")):
        r = read(p)
        k = r["slot"]
        status = (
            {
                "staging": "ENV_KEY_COLLISION_BEFORE_SPAWN",
                "staging-v2": "RESOLVED_WITH_M1_F1_AFTER_M0_REJECTION",
                "scheduler-dev": "REPEATED_WALL_CALLBACKS",
                "reference-dev": "REJECT_CLOCK_5128",
                "reference-dev-ns": "LOCAL_BUFFER_ONLY",
                "boundary": "INERT_ONLY",
                "B1-slice": "PASSIVE_CPP",
                "B1": "PASSIVE_CLOCK",
                "A0": "GRAPH_FREE",
            }[k]
            if k not in PHASES
            else next(x["status"] for x in cases if x["slot"] == k)
        )
        trials.append(
            {
                **r,
                "attempts": 1,
                "result": status,
                "whole": 0,
                "native_call": "NA",
                "native_received": "NA",
                "native_effect": "NA",
            }
        )
    records = read(ROOT / "boundary/result.json")
    calls = [
        dict(
            scope="recording stub",
            slot=r["slot"],
            attempts=1,
            opportunity=1,
            submit=r["events"].count("SUBMIT_INTENT"),
            received=r["received"],
            outcome=r["events"][-1],
            physical="NA",
            exit="normal",
        )
        for r in records
    ]
    for k in BUDGET:
        reason = (
            "R9_SECTION_2_NO_FORMAL_ENTRY"
            if k.startswith("X")
            else "NO_TWO_CLEAN_X"
            if k.startswith("Q")
            else "NO_QUALIFIED_PAUSE_SCHEDULER"
            if k.startswith("B2")
            else "NO_NATIVE_B2_AND_INSTALL_CANCEL"
        )
        trials.append(
            dict(
                slot=k,
                type="native",
                attempts=0,
                whole=0,
                result="NOT_ADMITTED",
                reason=reason,
                native_call="NA",
                native_received="NA",
                native_effect="NA",
            )
        )
        if k.startswith("Q"):
            calls.append(
                dict(
                    scope="native",
                    slot=k,
                    attempts=0,
                    opportunity="NA",
                    submit="NA",
                    received="NA",
                    outcome=reason,
                    physical="NA",
                    exit="NA",
                )
            )
    return {
        "trials.csv": trials,
        "dispatch.csv": calls,
        "exit_coverage.csv": cases,
        "ten_mm.csv": list(limits()),
    }


def main(mode):
    cases, ident = review()
    if mode == "export":
        write(ROOT / "identity.json", ident)
        for name, data in tables(cases).items():
            rows(ROOT / name, data)
        return
    require(read(ROOT / "identity.json") == ident, "identity drift")
    for name, data in tables(cases).items():
        with (ROOT / name).open() as f:
            material = list(csv.DictReader(f))
        require(
            len(material) == len(data)
            and all(
                all(row[k] == ("" if v is None else str(v)) for k, v in rec.items())
                for row, rec in zip(material, data, strict=True)
            ),
            name,
        )
    files = index(ROOT)
    if mode == "seal":
        require((ROOT / "NEXT.md").is_file() and not git("status", "--porcelain"), "handoff")
        write(ROOT / "seal.json", files)
    else:
        require(mode == "verify", "mode")
        files.pop("seal.json")
        require(files == read(ROOT / "seal.json"), "seal")
    print(len(files), "checked", ident["selection"])


if __name__ == "__main__":
    main(sys.argv[1])
