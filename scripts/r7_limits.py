"""Unstarted trial accounting and contract challenges. Never load a simulation transport."""

import csv
from collections import Counter
from dataclasses import asdict, replace

import numpy as np
from r7_common import CFG, finish, read, require, rows, sha, slots, source, stage_dir, write
from r7_history import episodes, reconstruct

from rua.evaluation.finger_fixture import Fixture
from rua.harness.evidence import Journal
from rua.harness.finger import FingerWatch, action, fixture_sequence, sequence_result

NA = "NA"


def allocation():
    why = dict(
        X0="mandatory node exception on exit, no verified external repair",
        Q0="X0 blocked, no admitted step-wise online authority",
        V1="no Q0 qualification or frozen confirmation build",
        R1="no X0/Q0 or frozen confirmation build",
        W2="X0, old handoff jump, measured envelope, angular authority, world F and unmatched station",
    )
    trials = [
        dict(
            **p,
            source="NOT_STARTED",
            state="BLOCKED",
            reason=why[p["group"]],
            claimed=0,
            attempted=0,
            native_starts=0,
            refusals=0,
            publications=0,
            scorable=0,
            skill_effect=NA,
            next_step_allowed=NA,
            sequence_complete=NA,
            exit_clean=NA,
            episode_success=NA,
            interruptions=0,
            primary="composite" if p["group"] in ("Q0", "V1", "R1") else NA,
        )
        for p in slots()
    ]
    pairs = []
    for i in range(1, 5):
        a, b = [t for t in trials if t.get("pair") == i]
        rec = dict(
            pair=i,
            seed=CFG["pair_seed"],
            condition=a["condition"],
            order=a["order"],
            attempted=0,
            complete=False,
            comparable=False,
            reason=a["reason"],
        )
        for trial in (a, b):
            arm = trial["arm"]
            rec[arm + "_slot"] = trial["slot"]
            for tag in (
                "state",
                "reread",
                "latency_ms",
                "dispatch",
                "physical",
                "task",
                "exit",
                "cost_ms",
            ):
                rec[arm + "_" + tag] = NA
        pairs.append(rec)
    return trials, pairs


def mutations(a):
    """Only the measurement stream changes. Input frames are immutable."""
    original = [(f, f.wall) for f in a.frames]
    peak = a.watch.single.row - a.prior.row - 1
    f = a.frames[peak]
    yield "duplicate", original[:peak] + [original[peak]] * 101 + original[peak + 1 :]
    yield "delayed", original[:peak] + [(f, f.wall + 0.125)] + original[peak + 1 :]
    yield "short_missing", original[: peak + 3] + original[peak + 6 :]
    yield (
        "reordered",
        original[:peak]
        + [(a.frames[peak + 1], a.frames[peak + 1].wall), (f, a.frames[peak + 1].wall)]
        + original[peak + 2 :],
    )
    ack = a.watch.ack
    j = ack.row - a.prior.row - 1
    yield (
        "old_receipt",
        original[:j]
        + [(replace(ack, used=a.seq - 1, packet=a.seq - 1), ack.wall)]
        + original[j + 1 :],
    )
    # One channel alone lies about aperture in mid travel while the drive and encoders disagree.
    j = peak // 2
    bad = replace(a.frames[j], gap=0.001048 + 2 * a.watch.goal)
    yield "spike", original[:j] + [(bad, bad.wall)] + original[j + 1 :]


def corruption(a, slot, trace, checksum):
    def instant(frame):
        return NA if not frame else not bool(trace["within"][frame.row - a.prior.row])

    for fault, packets in mutations(a):
        watch = FingerWatch(a.request, a.prior, a.issued)
        for frame, when in packets:
            watch.feed(frame, when)
        gate = watch.allow(packets[-1][0], packets[-1][1], reported=True)
        yield dict(
            slot=slot,
            seq=a.seq,
            kind="SYNTHETIC_OBSERVATION_COPY",
            fault=fault,
            truth=checksum,
            native_publications=0,
            S_row=getattr(watch.single, "row", NA),
            T_row=getattr(watch.stable, "row", NA),
            block=watch.block or NA,
            skipped=watch.skipped,
            repeats=watch.duplicates,
            final=watch.progress,
            effect_at_last=gate,
            S_instant_error=instant(watch.single),
            T_instant_error=instant(watch.stable),
            T_delay_vs_clean_ms=1000 * (watch.stable.sim - a.watch.stable.sim)
            if watch.stable and a.watch.stable
            else NA,
        )


def fabricated():
    """All-synthetic common-mode corruption. A duration gate is not sensor independence."""
    for span in (0, 1, 100, 101, 120):
        req = action("synthetic", 2, 0, 10)
        prior = replace(
            Fixture().frame,
            episode=req.episode,
            row=0,
            packet=1,
            used=1,
            target=0.04,
            drive=0.04,
            enc=(0.04, 0.04),
            gap=0.081048,
        )
        judge = FingerWatch(req, prior, 10)
        for i in range(1, 621):
            # Ground truth for the fixture stays fixed in the original open state.
            p = 0.003 if 499 < i <= 499 + span else 0.04
            f = replace(
                prior,
                row=i,
                sim=0.4 + i * 0.002,
                wall=10 + i * 0.002,
                packet=2,
                used=2,
                target=0.003,
                drive=max(0.003, 0.040 - 0.00008 * i),
                ack=int(i == 1),
                enc=(p, p),
                gap=0.001048 + 2 * p,
            )
            judge.feed(f, f.wall)
        yield dict(
            kind="SYNTHETIC_ONLY",
            stationary_truth_mm=81.048,
            fabricated_samples=span,
            span_ms=max(0, span - 1) * 2,
            S_false=judge.single is not None,
            T_false=judge.stable is not None,
            terminal=judge.progress,
            native_publications=0,
        )


def scripted(dest):
    for case, stale, attempt, fault, clean in [
        ("normal_A", False, False, None, True),
        ("normal_B", False, True, None, True),
        ("old_A", True, False, None, True),
        ("old_B", True, True, None, True),
        ("lost_close", False, True, 2, True),
        ("bad_exit", False, False, None, False),
    ]:
        port = Fixture(stale=stale, interrupted=fault)
        journal = Journal(dest / (case + ".db"))
        try:
            results = fixture_sequence(journal, port, stance_verified=True, reread=attempt)
            pending = journal.db.execute("SELECT count(*) FROM calls WHERE pending=1").fetchone()[0]
        finally:
            journal.db.close()
        write(
            dest / (case + ".json"),
            dict(
                fixture=case,
                calls=[a.record() for a in port.calls],
                port=port.history,
                results=[asdict(v) for v in results],
                pending=pending,
            ),
        )
        yield dict(
            kind="SYNTHETIC_ONLY",
            case=case,
            rereads=port.reads,
            fixture_requests=len(port.calls),
            reason=results[-1].reason,
            pending=pending,
            native_publications=0,
            **sequence_result([v.advance for v in results], exit_clean=clean),
        )


def main():
    require(read(source("X0audit") / "boundary.json")["native_permitted"] is False, "X0")
    out = stage_dir("Limits")
    trials, pairs = allocation()
    rows(out / "trials.csv", trials)
    rows(out / "reobservation_pairs.csv", pairs)
    folder = source("H01")
    with (folder / "projection.csv").open() as file:
        archive = {(r["episode"], int(r["seq"])): r for r in csv.DictReader(file)}
    examples = []
    for row, h, raw, _ in episodes():
        for a in reconstruct(row["run"], raw, h):
            record = archive[row["run"], a.seq]
            truth = folder / record["folder"] / "out.npz"
            require(sha(truth) == record["sha_out"], "sealed truth")
            with np.load(truth, allow_pickle=False) as data:
                examples.extend(corruption(a, row["slot"], data, record["sha_out"]))
            require(sha(truth) == record["sha_out"], "unaltered truth")
    rows(out / "faults.csv", examples)
    rows(out / "common_mode.csv", fabricated())
    rows(out / "agent_fixtures.csv", scripted(out))
    info = dict(
        status="CLOSED_NO_STARTS",
        unclaimed=CFG["max_starts"],
        attempts=0,
        ledger_history="R6 observations do not occupy R7 slots",
        new_confirmation_build=None,
        altered_copies=len(examples),
        outcomes=Counter(r["final"] for r in examples),
    )
    write(out / "summary.json", info)
    finish(
        "Limits",
        out,
        "SYNTHETIC_ONLY",
        "54 份观测副本，另列纯合成反例。无原生发布，20 槽均未占用，四对不可评。",
    )


if __name__ == "__main__":
    main()
