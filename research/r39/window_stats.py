"""Recount original timing and geometric selection from public rows only."""

import math
from collections import Counter
from statistics import median

from research.r37.records import check, data, rows
from research.r39.recount import HIST, MON, REPORT

BASE = REPORT / "window"


def dist(tab, col):
    v = [float(x[col]) for x in tab]
    return dict(minimum=min(v), median=median(v), maximum=max(v))


def analyze():
    all_cases = rows(BASE / "timing.csv")
    offered = [x for x in all_cases if x["reason"] == "second"]
    early = [x for x in offered if int(x["t"]) < int(x["active"])]
    for a, b in zip(all_cases, rows(HIST / "pickup.csv"), strict=True):
        check((a["run_id"], a["seal"]) == (b["run_id"], b["seal"]), "different tapes")
    for x in offered:
        before = int(x["t"]) < int(x["active"])
        check(
            int(x["publish_to_submit_ns"]) > 0
            and int(x["active"]) == int(x["rx"]) + 1
            and int(x["free"]) == int(x["rx"]) + 128
            and int(x["first_up_busy_samples"]) == 127
            and x["seen_busy"] == "0"
            and (x["seen_cid"] != x["up"]) == before
            and x["t"] == (x["rx"] if before else x["free"])
            and x["accepted_proposal"] == x["free"],
            "status timing",
        )
        if before:
            check(
                (x["scheduler"], x["disposition"], x["veto"], x["event"])
                in (("R1", "withdrawn", "arm_busy", "NA"), ("R0", "sent", "NA", "busy")),
                "veto attribution",
            )
    grouped = {}
    for ms in ("0", "40"):
        q = [x for x in offered if x["delay_ms"] == ms]
        grouped[ms] = dict(before=sum(x in early for x in q), observed=len(q))
    obs = [q for q in rows(MON / "opportunities.csv") if q["t"] != "NA"]
    geom = rows(BASE / "geometry.csv")
    parts = rows(BASE / "segments.csv")
    for g, q, p in zip(geom, obs, parts, strict=True):
        check(
            g["run_id"] == q["run_id"] == p["run_id"]
            and g["tick"] == q["t"] == p["tick"]
            and g["shadow"] == q["P11"] == p["shadow"],
            "opportunity link",
        )
        check(
            int(q["lead_to_serial_ms"])
            == sum(
                int(p[k])
                for k in (
                    "proposal_to_accepted_ms",
                    "second_rx_to_verify_ms",
                    "verify_to_serial_ms",
                )
            ),
            "exposure duration",
        )
        z, h, d = (float(g[k]) for k in ["signed_height_mm", "horizontal_mm", "distance_mm"])
        check(
            math.isclose(math.hypot(z, h), d)
            and math.isclose(d, float(q["true_near"]))
            and (d >= 80) == (float(g["min_horizontal_margin_mm"]) >= 0),
            "separation",
        )
    action = [q for q in geom if q["shadow"] == "HANDOFF"]
    serial = [q for q in geom if q["shadow"] == "SERIAL"]
    legs = [q for q in parts if q["shadow"] == "HANDOFF"]
    return dict(
        clock=dict(
            population=len(all_cases),
            second=len(offered),
            blocks=len({(x["group"], x["block"]) for x in offered}),
            by_added_ms=grouped,
            premature=len(early),
            premature_disposition=dict(Counter(x["disposition"] for x in early)),
            premature_crossed_15=sum(
                float(x["offer_xy_mm"]) <= 15 < float(x["free_xy_mm"]) for x in early
            ),
            premature_submit_gap_ns=dist(early, "publish_to_submit_ns"),
        ),
        observed_second_up={
            k: dist(legs, k)
            for k in ["proposal_to_accepted_ms", "second_rx_to_verify_ms", "verify_to_serial_ms"]
        },
        geometry=dict(
            serial={k: dist(serial, k) for k in ("true_xy_mm", "distance_mm")},
            handoff={
                k: dist(action, k)
                for k in (
                    "true_xy_mm",
                    "distance_mm",
                    "horizontal_mm",
                    "peak_vertical_mm",
                    "second_up_tcp_arc_mm",
                    "second_up_gain_z_mm",
                    "second_rx_wrist_mm",
                    "serial_wrist_mm",
                    "max_xy_drift_mm",
                )
            },
            outside_through_serial=sum(x["through_serial_outside"] == "1" for x in action),
            distance_class_change_2ms=sum(
                (float(x["distance_mm"]) >= 80) != (float(x["distance_aligned_mm"]) >= 80)
                for x in geom
            ),
        ),
    )


if __name__ == "__main__":
    import json
    import sys

    from research.r37.records import save

    stats = analyze()
    if len(sys.argv) == 2:
        save(sys.argv[1], stats)
    else:
        check(data(BASE / "stats.json") == stats, "different window summaries")
    print(json.dumps(stats, sort_keys=True))
