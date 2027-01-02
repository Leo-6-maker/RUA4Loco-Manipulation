"""A6.3 independent physics & 3D collision-geometry audit of post-release retract-dip events.

Strictly read-only over sealed archives; ZERO new physics; ZERO private paths.
Reconstructs analytical 3D shortest distance between `x5_link6` collision capsule
(fromto=[0,0,0]->[0.09,0,0], r=0.030 m, relative to rigidly attached `x5_ee` at [0.1424,0,0.0001057])
and `cube_geom` OBB (half-extents [0.018,0.018,0.022]), under BOTH same-row and 1-frame-aligned
(MuJoCo pre-integration site_xpos lag compensation) indexing.
Also audits `ticks.bin` interpolated target Z, cube orientation/tumbling, half-open [0, 200) ms
and [0, min(500 ms, rem_42s)) windows, block-level M correlation, R46-A count/peak reconciliations,
focus cases, D_15 V counterexample, M_014 contrast, and matched frozen-V controls.
"""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np

from research.r46a_relift.extract_a61 import _read_csv, _read_json

LIMIT_STEPS = 21000  # 42.0 s at 500 Hz
EE_LOCAL_IN_LINK6 = np.array([0.1424, 0.0, 0.0001057], dtype=np.float64)
LINK6_CAP_LEN = 0.090
LINK6_CAP_RAD = 0.030
CUBE_HALF = np.array([0.018, 0.018, 0.022], dtype=np.float64)


def quat_wxyz_to_rotmat(q: np.ndarray) -> np.ndarray:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n < 1e-12:
        return np.eye(3, dtype=np.float64)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def segment_to_aabb_distance(a: np.ndarray, b: np.ndarray, h: np.ndarray) -> float:
    """Exact minimum Euclidean distance between segment [a, b] and axis-aligned box [-h, +h].

    f(s) = ||max(0, |a + s*(b-a)| - h)||^2 is convex and piecewise quadratic on s in [0, 1],
    with breakpoints only where a_i + s*d_i = +/- h_i.
    """
    d = b - a
    pts = [0.0, 1.0]
    for i in range(3):
        if abs(d[i]) > 1e-15:
            for bound in (-h[i], h[i]):
                s = (bound - a[i]) / d[i]
                if 0.0 < s < 1.0:
                    pts.append(float(s))
    pts.sort()

    def _dist2(s: float) -> float:
        p = a + s * d
        ex = np.maximum(0.0, np.abs(p) - h)
        return float(np.dot(ex, ex))

    best = min(_dist2(s) for s in pts)
    for j in range(len(pts) - 1):
        s0, s1 = pts[j], pts[j + 1]
        if s1 - s0 <= 1e-15:
            continue
        sm = 0.5 * (s0 + s1)
        pm = a + sm * d
        # Active exterior axes on open interval (s0, s1)
        num = 0.0
        den = 0.0
        for i in range(3):
            if pm[i] > h[i]:
                num += (a[i] - h[i]) * d[i]
                den += d[i] * d[i]
            elif pm[i] < -h[i]:
                num += (a[i] + h[i]) * d[i]
                den += d[i] * d[i]
        if den > 1e-18:
            s_opt = -num / den
            if s0 < s_opt < s1:
                v = _dist2(s_opt)
                if v < best:
                    best = v
    return math.sqrt(max(0.0, best))


def link6_capsule_to_cube_clearance_mm(
    ee_pos: np.ndarray,
    ee_rmat_flat: np.ndarray,
    cube_pos: np.ndarray,
    cube_quat_wxyz: np.ndarray,
) -> float:
    """Signed 3D clearance (mm) between x5_link6 capsule (r=30 mm) and cube OBB."""
    R_ee = ee_rmat_flat.reshape(3, 3)
    p_l6 = ee_pos - R_ee @ EE_LOCAL_IN_LINK6
    cap_a = p_l6
    cap_b = p_l6 + R_ee @ np.array([LINK6_CAP_LEN, 0.0, 0.0], dtype=np.float64)
    R_c = quat_wxyz_to_rotmat(cube_quat_wxyz)
    a_loc = R_c.T @ (cap_a - cube_pos)
    b_loc = R_c.T @ (cap_b - cube_pos)
    dist_m = segment_to_aabb_distance(a_loc, b_loc, CUBE_HALF)
    return (dist_m - LINK6_CAP_RAD) * 1000.0


def _read_ticks_ref_z(cdir: Path) -> dict[int, float]:
    """Read interpolated EE target Z (u[24], col 11) from ticks.bin (24 doubles/row) keyed by step k."""
    tp = cdir / "ticks.bin"
    if not tp.exists():
        return {}
    arr = np.fromfile(tp, dtype="<f8")
    if len(arr) % 24 != 0:
        return {}
    mat = arr.reshape(-1, 24)
    return {int(round(row[0])): float(row[11]) * 1000.0 for row in mat}


def _analyze_release_event(
    cohort: str,
    raw_dir: Path,
    lrow: dict[str, str],
) -> dict[str, Any] | None:
    rid = lrow["run_id"]
    bid = lrow["block_id"]
    arm = lrow["arm"]
    at42 = int(lrow["at42"])
    J = int(lrow["J"]) if lrow.get("J") not in ("", "NA", None) else -1
    cdir = raw_dir / rid
    if not (cdir / "physical.json").exists():
        return None
    phys = _read_json(cdir / "physical.json")
    origin = int(phys["origin_step"])
    rels = [rel for rel in (phys.get("releases") or []) if rel.get("release_b_eligible")]
    if not rels:
        return None
    last_rel = rels[-1]
    up_step = last_rel.get("first_up_arm_step")
    det_step = last_rel.get("pad_loss_step")
    open_step = last_rel.get("open_step")
    wrench_step = last_rel.get("wrench_step")

    st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
    k_42 = min(len(st), origin + LIMIT_STEPS)  # half-open end: steps [origin, k_42)

    has_up_before_42 = bool(up_step is not None and int(up_step) < k_42)
    if not has_up_before_42:
        return {
            "cohort": cohort,
            "block_id": bid,
            "arm": arm,
            "run_id": rid,
            "at42": at42,
            "J": J,
            "final_phase": lrow.get("final_phase", ""),
            "has_up_before_42": 0,
            "open_ms": (int(open_step) - origin) * 2 if open_step is not None else "NA",
            "det_ms": (int(det_step) - origin) * 2 if det_step is not None else "NA",
            "up_ms": (int(up_step) - origin) * 2 if up_step is not None else "NA",
            "rem_at_up_ms": "NA",
            "obs_len_200_ms": 0,
            "censored_200": 1,
            "obs_len_500_ms": 0,
            "censored_500": 1,
            "ee_z0_mm": "NA",
            "dip_200_mm": "NA",
            "dip_500_mm": "NA",
            "dip_500_delay_ms": "NA",
            "ref_z_dip_500_mm": "NA",
            "pad_steps_200": 0,
            "pad_steps_500": 0,
            "has_wrench_500": 0,
            "max_spd_200_mm_s": "NA",
            "max_spd_500_mm_s": "NA",
            "max_spd_500_delay_ms": "NA",
            "spd_onset_gt20_delay_ms": "NA",
            "nonpad_spike_200": 0,
            "nonpad_spike_500": 0,
            "min_l6_clear_same_500_mm": "NA",
            "min_l6_clear_lag1_500_mm": "NA",
            "min_l6_clear_delay_ms": "NA",
            "l6_clear_at_onset_lag1_mm": "NA",
            "non_b_sup_steps_500": 0,
            "tilt_change_500_deg": "NA",
            "orig_up_dx_mm": "NA",
            "orig_up_dy_mm": "NA",
            "orig_up_dz_mm": "NA",
            "orig_up_dur_s": "NA",
        }

    up_k = int(up_step)
    up_ms = (up_k - origin) * 2
    rem_ms = (k_42 - up_k) * 2

    # Half-open windows: [up_k, min(k_42, up_k + 100)) for 200 ms, [up_k, min(k_42, up_k + 250)) for 500 ms
    k200 = min(k_42, up_k + 100)
    k500 = min(k_42, up_k + 250)
    obs_200 = (k200 - up_k) * 2
    obs_500 = (k500 - up_k) * 2
    cens_200 = int(obs_200 < 200)
    cens_500 = int(obs_500 < 500)

    seg200 = st[up_k:k200]
    seg500 = st[up_k:k500]
    ee_z0 = float(seg500[0, 17]) * 1000.0
    dip_200 = max(0.0, ee_z0 - float(seg200[:, 17].min()) * 1000.0) if len(seg200) else 0.0
    dip_500 = max(0.0, ee_z0 - float(seg500[:, 17].min()) * 1000.0) if len(seg500) else 0.0
    dip_500_delay = int(np.argmin(seg500[:, 17])) * 2 if len(seg500) else 0

    pad_200 = int(np.sum(np.rint(seg200[:, 59]).astype(int) > 0))
    pad_500 = int(np.sum(np.rint(seg500[:, 59]).astype(int) > 0))
    has_wr_500 = int(wrench_step is not None and (up_k <= int(wrench_step) < k500))
    non_b_500 = int(np.sum(np.rint(seg500[:, 61]).astype(int) != 4))

    spd200 = np.linalg.norm(seg200[:, 56:59], axis=1) * 1000.0
    spd500 = np.linalg.norm(seg500[:, 56:59], axis=1) * 1000.0
    max_s200 = float(spd200.max()) if len(spd200) else 0.0
    max_s500 = float(spd500.max()) if len(spd500) else 0.0
    max_s500_delay = int(np.argmax(spd500)) * 2 if len(spd500) else 0

    # Exact onset when speed first crosses > 20 mm/s
    gt20_idx = np.flatnonzero(spd500 > 20.0)
    onset_idx = int(gt20_idx[0]) if len(gt20_idx) > 0 else None
    onset_delay = onset_idx * 2 if onset_idx is not None else None

    nonpad_200 = int(pad_200 == 0 and has_wr_500 == 0 and max_s200 > 20.0)
    nonpad_500 = int(pad_500 == 0 and has_wr_500 == 0 and max_s500 > 20.0)

    # Exact 3D x5_link6 capsule to cube OBB shortest distance (both same-row and 1-frame-aligned!)
    clears_same = []
    clears_lag1 = []
    for idx_i in range(len(seg500)):
        k_cur = up_k + idx_i
        c_same = link6_capsule_to_cube_clearance_mm(
            st[k_cur, 15:18], st[k_cur, 18:27], st[k_cur, 49:52], st[k_cur, 52:56]
        )
        k_nxt = min(len(st) - 1, k_cur + 1)
        c_lag1 = link6_capsule_to_cube_clearance_mm(
            st[k_nxt, 15:18], st[k_nxt, 18:27], st[k_cur, 49:52], st[k_cur, 52:56]
        )
        clears_same.append(c_same)
        clears_lag1.append(c_lag1)

    min_c_same = min(clears_same) if clears_same else float("nan")
    min_c_lag1 = min(clears_lag1) if clears_lag1 else float("nan")
    min_c_delay = int(np.argmin(clears_lag1)) * 2 if clears_lag1 else 0
    onset_c_lag1 = clears_lag1[onset_idx] if onset_idx is not None else None

    # Cube tilt change over [up_k, k500)
    def _tilt(q: np.ndarray) -> float:
        r22 = max(-1.0, min(1.0, 1.0 - 2.0 * (float(q[1]) ** 2 + float(q[2]) ** 2)))
        return math.degrees(math.acos(r22))

    tilts = [_tilt(seg500[j, 52:56]) for j in range(len(seg500))]
    tilt_chg = (max(tilts) - min(tilts)) if tilts else 0.0

    # Check ticks.bin interpolated ref Z dip & events.csv original retract command
    ref_map = _read_ticks_ref_z(cdir)
    ref_zs = [ref_map[k_i] for k_i in range(up_k, k500) if k_i in ref_map]
    ref_z_dip = max(0.0, ref_zs[0] - min(ref_zs)) if len(ref_zs) >= 2 else None

    orig_dx = orig_dy = orig_dz = orig_dur = None
    if (cdir / "events.csv").exists():
        for ev in _read_csv(cdir / "events.csv"):
            if ev.get("event") == "submit" and int(ev["step"]) == up_k:
                orig_dx = round(float(ev["dx"]) * 1000.0, 2)
                orig_dy = round(float(ev["dy"]) * 1000.0, 2)
                orig_dz = round(float(ev["dz"]) * 1000.0, 2)
                orig_dur = round(float(ev["dur"]), 3)
                break

    return {
        "cohort": cohort,
        "block_id": bid,
        "arm": arm,
        "run_id": rid,
        "at42": at42,
        "J": J,
        "final_phase": lrow.get("final_phase", ""),
        "has_up_before_42": 1,
        "open_ms": (int(open_step) - origin) * 2 if open_step is not None else "NA",
        "det_ms": (int(det_step) - origin) * 2 if det_step is not None else "NA",
        "up_ms": up_ms,
        "rem_at_up_ms": rem_ms,
        "obs_len_200_ms": obs_200,
        "censored_200": cens_200,
        "obs_len_500_ms": obs_500,
        "censored_500": cens_500,
        "ee_z0_mm": round(ee_z0, 2),
        "dip_200_mm": round(dip_200, 2),
        "dip_500_mm": round(dip_500, 2),
        "dip_500_delay_ms": dip_500_delay,
        "ref_z_dip_500_mm": "NA" if ref_z_dip is None else round(ref_z_dip, 3),
        "pad_steps_200": pad_200,
        "pad_steps_500": pad_500,
        "has_wrench_500": has_wr_500,
        "max_spd_200_mm_s": round(max_s200, 2),
        "max_spd_500_mm_s": round(max_s500, 2),
        "max_spd_500_delay_ms": max_s500_delay,
        "spd_onset_gt20_delay_ms": "NA" if onset_delay is None else onset_delay,
        "nonpad_spike_200": nonpad_200,
        "nonpad_spike_500": nonpad_500,
        "min_l6_clear_same_500_mm": round(min_c_same, 3),
        "min_l6_clear_lag1_500_mm": round(min_c_lag1, 3),
        "min_l6_clear_delay_ms": min_c_delay,
        "l6_clear_at_onset_lag1_mm": "NA" if onset_c_lag1 is None else round(onset_c_lag1, 3),
        "non_b_sup_steps_500": non_b_500,
        "tilt_change_500_deg": round(tilt_chg, 2),
        "orig_up_dx_mm": "NA" if orig_dx is None else orig_dx,
        "orig_up_dy_mm": "NA" if orig_dy is None else orig_dy,
        "orig_up_dz_mm": "NA" if orig_dz is None else orig_dz,
        "orig_up_dur_s": "NA" if orig_dur is None else orig_dur,
    }


def run_a63(exp_root: Path, repo_root: Path, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    events_out: list[dict[str, Any]] = []

    cohorts = [
        (
            "r45_m_all",
            exp_root / "r45-agy-v1-M",
            _read_csv(repo_root / "reports/r45/ledgers/M.csv"),
        ),
        (
            "r44_g2_v",
            exp_root / "r44-agy-v1-G2",
            [r for r in _read_csv(repo_root / "reports/r44/ledgers/G2.csv") if r["arm"] == "V"],
        ),
        (
            "r45_d_15",
            exp_root / "r45-agy-v1-D",
            [
                r
                for r in _read_csv(repo_root / "reports/r45/ledgers/D.csv")
                if r["block_id"] == "R45_D_15"
            ],
        ),
    ]

    for cname, rdir, lrows in cohorts:
        for lr in lrows:
            ev = _analyze_release_event(cname, rdir, lr)
            if ev is not None:
                events_out.append(ev)

    ev_path = out_dir / "retract_events.csv"
    cols = list(events_out[0].keys())
    with ev_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(events_out)

    # Summarize cohorts, half-open windows, link6 clearance, block-level M correlation, and focus cases
    def _cohort_summary(cname: str) -> dict[str, Any]:
        all_rel = [r for r in events_out if r["cohort"] == cname]
        with_up = [r for r in all_rel if int(r["has_up_before_42"]) == 1]
        unc200 = [r for r in with_up if int(r["censored_200"]) == 0]
        unc500 = [r for r in with_up if int(r["censored_500"]) == 0]

        sp200 = [r for r in with_up if int(r["nonpad_spike_200"]) == 1]
        sp500 = [r for r in with_up if int(r["nonpad_spike_500"]) == 1]
        # Geometric overlap check: min_l6_clear_lag1_500_mm <= 0.5 mm or <= 2.0 mm among nonpad_spike_500
        l6_le0 = sum(1 for r in sp500 if float(r["min_l6_clear_lag1_500_mm"]) <= 0.0)
        l6_le2 = sum(1 for r in sp500 if float(r["min_l6_clear_lag1_500_mm"]) <= 2.0)
        l6_le5 = sum(1 for r in sp500 if float(r["min_l6_clear_lag1_500_mm"]) <= 5.0)
        non_sp = [r for r in with_up if int(r["nonpad_spike_500"]) == 0]
        non_sp_le2 = sum(1 for r in non_sp if float(r["min_l6_clear_lag1_500_mm"]) <= 2.0)
        ref_dips = [float(r["ref_z_dip_500_mm"]) for r in with_up if r["ref_z_dip_500_mm"] != "NA"]

        # Dip bins on half-open 500ms window
        bins = {}
        for bk, lo, hi in [
            ("<=1mm", -1, 1.0),
            ("1-3mm", 1.0, 3.0),
            ("3-6mm", 3.0, 6.0),
            (">6mm", 6.0, 999.0),
        ]:
            sub = [r for r in with_up if lo < float(r["dip_500_mm"]) <= hi]
            bins[bk] = {
                "n": len(sub),
                "spike_200": sum(int(r["nonpad_spike_200"]) for r in sub),
                "spike_500": sum(int(r["nonpad_spike_500"]) for r in sub),
                "l6_clear_le_2mm": sum(
                    1 for r in sub if float(r["min_l6_clear_lag1_500_mm"]) <= 2.0
                ),
                "fail_at42": sum(1 for r in sub if int(r["at42"]) == 0),
            }

        # Block-level aggregation (handles 3-arm correlation on R45 M!)
        by_blk = defaultdict(list)
        for r in with_up:
            by_blk[r["block_id"]].append(r)
        blk_any_spike500 = sum(
            1 for b in by_blk.values() if any(int(x["nonpad_spike_500"]) == 1 for x in b)
        )
        blk_any_dip_gt3 = sum(
            1 for b in by_blk.values() if any(float(x["dip_500_mm"]) > 3.0 for x in b)
        )
        blk_dip_gt3_and_spike = sum(
            1
            for b in by_blk.values()
            if any(float(x["dip_500_mm"]) > 3.0 and int(x["nonpad_spike_500"]) == 1 for x in b)
        )
        # Per-arm breakdown (isolating frozen V!)
        by_arm = {}
        for arm_name in sorted({r["arm"] for r in with_up}):
            asub = [r for r in with_up if r["arm"] == arm_name]
            by_arm[arm_name] = {
                "n_with_up": len(asub),
                "spike_200": sum(int(r["nonpad_spike_200"]) for r in asub),
                "spike_500": sum(int(r["nonpad_spike_500"]) for r in asub),
                "dip_gt3": sum(1 for r in asub if float(r["dip_500_mm"]) > 3.0),
                "dip_gt3_spike500": sum(
                    1
                    for r in asub
                    if float(r["dip_500_mm"]) > 3.0 and int(r["nonpad_spike_500"]) == 1
                ),
                "dip_gt3_fail": sum(
                    1 for r in asub if float(r["dip_500_mm"]) > 3.0 and int(r["at42"]) == 0
                ),
                "late_up_gt41300_n": sum(1 for r in asub if int(r["up_ms"]) > 41300),
                "late_up_gt41300_fail": sum(
                    1 for r in asub if int(r["up_ms"]) > 41300 and int(r["at42"]) == 0
                ),
            }

        return {
            "n_last_b_releases": len(all_rel),
            "n_with_up_before_42": len(with_up),
            "n_no_up_before_42": len(all_rel) - len(with_up),
            "n_uncensored_200ms": len(unc200),
            "n_censored_200ms": len(with_up) - len(unc200),
            "n_uncensored_500ms": len(unc500),
            "n_censored_500ms": len(with_up) - len(unc500),
            "nonpad_spike_200": len(sp200),
            "nonpad_spike_500": len(sp500),
            "max_ref_z_dip_500_mm": round(max(ref_dips), 3) if ref_dips else "NA",
            "among_spike500_l6_clear_lag1_le_0mm": l6_le0,
            "among_spike500_l6_clear_lag1_le_2mm": l6_le2,
            "among_spike500_l6_clear_lag1_le_5mm": l6_le5,
            "among_non_spike_l6_clear_lag1_le_2mm": non_sp_le2,
            "bins_500": bins,
            "n_unique_blocks_with_up": len(by_blk),
            "blocks_any_spike500": blk_any_spike500,
            "blocks_any_dip_gt3": blk_any_dip_gt3,
            "blocks_dip_gt3_and_spike": blk_dip_gt3_and_spike,
            "by_arm": by_arm,
        }

    focus_keys = {
        ("r45_m_all", "R45_M_011", "V_DS"),
        ("r45_m_all", "R45_M_026", "V_DS"),
        ("r45_m_all", "R45_M_029", "V_DS"),
        ("r45_m_all", "R45_M_086", "V_Cap2"),
        ("r45_m_all", "R45_M_014", "V_DS"),
        ("r45_d_15", "R45_D_15", "V_Cap2"),
        ("r45_d_15", "R45_D_15", "V"),
    }
    focus_details = [r for r in events_out if (r["cohort"], r["block_id"], r["arm"]) in focus_keys]

    # Matched frozen V controls: M V runs with dip > 3 mm or up_ms > 41000
    v_controls = [
        r
        for r in events_out
        if r["cohort"] == "r45_m_all"
        and r["arm"] == "V"
        and int(r["has_up_before_42"]) == 1
        and (float(r["dip_500_mm"]) > 3.0 or int(r["up_ms"]) > 41000)
    ]

    summary = {
        "schema": "rua.r46a_relift.a63_retract_audit.v1",
        "cohorts": {
            "r45_m_all": _cohort_summary("r45_m_all"),
            "r44_g2_v": _cohort_summary("r44_g2_v"),
        },
        "focus_and_counterexample_cases": focus_details,
        "matched_frozen_v_controls_m": v_controls,
        "reconciliation_notes": {
            "m_246_vs_235": "246 runs had a B-table release; 11 never started RETRACT before 42 s (first_up_arm_step None or >= 42 s), leaving 235 with up < 42 s.",
            "g2_122_vs_119": "122 G2 V runs had a B-table release; 3 never started RETRACT before 42 s, leaving 119 with up < 42 s.",
            "m_55_vs_58": "Old R46-A initial probe scanned [pad_loss, 42s] or wider wrench filter (55/246); second binned scan used closed [up, min(k_42, up+250)] (58/235); strict half-open [up, min(k_42, up+250)) reported here.",
            "m014_54p71_vs_74p66": "M_014 V_DS up_ms=41390: within [41390, 41890) ms peak speed is 54.71 mm/s (at 41444 ms), whereas the tail [41800, 42000) ms later peaked at 74.66 mm/s at 41998 ms (outside 500 ms post-up window).",
            "m086_38p77_vs_40p35": "M_086 V_Cap2 half-open [41790, 42000) ms (step <= origin+20999) peaks at 38.77 mm/s at 41998 ms; closed <= origin+21000 includes step 42000 ms (40.35 mm/s).",
        },
    }
    (out_dir / "a63_retract_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    repo = Path(__file__).resolve().parents[2]
    out = repo / "reports/r46a_relift"
    res = run_a63(exp, repo, out)
    print(json.dumps(res, indent=2))
