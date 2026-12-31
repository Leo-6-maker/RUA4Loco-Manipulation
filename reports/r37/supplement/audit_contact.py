"""Portable S3 recomputation. Only reads the published CSV inputs."""

import argparse
import collections
import csv
import io
import itertools
import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DT = 0.002
MASS = 0.060


def require(value, context):
    if not value:
        raise ValueError(context)


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def csvbytes(seq):
    out = io.StringIO()
    cols = list(dict.fromkeys(k for z in seq for k in z))
    writer = csv.DictWriter(out, fieldnames=cols, lineterminator="\n")
    writer.writeheader()
    for row in seq:
        writer.writerow({k: ("NA" if row.get(k) is None else row[k]) for k in cols})
    return out.getvalue().encode()


def near(a, b, eps=1e-8):
    return abs(a - b) <= eps


def parse(frames, case):
    n = len(frames)
    a, b = int(case["on_ms"]) // 2, int(case["off_ms"]) // 2
    fy = float(case["fy_N"])
    require(
        n == b - a == int(case["force_rows"]) == int(case["in_budget_rows"])
        and b * 2 <= int(case["passive_end_ms"]),
        "cutoff",
    )
    out = []
    for j, q in enumerate(frames):
        x = {k: float(v) for k, v in q.items() if k != "name"}
        require(
            all(map(math.isfinite, x.values()))
            and x["k"] == j + a
            and x["rel_ms"] == j * 2
            and x["fy_N"] == fy,
            "clock or force",
        )
        if j:
            for key, new in (
                ("pad0", "pad1"),
                ("surface0", "surface1"),
                ("normal0_N", "normal1_N"),
                ("vy_m_s", "vy_next_m_s"),
                ("vz_m_s", "vz_next_m_s"),
                ("y_mm", "y_next_mm"),
            ):
                require(out[-1][new] == x[key], "cross-step evidence")
        for p in (0, 1):
            require(
                x[f"pad{p}"] in range(4)
                and x[f"surface{p}"] in range(8)
                and x[f"normal{p}_N"] >= 0
                and (x[f"pad{p}"] or x[f"normal{p}_N"] == 0),
                "contact coding",
            )
        x["dy"] = x["y_next_mm"] - x["y_mm"]
        x["kin_error"] = abs(x["dy"] - DT * 1000 * x["vy_next_m_s"])
        require(x["kin_error"] < 1e-8, "translation timebase")
        x["rest"] = MASS * (x["vy_next_m_s"] - x["vy_m_s"]) - DT * fy
        x["gravity_err"] = abs(x["vz_next_m_s"] - x["vz_m_s"] + DT * 9.81)
        out.append(x)
    return out


def sum_window(seq):
    a, b = seq[0], seq[-1]
    applied = math.fsum(t["fy_N"] * DT for t in seq)
    dp = MASS * (b["vy_next_m_s"] - a["vy_m_s"])
    rest = math.fsum(t["rest"] for t in seq)
    require(near(rest, dp - applied, 1e-12), "sum of inferred remainders")
    return dict(
        rows=len(seq),
        on=int(a["rel_ms"]),
        off=int(b["rel_ms"]) + 2,
        vy_first=a["vy_m_s"],
        vy_after=b["vy_next_m_s"],
        delta_p_Ns=dp,
        external_y_Ns=applied,
        unassigned_y_Ns=rest,
        dy_mm=b["y_next_mm"] - a["y_mm"],
        pad_normal_Ns=DT * math.fsum(t["normal1_N"] for t in seq),
    )


def account(case, x):
    name = case["name"]
    origin = x[0]["y_mm"]
    y_last = x[-1]["y_mm"]

    def attr(key):
        return [int(i["rel_ms"]) for i in x if i[key]]

    pad0 = attr("pad0")
    pad = attr("pad1")

    def first0(seq):
        return min(seq, default=None)

    def rest(test):
        return math.fsum(i["rest"] for i in x if test(bool(i["pad1"]), bool(i["surface1"])))

    t = dict(
        name=name,
        group=case["group"],
        block=case["block"],
        template=case["template"],
        arm=case["arm"],
        fy_N=case["fy_N"],
        **sum_window(x),
        g4_dy_mm=y_last - origin,
        g4_pad_ms=len(pad0) * 2,
        g4_pad_on_ms=first0(pad0),
        aligned_pad_ms=len(pad) * 2,
        aligned_pad_on_ms=first0(pad),
        g4_normal_Ns=DT * math.fsum(i["normal0_N"] for i in x),
        ending_contact=int(x[-1]["pad1"]),
        tcp_above_cube_on_mm=x[0]["tcp_z_mm"] - x[0]["z_mm"],
        y_82_mm=x[41]["y_mm"] - origin,
        vy_82_m_s=x[41]["vy_m_s"],
        pad_and_surface_y_Ns=rest(lambda p, s: p and s),
        pad_only_flag_y_Ns=rest(lambda p, s: p and not s),
        surface_only_flag_y_Ns=rest(lambda p, s: s and not p),
        no_flag_y_Ns=rest(lambda p, s: not p and not s),
        signed_contact_closure="UNOBSERVED",
    )
    require(
        near(
            sum(
                t[f + "_y_Ns"]
                for f in ["pad_and_surface", "pad_only_flag", "surface_only_flag", "no_flag"]
            ),
            t["unassigned_y_Ns"],
            1e-11,
        ),
        "mask decomposition",
    )
    spans = []
    for (pad_mask, surf_mask), run in itertools.groupby(
        x, lambda i: (int(i["pad1"]), int(i["surface1"]))
    ):
        seq = list(run)
        spans.append(dict(name=name, pad=pad_mask, support=surf_mask, **sum_window(seq)))
    pairs = []
    for key, bit, surface in (
        ("left_pad", 1, False),
        ("right_pad", 2, False),
        ("table_A", 1, True),
        ("floor", 2, True),
        ("table_B", 4, True),
        ("other_robot", None, None),
    ):
        field = "surface1" if surface else "pad1"
        sel = [q for q in x if bit is not None and int(q[field]) & bit]
        solo = [q for q in sel if q[field] == bit and not q["pad1" if surface else "surface1"]]
        pairs.append(
            dict(
                name=name,
                pair="cube_" + key,
                flag_steps=len(sel) if bit else None,
                only_encoded_flag_steps=len(solo) if bit else None,
                aligned_first_ms=int(sel[0]["rel_ms"]) if sel else None,
                pad_normal_record="pooled_positive_scalar" if surface is False else "unobserved",
                normal_world_y_Ns=None,
                friction_world_y_Ns=None,
                total_world_y_Ns=None,
                frame_and_tangents="unobserved",
            )
        )
    return t, spans, pairs


def compare_groups(stats):
    by = collections.defaultdict(list)
    comparisons = []
    for q in stats:
        by[(q["group"], q["block"])].append(q)
    for (source, block), sub in by.items():
        for a, b in itertools.combinations(sub, 2):
            require(a["fy_N"] == b["fy_N"] and a["rows"] == b["rows"], "dose mismatch")
            pad = a["aligned_pad_ms"] - b["aligned_pad_ms"]
            drift = abs(a["dy_mm"]) - abs(b["dy_mm"])
            h = a["tcp_above_cube_on_mm"] - b["tcp_above_cube_on_mm"]
            comparisons.append(
                dict(
                    group=source,
                    block=block,
                    first=a["name"],
                    second=b["name"],
                    fy_N=a["fy_N"],
                    pad_ms_diff=pad,
                    abs_drift_mm_diff=drift,
                    tcp_above_mm_diff=h,
                    relation="pad_tie"
                    if pad == 0
                    else "drift_tie"
                    if drift == 0
                    else "longer_less_drift"
                    if pad * drift < 0
                    else "longer_more_drift",
                )
            )
    return comparisons


def group_stats(stats):
    groups = collections.defaultdict(list)
    for x in stats:
        groups[(x["group"], x["template"], x["fy_N"])].append(x)
    tr = []
    for (source, template, fy), g in groups.items():
        seq = [abs(r["dy_mm"]) for r in g]
        dur = [r["aligned_pad_ms"] for r in g]
        tr.append(
            dict(
                group=source,
                template=template,
                fy_N=fy,
                n=len(g),
                blocks=len({r["block"] for r in g}),
                pad_cases=sum(v > 0 for v in dur),
                ongoing_at_end=sum(bool(r["ending_contact"]) for r in g),
                pad_ms_min=min(dur),
                pad_ms_median=statistics.median(dur),
                pad_ms_max=max(dur),
                abs_drift_min=min(seq),
                abs_drift_median=statistics.median(seq),
                abs_drift_max=max(seq),
                opposite_residual=sum(float(fy) * r["unassigned_y_Ns"] < 0 for r in g),
            )
        )
    return tr


def verify_reports(stats, root):
    cases = {z["name"]: z for z in stats}
    for stage in ("D", "V", "J1"):
        p = (
            root.parent / "r36_joint" / "results" / "evidence" / "disturbances.csv"
            if stage == "J1"
            else root / stage / "waves.csv"
        )
        for row in read(p):
            if row["trigger"] != "release_b" or row["on_ms"] == "NA":
                continue
            z = cases[f"{stage}-{int(row['order']):02d}"]
            for k, m in (
                ("pad_during_ms", "g4_pad_ms"),
                ("normal_during_Ns", "g4_normal_Ns"),
                ("y_drift_during_mm", "g4_dy_mm"),
                ("nominal_y_Ns", "external_y_Ns"),
            ):
                require(near(z[m], float(row[k])), "G4 check " + k)
    return True


def geometry_checks(p, steps):
    tests = [
        ("left", "pad", 1),
        ("right", "pad", 2),
        ("a", "surface", 1),
        ("b", "surface", 4),
        ("floor", "surface", 2),
    ]
    geom = read(p / "separation.csv")
    all_checks = []
    for label, target, bit in tests:
        for timing in ["0", "1"]:
            misses = fp = hit = tn = 0
            for g, r in zip(geom, steps, strict=True):
                require(
                    (g["name"], g["k"], g["rel_ms"]) == (r["name"], r["k"], r["rel_ms"]),
                    "geometry alignment",
                )
                separation = float(g[label + "_sep_mm"])
                require(math.isfinite(separation), "no geometry")
                flag = bool(int(r[target + timing]) & bit)
                if separation <= 0:
                    hit += int(flag)
                    misses += int(not flag)
                else:
                    tn += int(not flag)
                    fp += int(flag)
            all_checks.append(
                dict(
                    pair=label,
                    row_offset=timing,
                    n=len(steps),
                    both=hit,
                    both_absent=tn,
                    geom_only=misses,
                    flag_only=fp,
                )
            )
            if timing == "1":
                require(misses == fp == 0, "geometry vs contact")
    return all_checks


def threshold(root):
    active = read(root / "contact/v02_tx.csv")
    checks = []
    for q in read(root.parent / "V/choices.csv"):
        if q["block_id"] != "V02" or q["placement"] != "1" or int(q["iters"]) < 2:
            continue
        xy, z = float(q["xy"]), abs(float(q["z"]))
        release = xy <= 9 and z <= 6.5
        require(
            q["ready"] == "1"
            and q["action"] == "KEEP"
            and int(q["iters"]) < 8
            and (q["native"] == "RELEASE") == release,
            "H1 D2",
        )
        tx = [r for r in active if r["arm"] == q["arm"] and int(r["propose_ms"]) >= int(q["ms"])]
        r = tx[0]
        require(r["phase"] == q["native"] and r["accepted"] == "1", "native operation")
        checks.append(
            dict(
                arm=q["arm"],
                tick=q["tick"],
                confirmed=q["confirmed"],
                xy=xy,
                abs_z=z,
                z_margin_mm=6.5 - z,
                xy_margin_mm=9 - xy,
                action=q["action"],
                native=q["native"],
                cid=r["cid"],
                write_ms=r["write_ms"],
                rx_ms=r["rx_ms"],
                drive_ms=r["drive_ms"],
                dz_mm=q["dz_mm"],
                source_tick=q["source"],
                proxy_ms=r["proxy_ms"],
            )
        )
    require(len(checks) == 5, "V02 control coverage")
    return checks


def audit(root=ROOT, dest=None):
    p = root / "contact"
    pop = {d["name"]: d for d in read(p / "population.csv")}
    scene = json.loads((p / "scene.json").read_bytes())
    require(
        scene["mass_kg"] == MASS
        and scene["dt_s"] == DT
        and not scene["signed_pair_wrench_recorded"],
        "model constants",
    )
    waves = read(p / "waves.csv")
    require(
        len(pop) == 167
        and len(waves)
        == sum(int(x["n_scripts"]) for x in pop.values() if x["status"] != "no_origin"),
        "missing roster",
    )
    all_frames = read(p / "force_steps.csv")
    by = collections.defaultdict(list)
    for q in all_frames:
        by[q["name"]].append(q)
    require(
        set(by)
        == {k for k, z in pop.items() if z["status"] == "complete"}
        == {r["name"] for r in read(p / "passive.csv")},
        "selection",
    )
    stats, spans, pairs, segments, steps = [], [], [], [], []
    for key, seq in by.items():
        x = parse(seq, pop[key])
        t, u, v = account(pop[key], x)
        stats.append(t)
        spans.extend(u)
        pairs.extend(v)
        steps.extend(x)
        if pop[key]["block"] == "V02":
            for a, b in [(0, 41), (41, 43), (43, len(x))]:
                segments.append(dict(name=key, **sum_window(x[a:b])))
    verify_reports(stats, root.parent)
    alignment = []
    for index in (0, 1):
        sel = [e for e in steps if not e[f"pad{index}"] and not e[f"surface{index}"]]
        alignment.append(
            dict(
                contact_row_offset=index,
                steps=len(steps),
                free_flags=len(sel),
                abs_y_residual_over_1e_10=sum(abs(e["rest"]) > 1e-10 for e in sel),
                abs_z_error_over_1e_10=sum(e["gravity_err"] > 1e-10 for e in sel),
                max_abs_y_rest_Ns=max(abs(e["rest"]) for e in sel),
                max_abs_z_error_m_s=max(e["gravity_err"] for e in sel),
                max_abs_y_translation_error_mm=max(e["kin_error"] for e in steps),
            )
        )
    require(
        alignment[1]["abs_y_residual_over_1e_10"] == alignment[1]["abs_z_error_over_1e_10"] == 0,
        "unexplained acceleration",
    )
    ctr = compare_groups(stats)
    tab = dict(
        geometry_checks=geometry_checks(p, all_frames),
        v02_threshold=threshold(root),
        momentum=stats,
        mask_spans=spans,
        pair_evidence=pairs,
        timing=alignment,
        v02_periods=segments,
        paired=ctr,
        groups=group_stats(stats),
    )
    if dest:
        dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, records in tab.items():
        data = csvbytes(records)
        if dest:
            (dest / (name + ".csv")).write_bytes(data)
        else:
            require(
                (root / "impulse" / (name + ".csv")).read_bytes() == data, "table drift " + name
            )
    print(
        "S3",
        len(stats),
        "full windows,",
        len(all_frames),
        "steps,",
        len(pairs),
        "pair checks. Signed contact closure unobserved.",
    )
    print(collections.Counter(t["relation"] for t in ctr))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path)
    audit(dest=parser.parse_args().write)
