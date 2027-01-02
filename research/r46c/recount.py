"""CPU-only audit of the public projections. No private archives or Git history needed."""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

from .archives import require, save
from .finish import classify
from .onset import next_inference, step


def read(root, name):
    with (root / (name + ".csv")).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def joined(root):
    rows = {}
    for r in read(root, "onsets") + read(root, "others"):
        key = r["cohort"], r["order"]
        require(key not in rows, "duplicate onset")
        rows[key] = r
    require(len(rows) == 752, "denominator")
    common = "cohort order block arm delay relative phase shift outcome".split()
    for name in ("finish", "motion", "targets", "votes"):
        seen = set()
        for r in read(root, name):
            if name == "votes" and r["template"] != "SL":
                continue
            key = r["cohort"], r["order"]
            a = rows[key]
            require(key not in seen and all(a[k] == r[k] for k in common), "misaligned")
            seen.add(key)
            if name == "votes":
                require(
                    a["arm"] == "V"
                    and a["seal"] == r["seal"]
                    and a["proposal"] == r["proposal"]
                    and a["p_id"] == r["cid"]
                    and a["p_state"] == r["state"],
                    "vote origin",
                )
            a.update(r)
        require(
            seen == {k for k, r in rows.items() if name != "votes" or r["arm"] == "V"},
            "missing source",
        )
    for a in rows.values():
        if a["outcome"] == "NA":
            require(a["stage_loss"] == "unknown" and not a["seal"], "unknown")
            continue
        require(
            int(a["J"]) == int(all(int(a[k]) for k in ("at42", "exit42", "accept"))), "conjunction"
        )
        fields = "at42 J exit42 floor_ms b_close_ms b_lift_ms last_open_ms last_chain detach_ms suffix_ms".split()
        require(
            a["stage_loss"] == classify({k: int(a[k]) if a[k] else None for k in fields}),
            "stage loss",
        )
        if a["walk_k"]:
            d = int(a["walk_drive"])
            require(
                step(d) == int(a["walk_k"])
                and step(next_inference(int(a["phase"]), d)) == int(a["walk_infer_k"])
                and int(a["bind_ms"]) <= int(a["apply_bound_ms"])
                and float(a["error_um"]) < 0.001,
                "clock or target",
            )
            require(
                abs(
                    sum(float(a["t100_" + part]) for part in ("base", "rotation", "arm"))
                    - float(a["t100_tcp"])
                )
                < 0.0001,
                "kinematics",
            )
            require(int(a["slip_steps"]) == 209 and int(a["wrench_steps"]) == 35, "SL")
            if a["edge_floor_ms"]:
                require(
                    int(a["floor_ms"]) == int(a["sl_tick"]) * 10 + int(a["edge_floor_ms"]), "floor"
                )
        require((a["outcome"] == "midgap") == bool(a["edge_floor_region"]), "label")
    return list(rows.values())


def strata(rows):
    buckets = defaultdict(list)
    for a in rows:
        for d, p in (("all", "all"), (a["delay"], a["relative"])):
            buckets[a["cohort"], a["arm"], d, p].append(a)
    kinds = sorted({a["stage_loss"] for a in rows})
    for (c, arm, d, p), group in sorted(buckets.items()):
        loss = Counter(a["stage_loss"] for a in group)
        yield dict(
            cohort=c,
            arm=arm,
            delay=d,
            relative=p,
            n=len(group),
            entered=sum(bool(a["walk_k"]) for a in group),
            A_side=sum(a["edge_floor_region"] == "A_side" for a in group),
            gap_y=sum(a["edge_floor_region"] == "gap" for a in group),
            gap_xy=sum(
                a["edge_floor_region"] == "gap" and 0 <= float(a["edge_floor_mx"]) <= 360
                for a in group
            ),
            at42=sum(a["at42"] == "1" for a in group),
            **{k: loss[k] for k in kinds},
        )


def timing(rows):
    d = defaultdict(list)
    for a in rows:
        if not a["walk_k"]:
            continue
        delay = int(a["walk_delay_ms"])
        d["pooled", "all", delay, "all"].append(a)
        d[a["cohort"], a["arm"], delay, "all"].append(a)
        if a.get("s1"):
            d[a["cohort"], a["arm"], delay, a["s1"]].append(a)
    for (c, arm, delay, vote), group in sorted(d.items()):
        fields = "nominal_mm clip_x target_dx apply_bound_tcp t100_base t100_rotation t100_arm t100_lag_arm t100_tcp t100_obj walk_local100_mm edge_off_vx edge_impact_mx".split()
        yield dict(
            cohort=c,
            arm=arm,
            delay_to_infer=delay,
            s1=vote,
            n=len(group),
            midgap=sum(a["outcome"] == "midgap" for a in group),
            at42=sum(a["at42"] == "1" for a in group),
            J=sum(a["J"] == "1" for a in group),
            **{k: round(median(float(a[k]) for a in group if a[k]), 4) for k in fields},
        )


def paired(rows):
    groups = defaultdict(dict)
    for a in rows:
        if a["cohort"] == "r44G2":
            groups[a["block"]][a["arm"]] = a
    require(len(groups) == 144, "missing pair")
    for k, g in sorted(groups.items()):
        a, b = g["V"], g["R2"]
        require(all(a[i] == b[i] for i in ("delay", "relative", "phase", "shift")), "pairing")
        out = dict(
            block=k,
            V=a["outcome"],
            R2=b["outcome"],
            delay=a["delay"],
            relative=a["relative"],
            V_tick=a["walk_tick"],
            R2_tick=b["walk_tick"],
            V_ms=a["walk_delay_ms"],
            R2_ms=b["walk_delay_ms"],
        )
        if "NA" not in (a["outcome"], b["outcome"]):
            out.update(
                {
                    field: int(b[field]) - int(a[field])
                    for field in ("at42", "J", "exit42", "accept")
                }
            )
        yield out


def overlap(rows):
    """Only descriptive overlap. Groups are defined without looking at outcomes."""
    for include_shift in (False, True):
        groups = defaultdict(list)
        for r in rows:
            if (
                r["cohort"] == "r44G2"
                and r["arm"] == "V"
                and r.get("s1") in {"soft_start", "unchanged"}
            ):
                groups[
                    r["delay"],
                    r["relative"],
                    r["walk_delay_ms"],
                    r["shift"] if include_shift else "all",
                ].append(r)
        for (delay, phase, infer, shift), g in sorted(groups.items()):
            on = [r for r in g if r["s1"] == "soft_start"]
            off = [r for r in g if r["s1"] == "unchanged"]

            def outcomes(group):
                return dict(
                    n=len(group),
                    midgap=sum(a["outcome"] == "midgap" for a in group),
                    at42=sum(int(a["at42"]) for a in group),
                    J=sum(int(a["J"]) for a in group),
                )

            yield dict(
                delay=delay,
                relative=phase,
                infer_ms=infer,
                shift=shift,
                both=int(bool(on and off)),
                **{"on_" + k: v for k, v in outcomes(on).items()},
                **{"off_" + k: v for k, v in outcomes(off).items()},
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    rows = joined(a.input)
    for function in (strata, timing, paired, overlap):
        save(a.output / (function.__name__ + ".csv"), list(function(rows)))
