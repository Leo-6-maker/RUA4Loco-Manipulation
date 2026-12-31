"""Contact-aligned F3 load paths. No active close counts as a passive return."""

import math
import sys
from pathlib import Path

import numpy as np

from reports.r37.supplement import audit_contact, contact, overlap
from research.r36_j1_results import measure
from research.r37.pickup import SCENE, SCENE_DIGEST, Geometry
from research.r37.records import check, csvfile, data, rows, sha

from .cohort import population
from .design import REPORT
from .evidence import G


def study(tag, p, c, rec, geom):
    raw = measure.states(p)
    o = c["origin_step"]
    z = raw[o:]
    out = dict(**tag, name=c["run_id"])
    case, _, load = contact.census(out, p, c, raw, o)
    if load is None:
        return dict(tag, status=case["status"]), []
    op, on, end, fy, until = load
    check(
        (end - on, on - op) == (60, 460) and fy == 1.24 and end + 250 < until, "force not matched"
    )
    sample = contact.samples(out, z, load)
    seq = audit_contact.parse(sample, case)
    acct, _, _ = audit_contact.account(case, seq)
    sep = overlap.geometry(geom, z, load)
    for k, field, m in (
        ("left", "pad1", 1),
        ("right", "pad1", 2),
        ("b", "surface1", 4),
        ("a", "surface1", 1),
        ("floor", "surface1", 2),
    ):
        check(
            np.array_equal(sep[k + "_sep_mm"] <= 0, [bool(int(q[field]) & m) for q in seq]),
            "time alignment " + k,
        )
    active = next(
        x
        for x in rows(p / "events.csv")
        if int(x["step"]) > op + o and x["event"] == "submit" and float(x["dz"]) > 0
    )
    stop = next(
        (
            x
            for x in rec["policy"]["decisions"]
            if x["tick"] * 5 > end and x["point"] in ("D3_recover_b", "refusal", "verify")
        ),
        None,
    )
    i = int(active["step"]) - o
    first = next((j for j, q in enumerate(seq) if q["pad1"]), None)
    b_loss = next((j for j, q in enumerate(seq) if not (int(q["surface1"]) & 4)), None)
    xy = np.linalg.norm(z[:until, 49:51] - np.array([0.425, 0.9]), axis=1) * 1000
    slow = np.linalg.norm(z[:until, 56:59], axis=1) < 0.015
    landed = (z[:until, 61].astype(int) & 4 != 0) & (z[:until, 59] == 0) & slow
    last = bool((landed[on - 100 : on] & (xy[on - 100 : on] <= 15)).all())
    outside = measure.pass_windows(
        (xy > 15) & landed & (np.arange(until) >= end), measure.goals("F3")
    )
    pad = int(seq[first]["pad1"]) if first is not None else None
    ptime = measure.ms(first)
    a = next((q["rel_ms"] for q in seq if q["pad0"]), None)
    check(ptime is None or a == ptime + 2, "pad clock")
    summary = dict(
        tag,
        status=case["status"],
        at42=data(p / "physical.json")["at42"],
        first_open_ms=op * 2,
        first_up_ms=i * 2,
        first_move_dz_mm=1000 * float(active["dz"]),
        rise_before_force_mm=1000 * (z[on, 17] - z[i, 17]),
        since_up_ms=2 * (on - i),
        applied_ms=on * 2,
        off_ms=2 * end,
        passive_end_ms=until * 2,
        stable_200_before=last,
        error_before_mm=float(xy[on]),
        error_200_after_onset_mm=float(xy[on + 100]),
        tcp_above_cube_mm=sep["site_z_minus_cube_mm"][0],
        tcp_y_offset_mm=sep["site_y_minus_cube_mm"][0],
        min_vertical_gap_on_mm=min(sep["left_vertical_gap_mm"][0], sep["right_vertical_gap_mm"][0]),
        initial_contact=int(z[on, 59]),
        support_loss_lag_ms=measure.ms(b_loss),
        touch_lag_ms=ptime,
        pad=pad,
        passive_touch_ms=acct["aligned_pad_ms"],
        normal_Ns=acct["pad_normal_Ns"],
        external_y_Ns=acct["external_y_Ns"],
        vy_end_mm_s=z[end, 57] * 1000,
        unassigned_y_Ns=acct["unassigned_y_Ns"],
        dy500_mm=1000 * (z[end + 250, 50] - z[on, 50]),
        error500_mm=float(xy[end + 250]),
        witnessed_outside_ms=measure.ms(measure.first(outside)),
        serial_tick=stop["tick"] if stop else None,
        serial_kind=stop["choice"] if stop else None,
        verify_xy_mm=xy[stop["tick"] * 5] if stop and stop["tick"] * 5 < until else None,
    )
    check(math.isclose(summary["external_y_Ns"], 0.1488), "pulse")
    series = []
    if tag["group"] == G:
        wave = next(
            x
            for x in rows(REPORT / "physical/disturbances.csv")
            if x["run_id"] == p.name and x["trigger"] == "release_b"
        )
        check(
            int(wave["on_ms"]) == 2 * on
            and int(wave["pad_during_ms"]) == acct["g4_pad_ms"]
            and int(wave["repad_during_ms"]) == 2 * on + a,
            "registration",
        )
        for j, q in enumerate(seq):
            series.append(
                dict(
                    order=tag["order"],
                    ms=j * 2,
                    task_ms=2 * (j + on),
                    pos_y_mm=q["y_mm"],
                    z_mm=q["z_mm"],
                    speed_y_mm_s=q["vy_m_s"] * 1000,
                    aligned_pad=int(q["pad1"]),
                    original_pad=int(q["pad0"]),
                    normal_N=q["normal1_N"],
                    table_b=bool(int(q["surface1"]) & 4),
                    tcp_above=sep["site_z_minus_cube_mm"][j],
                    left_gap=sep["left_sep_mm"][j],
                    right_gap=sep["right_sep_mm"][j],
                )
            )
    return summary, series


def main(dest):
    check(sha(SCENE) == SCENE_DIGEST, "changed scene")
    geom = Geometry(SCENE)
    tab, h = [], []
    for tag, f, c, r, _ in population():
        if c["template"] != "F3":
            continue
        if tag["group"] == "38R1" and tag["order"] == 6:
            tab.append(dict(tag, status="pre_grasp_interruption"))
            continue
        row, series = study(tag, f, c, r, geom)
        tab.append(row)
        h.extend(series)
        print(
            tag["group"],
            tag["order"],
            row["status"],
            row.get("passive_touch_ms"),
            row.get("verify_xy_mm"),
            flush=True,
        )
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=False)
    check(len(tab) == 21 and len(h) == 240, "study coverage")
    csvfile(dest / "F3.csv", tab)
    csvfile(dest / "F3_load.csv", h)


if __name__ == "__main__":
    main(sys.argv[1])
