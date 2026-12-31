"""Descriptive mechanism checks using only sealed compact evidence.

Reads no hidden simulator state outside the already released adjudication
tables. Nothing here is a decision aid, a replacement endpoint or a launcher.
"""

import argparse
import math
from collections import Counter, defaultdict
from pathlib import Path

from research.r37.records import REPORT, check, csvfile, rows, save, sha


def available(value):
    return value not in (None, "", "NA")


def num(row, key):
    return float(row[key]) if available(row.get(key)) else None


def keyed(records, *ids):
    result = {tuple(r[k] for k in ids): r for r in records}
    check(len(result) == len(records), "duplicate primary key")
    return result


def exposure(load):
    """Order of temporal events, no assertion of identical latent state."""
    paired = keyed([p for p in load("paired") if p["endpoint"] == "at42"], "block_id", "comparison")
    forks = keyed(load("forks"), "block_id", "comparison")
    diff = keyed(load("first_differences"), "block_id", "comparison")
    check(set(paired) == set(diff) and set(forks) <= set(diff), "missing contrast")
    out = []
    for key, p in paired.items():
        d = diff[key]
        f = forks.get(key, {})
        check(
            all(p[k] == d[k] for k in ("C3", "comparator", "template", "delay_ms"))
            and p["result"] == d["outcome"],
            "misjoined pair",
        )
        m = d["measured_pair"] == "1"
        t = num(d, "first_rule_ms")
        check((t is not None) == bool(f), "missing fork audit")
        if f:
            check(
                t == 10 * int(f["tick"])
                and p["C3"] == f["C3"]
                and p["comparator"] == f["comparator"],
                "wrong fork",
            )
        matched = all(
            f.get(k) == "1"
            for k in ("both_deciding", "same_visible", "same_features", "same_history")
        )
        earlier = [
            k
            for k in ("pre_origin_first_state_ms", "first_state_ms")
            if available(d.get(k)) and (k.startswith("pre_") or (t is not None and float(d[k]) < t))
        ]
        if not m:
            kind = "unmeasured"
        elif t is None:
            kind = "no_intervention"
        elif f["in_common"] != "1":
            kind = "outside_overlap"
        elif earlier:
            kind = "earlier_physical_difference"
        elif not matched:
            kind = "unmatched_local_inputs"
        elif f["left_action"] == f["right_action"]:
            kind = "same_choice"
        else:
            kind = "matched_local_difference"
        prev = {}
        for label in ("selected", "write", "rx", "accepted", "drive"):
            k = "first_" + label + "_ms"
            when = num(d, k)
            prev[k] = d.get(k)
            prev[label + "_earlier"] = (
                None if not f or f["in_common"] != "1" else when is not None and when < t
            )
        out.append(
            dict(
                p,
                exposure=kind,
                matched_local=matched if f else None,
                same_request=f["left_candidate"] == f["right_candidate"] if matched else None,
                c3_action=f.get("left_action"),
                other_action=f.get("right_action"),
                intervention_ms=d.get("first_rule_ms"),
                pre_origin_difference_ms=d.get("pre_origin_first_state_ms"),
                first_state_ms=d.get("first_state_ms"),
                first_1mm_ms=d.get("first_motion_1mm_ms"),
                **prev,
            )
        )
    return out


def group_summary(records):
    groups = defaultdict(list)
    for row in records:
        groups[row["comparison"], row["exposure"]].append(row)
    result = []
    for (comparison, exposure), v in sorted(groups.items()):
        s = Counter(int(x["credited_delta"]) for x in v)
        result.append(
            dict(
                comparison=comparison,
                exposure=exposure,
                n=len(v),
                credit_positive=s[1],
                credit_negative=s[-1],
                net=s[1] - s[-1],
                known_discordant=sum(
                    available(x["trial"])
                    and available(x["reference"])
                    and x["trial"] != x["reference"]
                    for x in v
                ),
                blocks=" ".join(x["block_id"] for x in v),
            )
        )
    return result


def tag(x):
    return {k: x[k] for k in ("stage", "block_id", "template", "delay_ms", "order")}


def c0_flag(c):
    """Only the original arm. No action or outcome inferred for an alternative arm."""
    check(c["arm"] == "C0" and c["action"] == "KEEP" and c["move"] == "1", "wrong original")
    xy, z, p = num(c, "xy"), num(c, "z"), num(c, "progress")
    lo, hi, wr, bt, actual = (
        num(c, k) for k in ("lower", "upper", "wrist", "bottom", "actual_static_margin_mm")
    )
    est = all(m is not None for m in (lo, hi, wr, bt))
    negative_step = num(c, "dz_mm") < 0
    estimated = est and lo < 0 and wr + lo <= 20 and bt <= 5
    local = (
        negative_step
        and p is not None
        and all(c[k] == "1" for k in ("usable", "dual_proxy", "support_proxy"))
        and abs(z) <= 15
        and xy <= 15
    )
    if actual is not None:
        check(
            est
            and math.isclose(actual, num(c, "projected") - num(c, "proxy_error_mm"), abs_tol=1e-7),
            "reference mismatch",
        )
    return dict(
        tag(c),
        tick=c["tick"],
        placement=c["placement"],
        iters=c["iters"],
        accepted=c["rx"] == "submit",
        enabled=local,
        has_estimate=est,
        pressure=estimated if est else None,
        stall=p <= 2 if p is not None else None,
        slot_open=c["prefix_C3"] != "NA",
        step_signal=p,
        gap_to_stall_mm=None if p is None else p - 2,
        gap_to_budget_mm=None if not est else wr + lo - 20,
        lower_mm=lo,
        upper_mm=hi,
        static_mm=actual,
        inside=None if actual is None else lo <= actual <= hi,
        support_proxy=c["support_proxy"],
        support=c["true_b"],
        dual_proxy=c["dual_proxy"],
        dual=c["true_pads"] == "3",
        xy_mm=xy,
        wrist_mm=num(c, "wrist_mm"),
        eligible_stable=int(c["consecutive"]) >= 6 and xy <= 9,
        too_high=abs(z) > 15,
        too_far=xy > 15,
        usable=c["usable"],
        direction_ok=negative_step,
    )


def warning(load):
    flags = [c0_flag(c) for c in load("choices") if c["arm"] == "C0" and c["move"] == "1"]
    flagged = keyed(flags, "order", "tick")
    choices = defaultdict(list)
    for f in flags:
        choices[f["order"], f["placement"]].append(f)
    interventions = keyed([u for u in load("prefixes") if u["arm"] == "C0"], "order", "other")
    segments = defaultdict(list)
    for p in load("placements"):
        if p["arm"] == "C0":
            segments[p["order"]].append(p)
    out = []
    for run in load("ledger"):
        if run["arm"] != "C0":
            continue
        n = run["order"]
        actual = segments[n]
        margins = [t for t in actual if available(t["actual_margin_mm"])]
        danger = [t for t in margins if float(t["actual_margin_mm"]) < 0]
        first = danger[0] if danger else {}
        active = choices[n, first.get("placement")]
        for other in ("C1", "C2", "C3"):
            a = interventions.get((n, other), {})
            t = a.get("first_tick")
            point = flagged[n, t] if available(t) else {}
            seen = bool(point) if a else None
            if point:
                check(
                    a["placement"] == point["placement"] and a["alternative_outcome"] == "NA",
                    "extrapolated alternative",
                )
                if other == "C3":
                    check(point["enabled"] and point["pressure"], "bad C3 signal")
                if other == "C2":
                    check(point["enabled"] and point["stall"], "bad C2 signal")
                if other == "C1":
                    check(int(point["iters"]) >= 5, "early limit")
            if not a:
                status = "missing_prefix"
            elif not danger and (not actual or len(margins) != len(actual)):
                status = "unobserved_endpoint"
            elif not danger:
                status = "notice_without_negative" if point else "none"
            elif point:
                delta = int(point["placement"]) - int(first["placement"])
                status = (
                    "prior_placement"
                    if delta < 0
                    else ("later_placement" if delta > 0 else "same_placement")
                )
            elif not active:
                status = "no_native_move"
            elif other == "C1":
                status = "cap_not_reached"
            elif not any(x["enabled"] for x in active):
                status = "common_gate_closed"
            else:
                risk = "stall" if other == "C2" else "pressure"
                check(
                    not any(x["enabled"] and x[risk] for x in active), "unexplained missing notice"
                )
                status = (
                    "risk_only_behind_gate" if any(x[risk] for x in active) else "risk_not_seen"
                )
            out.append(
                dict(
                    tag(run),
                    alternative=other,
                    notice=seen,
                    decision=a.get("alternative"),
                    timing=status,
                    tick=t,
                    first_difference_placement=a.get("placement"),
                    first_negative=first.get("placement"),
                    negative_observed=len(danger) if margins else None,
                    n_segments=len(actual) if a else None,
                    n_with_margin=len(margins) if a else None,
                    first_negative_margin_mm=first.get("actual_margin_mm"),
                    first_negative_wrist_min_mm=first.get("wrist_min_mm"),
                    margin_at_notice_mm=point.get("static_mm"),
                    at_notice_stall_gap_mm=point.get("gap_to_stall_mm"),
                    at_notice_risk_gap_mm=point.get("gap_to_budget_mm"),
                    at_notice_supported=point.get("support"),
                    at_notice_dual=point.get("dual"),
                    original_at42=run["at42"],
                    original_exit=run["measured_exit42"],
                    alternative_at42=None,
                )
            )
    return out, flags


def refusal_evidence(load):
    """Describe the last observed window only. Never complete the missing trajectory."""
    result = []
    terminal = keyed([v for v in load("verification") if v["point"] == "refusal"], "order")
    transitions = keyed([v for v in load("transitions") if v["point"] == "refusal"], "order")
    for r in load("ledger"):
        if r["at42"] == "1":
            continue
        k = (r["order"],)
        x = terminal.get(k, {})
        t = transitions.get(k, {})
        if x and t:
            check(x["tick"] == t["tick"] and x["reason"] == r["abort_reason"], "different refusal")
        item = dict(
            tag(r),
            arm=r["arm"],
            at42=r["at42"],
            category=r["category"],
            reason=r.get("abort_reason"),
            changed=r.get("changed"),
            reached=r.get("place_reached"),
            last_chain=r.get("last_chain"),
            exit_in_phase=r.get("retract_phase_exit"),
            verified_to_ms=num(r, "observed_s") * 1000 if available(r.get("observed_s")) else None,
        )
        for field in (
            "ms",
            "remaining_s",
            "estimated_need_s",
            "lag_ms",
            "public_pass",
            "visible_xy_mm",
            "source_xy_mm",
            "actual_xy_mm",
            "visible_mm_s",
            "actual_mm_s",
            "actual_B",
            "actual_pads",
            "cutoff_pass",
            "passing_ends_from_ms",
            "passing_ends_to_ms",
            "last_observed_pass",
        ):
            item[field] = x.get(field)
        for field in (
            "median_five_xy_mm",
            "visible_pad",
            "visible_support",
            "mean_jaw_mm",
            "force_N",
            "true_held",
            "held_to_cutoff",
            "last_z_mm",
        ):
            item[field] = t.get(field)
        result.append(item)
    return result


def timing(load):
    """The additional XR latency can precede the write. Keep three clocks distinct."""
    from statistics import median

    data = []
    ledger = load("ledger")
    commands = load("commands")
    for delay in ("0", "40"):
        group = [r for r in ledger if r["delay_ms"] == delay]
        motions = [
            c
            for c in commands
            if c["delay_ms"] == delay and c["phase"] == "DESCEND_PLACE" and c["op"] == "submit"
        ]

        def total(key, records=group):
            return sum(int(row[key]) for row in records if available(row.get(key)))

        active = [c for c in motions if c["accepted"] == "1"]
        out = dict(
            delay_ms=delay,
            n=len(group),
            started=total("started"),
            finished=total("finished"),
            n_clock=sum(available(r.get("motion_proposals")) for r in group),
            sent_all=total("commands_sent"),
            withdrawn_all=total("withdrawals"),
            busy_all=total("busy"),
            place_proposed=len(motions),
            place_withdrawn=sum(c["state"] == "withdrawn" for c in motions),
            place_busy=sum(c["rx"] == "busy" for c in motions),
            place_driven=len(active),
            dropped_frames=total("dropped_frames"),
        )
        check(
            out["place_driven"] == total("motion_driven")
            and out["place_proposed"] == total("motion_proposals"),
            "incompatible command counts",
        )
        timings = dict(
            capture_to_decision_ms=[
                10 * (int(c["propose"]) - int(c["visual_src"])) for c in active
            ],
            decision_to_writer_ms=[10 * int(c["advance"]) for c in active],
            send_to_receiver_wall_ms=[float(c["send_to_rx_ms"]) for c in active],
            decision_to_drive_ms=[int(c["drive_ms"]) - 10 * int(c["propose"]) for c in active],
        )
        for name, values in timings.items():
            for k, fn in [("min", min), ("median", median), ("max", max)]:
                out[k + "_" + name] = fn(values) if values else None
            check(not values or min(values) >= 0, "negative latency")
        data.append(out)
    return data


def collect(root):
    entries = {}

    def load(name):
        if name not in entries:
            entries[name] = rows(root / (name + ".csv"))
        return entries[name]

    pairs = exposure(load)
    alerts, signals = warning(load)
    results = dict(
        exposure=pairs,
        exposure_counts=group_summary(pairs),
        original_alerts=alerts,
        original_signals=signals,
        uncredited=refusal_evidence(load),
        timing=timing(load),
    )
    source = {name: sha(root / (name + ".csv")) for name in sorted(entries)}
    return results, source


def publish(root, out):
    result, source = collect(root)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, content in result.items():
        csvfile(
            out / (name + ".csv"),
            content,
            columns=None if content else ["stage", "block_id", "order"],
        )
    save(out / "inputs.json", source)
    print(root.name, {name: len(content) for name, content in result.items()})


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=["D", "V"])
    cli.add_argument("output", type=Path)
    cli.add_argument("--reports", type=Path, default=REPORT)
    opt = cli.parse_args()
    publish(opt.reports / opt.stage, opt.output)
