"""Exploratory overlap checks. Advisory labels are not treatment arms."""

import argparse
import math
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from statistics import median

from research.r46c.archives import require, save

from .recount import OUT, migration, rows
from .sources import PUB, panel


def common(data, fields=("relative", "xr", "walk_delay_ms")):
    cells = defaultdict(list)
    for r in data:
        if r["anchor"] == "aligned" and r["parity"] == "even":
            cells[tuple(r[f] for f in fields)].append(r)
    for key, group in sorted(cells.items()):
        slow = [r for r in group if r["s1"] == "soft_start"]
        stay = [r for r in group if r["s1"] == "unchanged"]
        yield dict(zip(fields, key, strict=True)), slow, stay


def compare(data):
    # Standardise only within strata with both advice labels, using their pooled frequencies.
    parts = []
    for name, dims in (
        ("pooled", ()),
        ("phase", ("relative",)),
        ("full", ("relative", "xr", "walk_delay_ms")),
    ):
        for what in ("near", "at42", "retreated", "J"):
            counts = []
            for _key, slow, stay in common(data, dims):
                counts.append(
                    (
                        len(slow),
                        len(stay),
                        sum(int(r[what]) for r in slow),
                        sum(int(r[what]) for r in stay),
                    )
                )
            seen = [(a, b, x, y) for a, b, x, y in counts if a * b]
            n = sum(a + b for a, b, x, y in seen)
            s1 = sum(Fraction((a + b) * x, a) for a, b, x, y in seen) / n
            s2 = sum(Fraction((a + b) * y, b) for a, b, x, y in seen) / n
            d = s1 - s2
            without = []
            for a, b, x, y in seen:
                if n > a + b:
                    without.append(
                        (d * n - (a + b) * (Fraction(x, a) - Fraction(y, b))) / (n - a - b)
                    )
            parts.append(
                dict(
                    strata=name,
                    endpoint=what,
                    total_groups=len(counts),
                    both_groups=len(seen),
                    n=n,
                    covered_soft=sum(a for a, b, _, _ in seen),
                    covered_unchanged=sum(b for a, b, _, _ in seen),
                    descriptive_soft=float(s1),
                    descriptive_keep=float(s2),
                    gap_pp=float(100 * d),
                    leave_stratum_min_pp=float(min(without) * 100) if without else None,
                    leave_stratum_max_pp=float(max(without) * 100) if without else None,
                )
            )
    return parts


def speeds():
    raw = rows(PUB / "onsets.csv") + rows(PUB / "others.csv")
    motion = {(r["cohort"], r["order"]): r for r in rows(PUB / "motion.csv")}
    out = []
    for r in raw:
        m = motion.pop((r["cohort"], r["order"]))
        require(
            m["block"] == r["block"]
            and m["arm"] == r["arm"]
            and bool(r["walk_k"]) == bool(m["nominal_mm"]),
            "motion",
        )
        if not r["walk_k"]:
            continue
        # Original four-decimal rounding. This is a command norm, not COM speed.
        out.append(
            dict(
                cohort=r["cohort"],
                block=r["block"],
                arm=r["arm"],
                cmd_m_s=round(4 * float(m["nominal_mm"]) / int(r["walk_live_ms"]), 7),
                rounding_m_s=0.0002 / int(r["walk_live_ms"]),
            )
        )
    require(not motion and len(out) == 721, "coverage")
    return out


def errors(votes, measure, names=("direct", "level", "unadjusted", "simple", "corrected")):
    result = []
    for label, rows0 in (
        ("all", measure),
        ("dock", [q for q in measure if q["dock"] == "1"]),
        ("no_dock", [q for q in measure if q["dock"] == "0"]),
    ):
        for name in names:
            values = [float(r[name]) - float(r["clip"]) for r in rows0]
            abses = sorted(map(abs, values))
            worst = max(rows0, key=lambda r: abs(float(r[name]) - float(r["clip"])))
            result.append(
                dict(
                    cohort=votes,
                    group=label,
                    estimate=name,
                    n=len(values),
                    bias=sum(values) / len(values),
                    mae=sum(abses) / len(abses),
                    medae=median(abses),
                    p95=abses[math.ceil(0.95 * len(values)) - 1],
                    max_abs=abses[-1],
                    worst=worst["block"],
                )
            )
    return result


def run(folder):
    save(folder / "overlap_m.csv", compare(migration()))
    ids = {p["source"] for p in panel()}
    old = speeds()
    f = [
        math.hypot(float(r["vx"]), float(r["vy"]))
        for r in rows(OUT / "candidate_mapping.csv")
        if r["candidate"] == "F"
    ]
    groups = [("old_SL", old), ("old_SL_V", [i for i in old if i["arm"] == "V"])]
    save(
        folder / "support.csv",
        [
            dict(
                population=pop,
                n=len(g),
                min_possible=min(i["cmd_m_s"] - i["rounding_m_s"] for i in g),
                max_possible=max(i["cmd_m_s"] + i["rounding_m_s"] for i in g),
                f_min=min(f),
                f_max=max(f),
                possibly_at_or_below_max_f=sum(
                    i["cmd_m_s"] - i["rounding_m_s"] <= max(f) for i in g
                ),
            )
            for pop, g in groups
        ],
    )
    lift = rows(folder / "lift_v.csv")
    save(
        folder / "forecast_error.csv",
        errors("M", [r for r in lift if r["block"].startswith("R45_M_")])
        + errors("panel", [r for r in lift if r["block"] in ids]),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    run(p.parse_args().folder)
