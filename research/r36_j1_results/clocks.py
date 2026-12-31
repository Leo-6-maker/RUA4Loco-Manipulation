"""Read-only age sensitivity at actually reached choices in the stopped batch.

Only the D3 uncertainty surcharge changes in the offline column. Never write
a modified observation to a record, fake a missing publication or roll forward.
The formulas below apply to the parallel B station, after D3 eligibility.
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from .audit_io import ROOT, check, digest, encode, read, read_csv, sha, table, verify_design


def budget(fields, age):
    check(isinstance(age, int) and age >= 0, "invalid vision age")
    x, y, yaw, u, v, gx, gy = (
        float(fields[k]) for k in ("bx", "by", "yaw", "ox", "oy", "gx", "gy")
    )
    t = (4200 - int(fields["tick"])) / 100
    c, s = math.cos(yaw), math.sin(yaw)
    dx, dy = c * (u - x) + s * (v - y), c * (v - y) - s * (u - x)
    inset = min(0.020, 0.004 * age)
    time = min(0.60, 0.10 * age)
    reach = min(dx - 0.360 - inset / 2, 0.460 - inset / 2 - dx, 0.165 - inset - abs(dy))
    ok = abs(math.remainder(yaw, 2 * math.pi)) <= 0.35 and reach >= 0
    dock_x, dock_y = min(u - 0.415, 0.010), v
    viable = -0.250 <= dock_x <= 0.015 and 0.25 <= dock_y <= 1.35
    base = 15.00 if abs(dock_y - y) > 0.08 or x > 0.03 else 11.20
    if abs(gy - dock_y) > 0.165 or not 0.360 <= gx - dock_x <= 0.460:
        base += 2.50
    a, b = round(t - 10.20 - time, 4), round(t - base - time, 4)
    action = "ARM" if ok and a >= 0 else ("BASE" if viable and b >= 0 else "HOLD")
    return dict(action=action, arm_envelope_mm=1000 * reach, arm_slack_s=a, base_slack_s=b)


def sensitivity(rows):
    output = []
    for z in rows:
        if z["point"] != "D3":
            continue
        a, b = (budget(z, int(z[k])) for k in ("repeat_age", "source_age"))
        check(
            a["action"] == z["action"]
            and a["arm_slack_s"] == float(z["ARM_margin_s"])
            and a["base_slack_s"] == float(z["BASE_margin_s"]),
            "repeat-age disagreement",
        )
        output.append(
            {
                **{
                    k: z[k]
                    for k in (
                        "order",
                        "block_id",
                        "arm",
                        "tick",
                        "choice_sha256",
                        "repeat_age",
                        "source_age",
                    )
                },
                **{"v2_" + k: v for k, v in a.items()},
                **{"total_" + k: v for k, v in b.items()},
                "different": a["action"] != b["action"],
            }
        )
    return output


def extract(root, evidence):
    trace = {x["path"]: x["sha256"] for x in read_csv(evidence / "raw_index.csv")}
    commands = {(r["order"], r["cid"]): r for r in read_csv(evidence / "commands.csv")}
    cases = {(r["order"], r["tick"]): r for r in read_csv(evidence / "selector.csv")}
    seen = set()
    rows = []
    for cell in verify_design(ROOT, root):
        n = str(cell["order"])
        if int(n) > 22 or cell["policy"] != "H2":
            continue
        name = cell["run_id"] + "/record.json"
        check(digest(root / name) == trace[name], "unsealed record")
        for decision in read(root / name)["choices"]:
            v, wire = decision["view"], decision["wire"]
            row = v["row"]
            tick = int(row[0])
            k = (n, str(tick))
            src = cases[k]
            check(
                k not in seen
                and sha(encode(v)) == src["choice_sha256"] == decision["view_sha256"]
                and wire["row"] == row,
                "choice mismatch",
            )
            seen.add(k)
            check(
                tick - wire["vision_source_tick"]
                == int(src["source_age"])
                == int(src["repeat_age"]) + 3
                and tick - wire["vision_last_update_tick"] == int(src["repeat_age"]),
                "age mismatch",
            )
            prev = v["descent"]
            restricted = v["available"] == ["H1"]
            cause = "open"
            if restricted:
                if v["wait_elapsed_ticks"] >= 18:
                    cause = "elapsed"
                elif prev and prev["active_tick"] is None:
                    cause = "no_visible_active_id"
                else:
                    raise ValueError("unexplained restriction")
            check(
                restricted == decision["fallback"] and decision["timeout"] == (cause == "elapsed"),
                "inconsistent gate",
            )
            if src["point"] == "D3":
                check(
                    wire["station_b_yaw_rad"] == 0
                    and set(v["available"]) == {"H1", "ARM", "BASE", "HOLD"}
                    and src["ARM_test"] == src["BASE_test"] == "ok",
                    "different site or availability",
                )
            values = {
                k: src[k]
                for k in (
                    "order",
                    "block_id",
                    "arm",
                    "point",
                    "tick",
                    "choice_sha256",
                    "action",
                    "source_age",
                    "repeat_age",
                    "ARM_margin_s",
                    "BASE_margin_s",
                )
            }
            fields = dict(
                zip(
                    ("bx", "by", "yaw", "ox", "oy", "gx", "gy"),
                    [row[15], row[16], row[42], *row[30:32], *v["goal_xy"]],
                    strict=True,
                )
            )
            rows.append(
                dict(
                    **values,
                    **fields,
                    option_gate=cause,
                    previous_descent=prev["cid"] if prev else None,
                    visible_active_tick=prev["active_tick"] if prev else None,
                    previous_rx_offline=commands[n, str(prev["cid"])]["rx"] if prev else None,
                    previous_rx_tick_offline=commands[n, str(prev["cid"])]["rx_tick"]
                    if prev
                    else None,
                    elapsed=v["wait_elapsed_ticks"],
                    allowed=v["available"],
                )
            )
    check(seen == set(cases), "lost choices")
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("raw", "evidence", "out"):
        p.add_argument("--" + arg, type=Path, required=True)
    args = p.parse_args()
    views = extract(args.raw, args.evidence)
    cells = sensitivity(views)
    args.out.mkdir(exist_ok=False)
    table(args.out / "clock_sources.csv", views)
    table(args.out / "age_sensitivity.csv", cells)
    print(f"{len(views)} sealed decisions, {len(cells)} observed D3 comparisons")
