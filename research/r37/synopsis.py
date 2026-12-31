"""Summarize the stopped study without a native dependency or any external access.

Read the archived compact measurements. Keep D and V separate in every count.
Only checksums and compact evidence are public. This entry does not verify the
underlying 500 Hz source streams or launch attestation.
"""

import argparse
import statistics
from collections import Counter
from pathlib import Path

from .records import REPORT, check, csvfile, data, rows, save


def f(row, k):
    return float(row[k])


def rate(items, k):
    return sum(x[k] == "1" for x in items)


def binary(items, k, gt):
    a = Counter((f(r, k) < 0, f(r, gt) < 0) for r in items)
    return dict(
        n=len(items),
        negative=a[1, 1] + a[0, 1],
        miss=a[0, 1],
        false_overlap=a[1, 0],
        mae_median_mm=statistics.median(abs(f(r, k) - f(r, gt)) for r in items),
    )


def joined(root, table):
    """Additive export by *phase*, never pool trials or fill missing effects."""
    all_rows = []
    for stage in ("D", "V"):
        samples = rows(root / stage / (table + ".csv"))
        check(samples and all(x["stage"] == stage for x in samples), "bad joined phase")
        all_rows.extend(samples)
    columns = list(dict.fromkeys(k for x in all_rows for k in x))
    return [{k: x.get(k, "NA") for k in columns} for x in all_rows]


def audit_motion(root):
    base = root / "incident"
    trajectory = rows(base / "motion.csv")
    span = rows(base / "height.csv")
    event = data(base / "events.json")
    by_time = {int(x["ms"]): x for x in trajectory}
    alarm = event["receipt"]["alarm"]
    check(
        len(trajectory) == len(by_time)
        and max(by_time) == 6128
        and int(by_time[6128]["k"]) + 1 == alarm["step"] == 8885
        and event["receipt"]["status"] == "safety"
        and event["receipt"]["claim_tick"] is None
        and event["receipt"]["post_alarm_writes"] == 0
        and all(v["pad"] == "0" and v["table"] == "1" for v in trajectory),
        "unobserved state or stop mismatch",
    )
    for r in span:
        a, b = int(r["start_ms"]), int(r["end_ms"])
        delta = f(by_time[b], "wrist_mm") - f(by_time[a], "wrist_mm")
        check(
            abs(delta - f(r, "delta_mm")) < 1e-7
            and abs(delta - sum(f(r, k) for k in ("height_mm", "attitude_mm", "arm_mm", "edge_mm")))
            < 1e-7
            and abs(f(r, "arm_mm") - sum(f(r, f"joint{j}_mm") for j in range(1, 7))) < 1e-8,
            "kinematic balance",
        )
    a = next(q for q in rows(root / "pickup/first_pick.csv") if q["name"] == "V-17")
    check(
        int(a["stop_ms"]) == 6130 and int(a["last_ms"]) == 6128 and int(a["close_rx_ms"]) == 6080,
        "pickup chronology",
    )
    for t, field in [
        (6050, "wrist_at_decision_mm"),
        (6080, "wrist_at_close_mm"),
        (6128, "last_wrist_mm"),
    ]:
        check(abs(f(a, field) - f(by_time[t], "wrist_mm")) < 1e-7, "different geometric clocks")
    first = next(t for t in sorted(by_time) if f(by_time[t], "cube_gap_mm") >= 0)
    check(first > min(by_time) and first - 2 in by_time, "incomplete threshold crossing")
    return dict(
        first_nonnegative_ms=first,
        alarm_ms=int(a["stop_ms"]),
        samples=len(trajectory),
        wrist_loss_mm=f(by_time[6050], "wrist_mm") - f(by_time[6128], "wrist_mm"),
        post_close_tcp_drop_mm=f(by_time[6080], "tcp_mm") - f(by_time[6128], "tcp_mm"),
    )


def geometry(root):
    panel = rows(root / "contact/windows.csv")
    detail = rows(root / "contact/episodes.csv")
    counts = Counter()
    for v in panel:
        for field in (
            "n",
            "pad_reference",
            "support_reference",
            "pad_aligned",
            "support_aligned",
            "pad_late",
            "pad_early",
            "support_late",
            "support_early",
            "analytic_checks",
        ):
            counts[field] += int(v[field])
        spans = [x for x in detail if all(v[k] == x[k] for k in ("name", "station", "segment"))]
        check(
            int(v["n_spans"]) == len(spans)
            and sum(int(x["duration_ms"]) for x in spans) == int(v["overlap_ms"])
            and float(v["max_difference_mm"]) < 1e-7,
            "invalid geometric coverage",
        )
    check(not counts["pad_aligned"] and not counts["support_aligned"], "geometry clock failed")
    counts.update(windows=len(panel), spans=len(detail))
    return dict(counts)


def outgoing(root):
    all_rows = rows(root / "outgoing/departures.csv")
    events = rows(root / "outgoing/visibility.csv")
    result = {}
    for src in ("R34", "J1", "D", "V"):
        w = [x for x in all_rows if x["cohort"] == src]

        def grouping(v):
            y = [f(q, "falls_to_min_mm") for q in v]
            return dict(
                n=len(v),
                median_loss_mm=statistics.median(y),
                max_loss_mm=max(y),
                table=rate(v, "table_alarm"),
                endpoint_below=sum(f(q, "margin_mm") < 0 for q in v),
                **{"loss_gt_" + str(m): sum(a > m for a in y) for m in (1, 2, 5, 10)},
            )

        check(
            all(
                abs(f(q, "falls_to_min_mm") - f(q, "initial_wrist_mm") + f(q, "wrist_min_mm"))
                < 1e-8
                and abs(
                    f(q, "target_at_wrist_min_mm")
                    - f(q, "actual_at_wrist_min_mm")
                    + f(q, "target_deficit_at_min_mm")
                )
                < 1e-8
                and f(q, "initial_lag_mm") > 0
                for q in w
            ),
            "reference delta",
        )
        result[src] = dict(
            n=len(w),
            overlap=grouping([x for x in w if f(x, "at_up_gap_mm") < 0]),
            apart=grouping([x for x in w if f(x, "at_up_gap_mm") >= 0]),
            caught_up=sum(x["first_reference_ge_actual_ms"] != "NA" for x in w),
        )
        if src == "R34":
            continue
        cases = [x for x in events if x["cohort"] == src]
        result[src]["same_tick"] = {}
        for key in ("final_approach", "close", "final_place", "open", "up"):
            values = [x for x in cases if x["point"] == key]
            result[src]["same_tick"][key] = {
                k: binary(values, k, "same_tick_mm") for k in ("visible_mm", "trailing5_mm")
            }
        driven = {(x["name"], x["segment"]): x for x in cases if x["point"] == "up"}
        check(
            len(driven) == len(w)
            and all(
                abs(f(driven[x["name"], x["segment"]], "bound_mm") - f(x, "at_up_gap_mm")) < 1e-7
                for x in w
            ),
            "proposal vs physical separation",
        )
    return result


def calls(root, stage):
    x = [t for t in rows(root / "diagnostics/terminal.csv") if t["stage"] == stage]
    seen = rows(root / stage / "transitions.csv")
    recent = {(a["order"], a["tick"]): a for a in seen}
    for i in x:
        d = recent[i["order"], i["tick"]]
        check(
            abs(f(i, "alternate_xy5_mm") - f(d, "median_five_xy_mm")) < 1e-7
            and abs(
                f(i, "current_truth_mm")
                + f(i, "radial_delay_term_mm")
                + f(i, "radial_noise_term_mm")
                - f(i, "xy_mm")
            )
            < 1e-7,
            "observation decomposition",
        )
    return dict(
        n=len(x),
        observed=rate(x, "observed_pass"),
        prior=rate(x, "physical_prior_200ms"),
        observed_mismatch=[
            r["order"] for r in x if r["observed_pass"] != r["physical_prior_200ms"]
        ],
        offline5_mismatch=[
            r["order"] for r in x if r["same_frame_xy5_pass"] != r["physical_prior_200ms"]
        ],
        max_pass_mm=max(f(r, "current_truth_mm") for r in x if r["physical_prior_200ms"] == "1"),
        min_other_mm=min(f(r, "current_truth_mm") for r in x if r["physical_prior_200ms"] == "0"),
    )


def activity(root, stage):
    v = rows(root / stage / "choices.csv")
    p = rows(root / stage / "placements.csv")
    moves = [x for x in v if x["move"] == "1"]
    bound = [x for x in moves if x["rx"] == "submit"]
    estimated = [x for x in moves if x["lower"] != "NA"]
    support = [x for x in moves if x["support_proxy"] == "1"]
    positive = [x for x in bound if x["support_proxy"] == "1"]
    cfg = rows(root / stage / "ledger.csv")
    tapes = [x for x in rows(root / "diagnostics/tapes.csv") if x["stage"] == stage]
    expected = {
        x["order"] for x in cfg if x["started"] == "1" and (stage == "V" or x["arm"] == "C0")
    }
    check(
        len(tapes) == 4 * len(expected)
        and {(x["order"], x["candidate"]) for x in tapes}
        == {(t, "C" + str(k)) for t in expected for k in range(4)}
        and all(
            x["alternative_outcome"] == "NA"
            and (x["factual"] != "1" or x["first_difference"] == "NA")
            for x in tapes
        ),
        "missing replay or leaked outcome",
    )
    check(
        len(bound) == sum(int(x["confirmed_before_last"]) for x in p)
        and sum(x["state"] == "withdrawn" for x in moves)
        == sum(int(x["motion_withdrawn"]) for x in cfg if x["motion_withdrawn"] != "NA"),
        "proposals vs drives",
    )
    return dict(
        opportunities=len(v),
        placements=len(p),
        native_moves=len(moves),
        moves_bound=len(bound),
        estimates=len(estimated),
        usable=rate(moves, "usable"),
        negative_lower=sum(f(x, "lower") < 0 for x in estimated),
        smallest_estimated_lower_mm=min(f(x, "lower") for x in estimated),
        up_actual_min_mm=min(f(x, "actual_margin_mm") for x in p),
        placement_support_proxy=len(support),
        support_at_proposal=rate(support, "true_b"),
        proxy_and_bound=len(positive),
        support_at_bind=rate(positive, "at_bind_support"),
        support_in_bound_window=sum(int(x["support_steps"]) > 0 for x in positive),
        wait_ticks=sum(x["action"] == "WAIT" for x in moves),
        release_changes=sum(x["action"] == "RELEASE" for x in moves),
        lengths=dict(sorted(Counter(x["real_moves"] for x in p).items())),
        changes=[
            (x["order"], x["candidate"], x["first_difference"])
            for x in tapes
            if x["first_difference"] != "NA"
        ],
    )


def summary(root):
    return dict(
        incident=audit_motion(root),
        alignment=geometry(root),
        retreat=outgoing(root),
        samples={
            s: dict(placement=activity(root, s), verification=calls(root, s)) for s in ("D", "V")
        },
    )


def run(base, output):
    obj = summary(base)
    target = "diagnostics/synopsis.json"
    if output:
        (output / "diagnostics").mkdir(parents=True, exist_ok=True)
        save(output / target, obj)
    else:
        from .records import canonical

        check(canonical(data(base / target)) == canonical(obj), "published summary mismatch")
    for key in ("ledger", "paired", "first_differences", "exceptions"):
        sheet = joined(base, key)
        if output:
            csvfile(output / (key + ".csv"), sheet)
        else:
            check(sheet == rows(base / (key + ".csv")), "mixed or missing rows")
        print(key, len(sheet))
    print("V", obj["samples"]["V"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=REPORT)
    parser.add_argument("--write", type=Path)
    a = parser.parse_args()
    run(a.reports, a.write)
