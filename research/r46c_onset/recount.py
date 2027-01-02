"""Public recount. Keep denominator, opportunities, anchors, physical outcomes and J distinct."""

import csv
import re
from collections import defaultdict
from pathlib import Path
from statistics import median

from research.r46c.archives import require, save

from .sources import AGY, blob, check_base, panel

KEY = ("source_sha", "stage", "block", "arm", "run_id", "attempt", "order", "seal")
OUT = Path(__file__).resolve().parents[2] / "reports" / "r46c_onset"


def rows(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def link(left, right):
    def key(r):
        return tuple(r[x] for x in KEY)

    db = {key(r): r for r in right}
    require(len(left) == len(right) == len(db), "cardinality")
    return [r | db.pop(key(r)) for r in left]


def migration(path=OUT):
    merged = link(rows(path / "votes_m.csv"), rows(path / "score_m.csv"))
    require(len({r["block"] for r in merged}) == 96, "allocation")
    for r in merged:
        if r["status"] == "candidate":
            require(
                r["decision_state"] == "sent"
                and r["cid"] == r["walk_cid"]
                and r["gate"] == "allow"
                and r["authorized"] == "1"
                and r["epoch"] == r["walk_epoch"],
                "action",
            )
            require(
                r["s1"] == ("soft_start" if float(r["reach_mm"]) >= 435 else "unchanged"), "vote"
            )
        else:
            require(not r["walk_k"] and r["status"] == "outside", "unexamined proposal")
        require(int(r["J"]) == int(r["at42"]) * int(r["exit42"]) * int(r["accept"]), "joint")
        r.update(
            parity=("even", "odd")[int(r["relative"]) % 2],
            early=int(bool(r["edge_floor_ms"])),
            near=int(r["edge_floor_region"] == "A_side"),
            floor=int(bool(r["floor_ms"])),
            entered=int(bool(r["walk_k"])),
            wrong_anchor=int(bool(r["lag_ms"]) and int(r["lag_ms"]) != 0),
            docking=int(bool(int(r["prior_walk"]))),
            retreated=int(r["at42"]) * int(r["exit42"]),
        )
    return merged


def crosscheck(merged):
    lines = (
        blob(AGY, "reports/r46a/REPORT.md").decode().split("### 3.3", 1)[1].split("### 3.4", 1)[0]
    )
    db = {r["block"]: r for r in merged if r["early"]}
    out = []
    for line in lines.splitlines():
        if not line.startswith("| `R45_M_"):
            continue
        key, delay, phase, clock, off, impact, floor, xy, mx, peak, region = [
            x.strip(" `") for x in line.strip("|").split("|")
        ]
        r = db.pop(key)
        dx, dy = map(float, xy.strip("()").split(","))
        diffs = [
            float(r["edge_floor_mx"]) + 390 - dx,
            220 - float(r["edge_floor_my"]) - dy,
            float(r["edge_floor_mx"]) - float(mx),
            float(r["edge_max_y_until_floor"]) - float(peak),
        ]
        d, p = phase.split(" / ")
        k, slip, h = re.findall(r"-?\d+", clock)
        exact = (delay, p, k, slip, h, off, impact, floor, region) == (
            r["xr"],
            r["shift"],
            r["walk_k"],
            r["sl_k"],
            str(int(r["lag_ms"]) // 2),
            r["edge_off_ms"],
            r["edge_impact_ms"],
            r["edge_floor_ms"],
            "A_near_edge" if r["near"] else "other",
        )
        out.append(
            dict(
                block=key,
                s1=r["s1"],
                reach_mm=r["reach_mm"],
                at42=r["at42"],
                J=r["J"],
                relative=r["relative"],
                absolute=r["phase"],
                agy_phase=d,
                match_relative=int(r["relative"] == d),
                match_absolute=int(r["phase"] == d),
                time_region_shift_match=int(exact),
                **{
                    k: round(x, 5)
                    for k, x in zip(
                        ["x_diff", "y_diff", "mx_diff", "maxY_diff"], diffs, strict=True
                    )
                },
                within_rounding=int(max(map(abs, diffs)) <= 0.0051),
            )
        )
    require(not db and len(out) == 10, "events")
    return out


def strata(data):
    result = []
    for fields in (
        "",
        "s1",
        "parity s1",
        "xr s1",
        "relative s1",
        "walk_delay_ms s1",
        "xr parity s1",
        "xr relative walk_delay_ms s1",
        "relative prior_walk prior_cancel walk_epoch s1",
    ):
        dims = fields.split()
        by = defaultdict(list)
        for r in data:
            by[tuple(r[k] for k in dims)].append(r)
        for key, group in sorted(by.items()):
            out = dict(group=fields or "all", **dict(zip(dims, key, strict=True)), n=len(group))
            for (
                k
            ) in "entered wrong_anchor docking early near floor at42 retreated accept J".split():
                out[k] = sum(int(r[k]) for r in group)
            for k in "reach_mm clip_x target_dx t100_base t100_arm t100_tcp edge_off_vx edge_impact_mx".split():
                val = [float(r[k]) for r in group if r[k]]
                out[k + "_median"] = round(median(val), 5) if val else None
            result.append(out)
    return result


def main(dest):
    check_base()
    merged = migration(dest)
    save(dest / "agy_check.csv", crosscheck(merged))
    save(dest / "strata_m.csv", strata(merged))
    print(len(panel()), "fixed sources;", len(merged), "M V")


if __name__ == "__main__":
    import sys

    main(Path(sys.argv[1]) if len(sys.argv) > 1 else OUT)
