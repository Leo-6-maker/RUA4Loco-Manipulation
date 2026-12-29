"""Small public recount of timing opportunities, distinct from the physical score."""

import json
import sys
from collections import Counter, defaultdict
from statistics import median

from research.r37.records import check, data, rows, save

from .recount import BASE, DONE, audited


def recovery(x):
    """Actual pre-existing grants only. A threshold comparison is not a simulated cutoff."""
    value = [t for t in x if t["kind"] == "grant" and t["exception"] == "0"]
    check(all(t["route"] == "arm_only" and t["need_s"] == "10.8" for t in value), "mixed routes")
    n = len(value)

    def lag(t, event):
        return int(t[event]) - 10 * int(t["tick"]) if t[event] != "NA" else None

    def samples(event):
        a = [lag(t, event) for t in value]
        known = [z for z in a if z is not None]
        return dict(
            n=len(known),
            min_ms=min(known, default=None),
            median_ms=median(known) if known else None,
            max_ms=max(known, default=None),
        )

    def within(t, event, ms):
        elapsed = lag(t, event)
        return elapsed is not None and 0 <= elapsed <= ms

    return dict(
        n=n,
        **{
            key: samples(key)
            for key in ("close_ms", "relift_ms", "open_ms", "stable_ms", "retreat_ms", "claim_ms")
        },
        observed_by_ms={
            str(b): dict(
                stable=sum(within(t, "stable_ms", b) for t in value),
                stable_and_retreat=sum(
                    within(t, "stable_ms", b) and within(t, "retreat_ms", b) for t in value
                ),
                claimed=sum(within(t, "claim_ms", b) for t in value),
            )
            for b in (9800, 10800)
        },
    )


def passive(physical, x):
    groups = defaultdict(list)
    for v in x:
        key = v["block_id"]
        groups[key].append(v)
        y = physical[v["run_id"]]
        check(
            y["block_id"] == key
            and y["arm"] == v["arm"]
            and y["at42"] == v["at42"]
            and int(v["off_ms"]) <= int(v["verified_ms"]) < int(v["cut_ms"])
            and int(v["aligned_steps"]) * 2 == int(v["off_ms"]) - int(v["on_ms"])
            and int(v["offset_ms"]) == int(v["on_ms"]) - int(v["open_ms"]) == 920,
            "passive comparison",
        )
    pairs = []
    for key, case in groups.items():
        if len(case) < 2:
            continue
        a, b = sorted(case, key=lambda z: int(z["aligned_pad_ms"]))
        check(
            len(case) == 2
            and a["nominal_y_Ns"] == b["nominal_y_Ns"]
            and a["template"] == b["template"],
            "different force",
        )
        delta = int(b["aligned_pad_ms"]) - int(a["aligned_pad_ms"])

        def report(a, b, key):
            return round(abs(float(b[key])) - abs(float(a[key])), 6)

        pairs.append(
            dict(
                block=key,
                extra_pad_ms=delta,
                longer=b["arm"] if delta else None,
                **{
                    k: report(a, b, k) if delta else None
                    for k in ("dy_force_mm", "dy_to_500_after_end_mm", "verify_error_mm", "at42")
                },
            )
        )

    def dist(field):
        vals = [float(r[field]) for r in x]
        return [min(vals), median(vals), max(vals)]

    return dict(
        n=len(x),
        pairs_longer_minus_shorter_abs=pairs,
        early_settled=sum(
            v["first_settled_end_ms"] != "NA" and int(v["first_settled_end_ms"]) <= int(v["on_ms"])
            for v in x
        ),
        settled_just_before=sum(int(t["settled_before_wrench"]) for t in x),
        loss_then_touch_without_b=sum(
            int(v["aligned_b_loss_ms"]) < int(v["aligned_retouch_ms"])
            and v["aligned_b_at_touch"] == "0"
            for v in x
        ),
        distribution_min_median_max={
            k: dist(k)
            for k in (
                "drift_to_force_mm",
                "onset_error_mm",
                "end_force_error_mm",
                "verify_error_mm",
                "aligned_b_loss_ms",
                "aligned_retouch_ms",
                "aligned_pad_ms",
            )
        },
        above15_at_verify=sum(float(t["verify_error_mm"]) > 15 for t in x),
        verification=Counter(t["verify_kind"] for t in x),
        counts={
            k: sum(int(t[k]) for t in x)
            for k in (
                "left_raw_mismatch_steps",
                "right_raw_mismatch_steps",
                "b_raw_mismatch_steps",
                "aligned_steps",
                "free_steps",
                "supported_at_detach",
                "pad_earlier",
            )
        },
    )


def derive():
    active = {v["run_id"]: v for v in audited().values()}
    finished = {k: v for k, v in active.items() if v["finished"] == "1"}
    s = rows(BASE / "impulse.csv")
    check(
        len(finished) == len(s) and set(finished) == {v["run_id"] for v in s},
        "exposure denominator",
    )
    decisions = rows(BASE / "verification.csv")
    native = [v for v in decisions if v["stage"] != "38A1"]
    pairs = rows(BASE / "prefix_comparisons.csv")
    veto = rows(BASE / "withdrawals.csv")
    check(len(veto) == sum(int(v["withdrawals"]) for v in active.values()), "withdrawals")
    offers = rows(BASE / "alternatives.csv")
    check(
        all(v["alternative_writes"] == "0" and v["alternative_at42"] == "NA" for v in offers),
        "shadow",
    )
    detail = {}
    for g in DONE:
        trials = [r for r in pairs if r["stage"] == g]
        check(all(r["equal_source"] != "NA" for r in trials if r["divergence"] != "NA"), "bad fork")
        detail[g] = dict(
            equal_before_fork_or_stop=sum(int(r["equal_decisions"]) for r in trials),
            fork_ticks={
                r["block"]: int(r["divergence"]) for r in trials if r["divergence"] != "NA"
            },
            unexecuted_reverse_choices={
                arm: [
                    q["block"]
                    for q in offers
                    if q["stage"] == g and q["alternative"] == arm and q["divergence"] != "NA"
                ]
                for arm in sorted({z["alternative"] for z in offers if z["stage"] == g})
            },
        )
    for q in data(BASE / "NR02_boundary.json"):
        check(
            q["run_id"] in finished and q["at42"] == int(active[q["run_id"]]["at42"]), "boundary id"
        )
    return dict(
        prefixes=detail,
        passive=passive(finished, s),
        ordinary_h1=dict(
            pressure=recovery([x for x in decisions if x["stage"] == "38A1"]),
            native=recovery(native),
            native_C2=recovery([x for x in native if x["arm"] == "C2"]),
            native_0=recovery(
                [
                    x
                    for x in native
                    if x["block"]
                    in {r["block_id"] for r in finished.values() if r["delay_ms"] == "0"}
                ]
            ),
            native_40=recovery(
                [
                    x
                    for x in native
                    if x["block"]
                    in {r["block_id"] for r in finished.values() if r["delay_ms"] == "40"}
                ]
            ),
        ),
        verification_count=len(decisions),
        withdrawals=Counter(v["reason"] for v in veto),
        recorded_writes=sum(int(r["writes"]) for r in active.values()),
        complete_counts={
            k: sum(int(r[k]) for r in finished.values())
            for k in (
                "accepted",
                "first_drive_count",
                "proxy_count",
                "recoveries",
                "recontacts",
                "base_repositions",
                "solve_updates",
                "actor_updates",
                "control_cycles",
            )
        },
    )


if __name__ == "__main__":
    doc = derive()
    if len(sys.argv) == 2:
        save(sys.argv[1], doc)
    else:
        check(data(BASE / "effects.json") == doc, "published effects differ")
    print(json.dumps(doc["prefixes"], sort_keys=True))
