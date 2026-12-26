"""Frozen R7 development analysis. Old commands are evidence, not dispatch opportunities."""

from pathlib import Path

import numpy as np
from r7_common import R6, finish, read, require, rows, sha, source, stage_dir, write
from r7_history import cache_comparison, episodes, independent, reconstruct

from rua.harness.evidence import canonical
from rua.harness.finger import reference, sequence_result

NA = "NA"


def lag(a, b):
    return (a - b) * 1000


def pair(s, t):
    if None in (s, t):
        return "UNASSESSABLE"
    return {
        (True, True): "BOTH",
        (True, False): "S_ONLY",
        (False, True): "T_ONLY",
        (False, False): "NEITHER",
    }[(s, t)]


def measure(a, truth, who, shared):
    w = a.watch
    off = a.prior.row
    annotation = {
        "P150": a.p_row,
        "S": getattr(w.single, "row", None),
        "T": getattr(w.stable, "row", None),
    }[who]
    got = annotation is not None
    row = annotation - off if got else None
    f = a.frames[row - 1] if got else None
    positive = who != "P150" and got
    received = a.done if who == "P150" else (f.wall if got else None)
    verdict = "REPORTED" if got else ("BLOCKED" if w.block else "CENSORED")
    status = "CENSORED"
    if truth["sampled_ms"][-1] >= 200 - 1e-6:
        status = "SUCCESS"
    elif not truth["within"][-1]:
        status = "OUT_AT_END"
    elif a.cutoff == "DEADLINE" and a.stop - a.frames[-1].wall <= 0.020:
        status = "INSUFFICIENT_DWELL"
    truth_known = status != "CENSORED"
    lost = {-1: "CENSORED", 0: "OUT", 1: "IN"}[int(truth["follow"][row])] if got else NA
    return dict(
        **shared,
        judge=who,
        declaration=verdict,
        goal_equivalent=who != "P150",
        row=annotation if got else NA,
        declared_s=received if got else NA,
        sim_s=f.sim if got else NA,
        age_ms=lag(received, f.wall) if got else NA,
        latency_wall_ms=lag(received, a.issued) if got else NA,
        latency_sim_ms=lag(f.sim, a.prior.sim) if got else NA,
        public_gap_mm=f.gap * 1000 if got else NA,
        physical_gap_mm=truth["gap_mm"][row] if got else NA,
        instant_error=not bool(truth["within"][row]) if got else NA,
        actual_dwell_ms=truth["sampled_ms"][row] if got else NA,
        dwell_met=bool(truth["sampled_ms"][row] >= (150 if who == "P150" else 200) - 1e-6)
        if got
        else NA,
        complete_500Hz_intervals=int(truth["intervals"][row]) if got else NA,
        strict_200ms=("VERIFIED" if truth["intervals"][row] >= 100 else "UNKNOWN") if got else NA,
        follow_100ms=lost,
        available_follow_ms=lag(a.frames[-1].sim, f.sim) if got else NA,
        cutoff=a.cutoff,
        cut_s=a.stop,
        last_sim_s=a.frames[-1].sim,
        actual_final_200ms=status,
        final_dwell_ms=truth["sampled_ms"][-1],
        false_success=bool(status != "SUCCESS") if truth_known and positive else NA,
        false_reject=bool(verdict == "BLOCKED") if status == "SUCCESS" and who != "P150" else NA,
        comment="original service, no 200 ms claim" if who == "P150" else "offline at capture",
    )


def verify_legacy(a, report):
    # Separate test of R6's original sensor/drive metric, not the physical score.
    w = a.watch
    samples = [f for f in a.frames if w.ack.row <= f.row <= a.p_row]
    target = 0.001048 + 2 * w.goal
    first = 0
    for j, v in enumerate(samples):
        if abs(v.drive - w.goal) > 1e-9 or abs(v.gap - target) > 0.002:
            first = j + 1
    require(first < len(samples), "provider claimed without a sample")
    stable = samples[-1].sim - samples[first].sim
    error = max(abs(f.gap - target) for f in samples if f.sim >= samples[-1].sim - 0.150 - 1e-9)
    good = (
        w.ack.ack == 1
        and 0 <= w.ack.wall - a.issued <= 0.100
        and a.done - a.issued <= 2.2
        and stable >= 0.15 - 1e-9
        and error <= 0.002
        and all(v.used == a.seq for v in samples)
        and min(np.ptp([v.enc for v in samples], axis=0)) > 0.030
    )
    require(
        bool(good) == report["pass_effect"]
        and abs(report["settled_s"] - stable) < 1e-9
        and abs(report["late_error_mm"] - error * 1000) < 1e-6,
        "legacy divergence",
    )
    return bool(good), stable * 1000


def action_summary(a, table, truth, report, shared):
    w = a.watch
    p, s, t = table
    legacy, dwell = verify_legacy(a, report)
    si = s["row"] != NA
    ti = t["row"] != NA
    last = a.frames[-1]
    gate = w.allow(last, last.wall, reported=True)
    errors = np.abs(truth["gap_mm"][1:] - np.array([v.gap * 1000 for v in a.frames]))
    return dict(
        **shared,
        goal_mm=(0.001048 + 2 * w.goal) * 1000,
        prior_row=a.prior.row,
        prior_gap_mm=a.prior.gap * 1000,
        receiver_ms=lag(w.ack.wall, a.issued),
        callback_ms=lag(a.seen, a.issued),
        onset_ms=lag(w.motion.wall, a.issued),
        P150_dwell_ms=dwell,
        R6_check=legacy,
        P150_wall_ms=p["latency_wall_ms"],
        P150_fk_gap_mm=p["physical_gap_mm"],
        P150_physical_ms=p["actual_dwell_ms"],
        P150_to_switch_ms=lag(a.stop, a.done),
        status_at_P=a.at_p["progress"],
        T_allows_at_P=a.at_p["T"],
        S_at_P=a.at_p["S"],
        T_dwell_at_P_ms=a.at_p["sampled_ms"],
        T_minus_S_ms=lag(w.stable.sim, w.single.sim) if si and ti else NA,
        T_minus_S_wall_ms=lag(w.stable.wall, w.single.wall) if si and ti else NA,
        T_minus_P_wall_ms=lag(w.stable.wall, a.done) if ti else NA,
        skill_effect=w.progress if w.progress != "WAIT" else "CENSORED",
        next_step_allowed_offline=gate,
        next="EXIT_ONLY" if a.seq == 3 else ("CLOSE" if a.seq == 1 else "REOPEN"),
        actual_R7_dispatch=0,
        common_final=t["actual_final_200ms"],
        actual_dwell_at_end_ms=t["final_dwell_ms"],
        physical_gap_at_end_mm=truth["gap_mm"][-1],
        max_difference_mm=float(errors.max()),
        max_abs_speed_m_s=float(truth["peak_speed"].max()),
        max_abs_effort_N=float(truth["peak_effort"].max()),
        support_and_load=bool(truth["load_ok"].all()),
        min_side_motion_mm=float(truth["min_side_mm"].max()),
        left_motion_mm=truth["per_side_mm"][a.p_row - a.prior.row, 0],
        right_motion_mm=truth["per_side_mm"][a.p_row - a.prior.row, 1],
        max_skew_mm=float(max(abs(truth["left_mm"] - truth["right_mm"]))),
        rows=len(a.frames),
        unique_times=len(set(f.sim for f in a.frames)),
        max_step_ms=1000 * max(np.diff(truth["sim"])),
        strict_intervals=max(truth["intervals"]),
        gaps=w.skipped,
        **a.guard,
    )


def chain(episode, slot, a, events):
    w = a.watch
    packet = {p.row: p for p in a.frames}
    common = dict(
        episode=episode,
        slot=slot,
        request_id=a.request.request,
        parent=a.request.parent,
        external="fingers",
        basis="CLOCK_MONOTONIC",
        unit="m",
        schema=a.request.version,
        command_sequence=a.seq,
        travel=w.goal,
        target_aperture=0.001048 + 2 * w.goal,
        prior_required=["empty_supported", "opened", "closed"][a.seq - 1],
        intent="reconstructed from hand_sent, no R7 intent in history",
        deadline_s=a.request.deadline,
    )

    def add(label, t, f, *, file="hand.map", offline=False, seen=None, **more):
        events.append(
            dict(
                **common,
                event=label,
                mono_s=t,
                raw_mono_s=f.wall,
                sim_s=f.sim,
                row=f.row,
                received_s=seen,
                capture_proxy=offline,
                source=file,
                kind="OFFLINE_DECISION" if offline else "R6_NATIVE_HISTORY",
                measurement=reference(f),
                **more,
            )
        )

    add("INITIAL", a.prior.wall, a.prior, offline=True)
    add("ISSUED", a.issued, a.prior, seen=a.logged, file="ros.jsonl/hand_sent", log_s=a.logged)
    add(
        "ACCEPTED_AND_CONSUMED",
        w.ack.wall,
        w.ack,
        seen=a.seen,
        command_adopted=True,
        instantaneous_response_claimed=False,
    )
    add("OBSERVED_RECEIPT", a.seen, packet[a.ack_row], seen=a.seen, file="ros.jsonl/hand_seen")
    add("BOTH_MOVING", w.motion.wall, w.motion, offline=True, onset_definition="both >0.2 mm")
    if w.single:
        add("S_AT_TARGET", w.single.wall, w.single, offline=True)
    add("SERVICE_150", a.done, packet[a.p_row], seen=a.done, file="ros.jsonl/hand_effect")
    add(
        "NEXT_AT_SERVICE",
        a.done,
        packet[a.p_row],
        offline=True,
        **a.at_p,
        historical_transition="next action" if a.seq < 3 else "continue standing",
        live_authority=False,
    )
    if w.stable:
        add("T_STABLE", w.stable.wall, w.stable, offline=True, decision="effect only")
    last = a.frames[-1]
    add(
        "LAST_UNCONFOUNDED_SAMPLE",
        last.wall,
        last,
        offline=True,
        decision=w.progress,
        cutoff=a.cutoff,
        exclusive_cut_s=a.stop,
        successor_if_verified=["close", "reopen", "exit"][a.seq - 1],
        elapsed_sim_s=last.sim - a.prior.sim,
    )


def boundaries(slot, episode, exit_state, events):
    intent = read(R6 / "slots" / slot / "intent.json")

    def point(t, event, src, **kw):
        events.append(
            dict(
                episode=episode,
                slot=slot,
                request_id="fingers",
                parent="stance",
                event=event,
                mono_s=t,
                raw_mono_s=t,
                kind="R6_NATIVE_HISTORY",
                source=src,
                basis="CLOCK_MONOTONIC",
                **kw,
            )
        )

    point(intent["claim"], "SLOT_RESERVED", "intent.json", scope="batch slot, not a subaction")
    for k, label in (("key2_s", "EXIT_REQUEST"), ("ack_s", "HOLD_ACK"), ("end_s", "END")):
        point(exit_state[k], label, "ros.jsonl")
    point(
        max(exit_state["clean_s"]),
        "NODE_EXIT",
        "launch.log converted to monotonic",
        status=exit_state["classification"],
        parents=exit_state["wrapper_exits"],
    )
    cleanup = read(R6 / "slots" / slot / "cleanup.json")
    point(cleanup["mono"], "CLEANUP", "cleanup.json", clean=cleanup["clean"])


def profile(seq, slot, episode, verdicts, clean):
    def available(judge, key):
        return [d[key] for d in verdicts if d["judge"] == judge and d["seq"] in seq]

    def coverage(judge):
        return all(x == "REPORTED" for x in available(judge, "declaration"))

    def values(judge):
        x = available(judge, "instant_error")
        return None if NA in x else any(x)

    e1, e2 = values("S"), values("T")
    return dict(
        slot=slot,
        episode=episode,
        scope={(1, 2, 3): "composite", (2,): "close", (3,): "final_reopen"}[seq],
        n_starts=1,
        S=coverage("S"),
        T=coverage("T"),
        P200=NA,
        S_error=NA if e1 is None else e1,
        T_error=NA if e2 is None else e2,
        instant_pair=pair(e1, e2),
        S_100ms="|".join(available("S", "follow_100ms")),
        T_100ms="|".join(available("T", "follow_100ms")),
        independent_200ms="|".join(available("S", "actual_final_200ms")),
        exit_clean=clean,
        source="R6_DEVELOPMENT_ONLY",
        online_success=NA,
    )


def study(out):
    samples = []
    verdicts = []
    streams = []
    actions = []
    paired = []
    replay = []
    seqs = []
    comparisons = []
    for record, h, raw, exit_state in episodes():
        episode = record["run"]
        slot = record["slot"]
        old = read(R6 / "slots" / slot / "review/result.json")
        new = []
        sub = []
        boundaries(slot, episode, exit_state, streams)
        traces = list(reconstruct(episode, raw, h))
        comparisons.extend(cache_comparison(episode, h, raw, traces[0].issued))
        for a in traces:
            shared = dict(
                slot=slot, episode=episode, seq=a.seq, action=["open", "close", "reopen"][a.seq - 1]
            )
            chain(episode, slot, a, streams)
            directory = out / f"projection{len(actions) + 1:02d}"
            t = independent(directory, h, a.prior.row, a.frames[-1].row + 1, a.watch.goal)
            table = [measure(a, t, j, shared) for j in ("P150", "S", "T")]
            new.extend(table)
            detail = action_summary(a, table, t, old["hand"][a.seq - 1], shared)
            sub.append(detail)
            replay.append(
                dict(
                    **shared,
                    folder=directory.name,
                    first_row=a.prior.row,
                    last_row=a.frames[-1].row,
                    sha_in=sha(directory / "in.npz"),
                    sha_out=sha(directory / "out.npz"),
                )
            )
            for j, f in enumerate([a.prior, *a.frames]):
                samples.append(
                    dict(
                        **shared,
                        row=f.row,
                        wall=f.wall,
                        sim=f.sim,
                        packet=f.packet,
                        used=f.used,
                        drive_mm=f.drive * 1000,
                        encoder_left_mm=f.enc[0] * 1000,
                        encoder_right_mm=f.enc[1] * 1000,
                        public_mm=f.gap * 1000,
                        physical_mm=t["gap_mm"][j],
                        valid=t["valid"][j],
                        window_ms=t["sampled_ms"][j],
                        steps=t["intervals"][j],
                        follow=t["follow"][j],
                    )
                )
            actions.append(detail)
        clean = bool(exit_state["classification"] == "CLEAN" and exit_state["clean_marker"])
        seqs.append(
            dict(
                episode=episode,
                slot=slot,
                process=record["process"],
                source="R6_NATIVE_HISTORY",
                original_provider=record["provider"],
                **sequence_result([d["R6_check"] for d in sub], exit_clean=clean),
                public_service="fixed sequence",
                observed_R7_commands=0,
                research_200ms="|".join(d["common_final"] for d in sub),
                research_sequence="UNASSESSABLE"
                if any(d["common_final"] == "CENSORED" for d in sub)
                else "SEE_ACTIONS",
                historical_support=f"{old['support']['supported']}/{old['support']['total']}",
                duration_wall_s=traces[-1].done - traces[0].issued,
                last_sample_before_exit_s=traces[-1].frames[-1].wall,
                last_apply_s=exit_state["last_apply_s"],
                hold_ack_s=exit_state["ack_s"],
            )
        )
        for seq in ((1, 2, 3), (2,), (3,)):
            paired.append(profile(seq, slot, episode, new, clean))
        samples_for_run = [e for e in streams if e["episode"] == episode]
        require(len({s["event"] for s in samples_for_run}) >= 15, "missing boundaries")
        yield_events = sorted(samples_for_run, key=lambda x: x["mono_s"])
        for i, event in enumerate(yield_events, 1):
            event["event_sequence"] = i
        # Accumulate the three judges on identical packets for this start.
        verdicts.extend(new)
    with (out / "event_chain.jsonl").open("x") as file:
        file.writelines(
            canonical(e) + "\n"
            for e in sorted(streams, key=lambda x: (x["episode"], x["event_sequence"]))
        )
    for name, table in (
        ("actions", actions),
        ("paired_verdicts", paired),
        ("shadows", verdicts),
        ("projection", replay),
        ("historical_sequences", seqs),
        ("sample_truth", samples),
        ("cache_development", comparisons),
    ):
        rows(out / (name + ".csv"), table)
    return actions, verdicts, paired, seqs


def fraction(data):
    valid = [v for v in data if v != NA]
    return dict(
        numerator=sum(bool(v) for v in valid),
        denominator=len(valid),
        fraction=sum(bool(v) for v in valid) / len(valid) if valid else NA,
    )


def stats(actions, verdicts, paired, seqs):
    result = dict(
        starts=len(seqs),
        sequences_P150=fraction([s["episode_success"] for s in seqs]),
        native_failures_detected=NA,
        source="R6 development only",
        new_native_starts=0,
        scorer=sha(Path("scripts/r7_physics.py")),
        scorer_scene="same frozen scene, offline pose evaluation",
        sample_clock="control capture, not 500 Hz",
        summary={},
    )
    for q in ["open", "close", "reopen", "all_nested"]:
        for who in ["P150", "S", "T"]:
            table = [
                r for r in verdicts if r["judge"] == who and (q == "all_nested" or r["action"] == q)
            ]
            result["summary"][q + "_" + who] = dict(
                declarations=fraction([r["declaration"] == "REPORTED" for r in table]),
                instant_error=fraction([r["instant_error"] for r in table]),
                declared_dwell=fraction([r["dwell_met"] for r in table]),
                lost_by_100ms=fraction(
                    [
                        r["follow_100ms"] == "OUT" if r["follow_100ms"] in ("IN", "OUT") else NA
                        for r in table
                    ]
                ),
                follow_censored=sum(r["follow_100ms"] == "CENSORED" for r in table),
                false_success=fraction([r["false_success"] for r in table]),
                false_reject=fraction([r["false_reject"] for r in table]),
            )
    result["paired"] = {
        scope: {
            k: sum(r["scope"] == scope and r["instant_pair"] == k for r in paired)
            for k in ("S_ONLY", "T_ONLY", "BOTH", "NEITHER", "UNASSESSABLE")
        }
        for scope in ("composite", "close", "final_reopen")
    }
    result["legacy"] = fraction([a["R6_check"] for a in actions])
    return result


def main():
    require(
        not read(source("X0audit") / "boundary.json")["native_permitted"], "unexpected authority"
    )
    dest = stage_dir("H01")
    results = stats(*study(dest))
    write(dest / "summary.json", results)
    finish(
        "H01",
        dest,
        "HISTORY_ONLY",
        f"复核历史 {results['starts']} 次，原 150 ms 合同 {results['legacy']['numerator']}/9。200 ms 另计，禁止回放派发。",
    )


if __name__ == "__main__":
    main()
