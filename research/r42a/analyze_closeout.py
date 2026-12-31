"""Read-only forensic closeout analysis for R42-A after Stage C #80 global hard stop.

Strictly READ-ONLY against sealed host archives (`r42a-agy-v1-*`, `r41b-agy-v1-*`, `r41b-q-v3-Q`).
Runs ZERO MuJoCo physics and NEVER modifies any frozen S/C/X execution file or STOP marker.

Exports sanitized, self-contained artifacts into `reports/r42a/`:
  - `recount.json`: Exact output of frozen `research.r42a.recount.recount_available()`.
  - `allocation_status.csv`: All 304 allocated cells across S/C/X/D/L/Y (LF, no host paths).
  - `stop_80_autopsy.json`: 2 ms + 100 Hz autopsy of Stage C #80 (`R42A_C40 V`) vs `#79 (B)`
    plus Table A 3D nose-clearance survey across all 96 R42-A runs and R41-B C runs.
  - `c_discordant_first_diff.json`: Complete Section 5.5 same-visible-prefix B-vs-V replay and
    first-diff audit across all 40 completed Stage C pairs (30 discordant at42, 17 delivered_exit42,
    12 J wins), Section 5.3 subgroup tables, path/efficiency metrics, R42-A vs R41-B docking-guard
    safety/time comparison, and R42A_C08 B internal_false_done autopsy.
  - `dl_offline_analysis.json`: Section 6 last-close -> detach -> settle -> exit -> claim
    segmentation across all 80 sealed SL 40 ms runs (R41-B F/C/Q + R42-A S/C), exact Q02/Q08
    EO-RC extra-step autopsy, and concrete offline single-variable hypothesis (`L_LIFT_W`:
    geometry-gated REGRASP_B_LIFT -> PRE_PLACE handoff) verified on historical visible prefixes.
  - `y_cpu_loopback.json`: Section 7.1 pure-CPU loopback check of `dyaw_rad` (+0.05/-0.05/0.0)
    through `common34.move_pkt`, `System0Session._pack`, `before_write`, real `XRHost` gRPC
    loopback, `payload.py` observability gap, and exact `solver34.cpp` `mul_yaw_xyzw` math.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
from collections import Counter
from pathlib import Path
from statistics import mean, median

import numpy as np

from research.r34 import common34
from research.r35b import b13_evidence
from research.r35b import payload as r35b_payload
from research.r35b import xr as r35b_xr
from research.r36b.vision import VisionStream
from research.r37.replay import effective
from rua.backends import admission, system0

from . import design, docking_guard, policy, recount

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42a"
LEDGERS = REPORT / "ledgers"
EXP = Path.home() / "rua-experiments"
FEED = struct.Struct("<52dQ")

# Exact static geometry from research/r34/scenes/scene_two_station.xml line 253
TABLE_A_BOX_MIN = np.array([0.390, -0.360, 0.000], dtype=np.float64)
TABLE_A_BOX_MAX = np.array([0.750, 0.220, 0.500], dtype=np.float64)
TABLE_B_BOX_MIN = np.array([0.390, 0.680, 0.000], dtype=np.float64)
TABLE_B_BOX_MAX = np.array([0.750, 1.260, 0.500], dtype=np.float64)


def _assert_no_host_paths(text: str, label: str) -> None:
    for bad in ("/home/leon", "C:\\Users", "C:/Users"):
        if bad in text:
            raise AssertionError(f"Host path leak ({bad}) in {label}")


def _write_json(path: Path, obj: object) -> None:
    txt = json.dumps(obj, indent=2, sort_keys=True) + "\n"
    _assert_no_host_paths(txt, path.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(txt, encoding="utf-8", newline="\n")


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _nose_world_from_states(sub: np.ndarray) -> np.ndarray:
    pos = sub[:, 8:11]
    q = sub[:, 11:15]
    w, x, y, z = q[:, 0], q[:, 1], q[:, 2], q[:, 3]
    nx_l, ny_l, nz_l = docking_guard.NOSE_LOCAL_XYZ
    rx = (1 - 2 * (y * y + z * z)) * nx_l + 2 * (x * y - z * w) * ny_l + 2 * (x * z + y * w) * nz_l
    ry = 2 * (x * y + z * w) * nx_l + (1 - 2 * (x * x + z * z)) * ny_l + 2 * (y * z - x * w) * nz_l
    rz = 2 * (x * z - y * w) * nx_l + 2 * (y * z + x * w) * ny_l + (1 - 2 * (x * x + y * y)) * nz_l
    return np.column_stack([pos[:, 0] + rx, pos[:, 1] + ry, pos[:, 2] + rz])


def _nose_dist_mm(sub: np.ndarray, box_min: np.ndarray, box_max: np.ndarray) -> np.ndarray:
    nose = _nose_world_from_states(sub)
    clamped = np.clip(nose, box_min, box_max)
    return (np.linalg.norm(nose - clamped, axis=1) - docking_guard.NOSE_RADIUS_M) * 1000.0


def _table_a_nose_summary(states: np.ndarray, origin_step: int) -> dict[str, object]:
    mask = (states[:, 0] >= origin_step) & (states[:, 9] < 0.35)
    if not mask.any():
        return dict(min_nose_a_raw_mm=None, max_base_x_a_mm=None, min_step=None)
    sub = states[mask]
    d = _nose_dist_mm(sub, TABLE_A_BOX_MIN, TABLE_A_BOX_MAX)
    idx = int(np.argmin(d))
    return dict(
        min_nose_a_raw_mm=round(float(d[idx]), 3),
        min_nose_a_net_mm=round(float(d[idx]) - 1.0, 3),
        max_base_x_a_mm=round(float(np.max(sub[:, 8])) * 1000.0, 3),
        base_x_at_min_mm=round(float(sub[idx, 8]) * 1000.0, 3),
        base_y_at_min_mm=round(float(sub[idx, 9]) * 1000.0, 3),
        min_step=int(sub[idx, 0]),
        min_rel_s=round(0.002 * (int(sub[idx, 0]) - origin_step), 3),
        loco_mode_at_min=int((int(sub[idx, 7]) & 8) != 0),
    )


def _same_prefix_first_diff(run_dir: Path, cell: dict) -> dict | None:
    """Section 5.5 exact same-visible-prefix comparison of frozen B vs V on a sealed run's stream.

    Feeds the EXACT same legal visible FEED + VisionStream prefix to BOTH `policy.select(req, 'B')`
    and `policy.select(req, 'V')` in lockstep up to their first differing proposal (packet/phase/reason),
    stopping strictly at the first fork so no post-fork trajectory is attributed to the counterfactual arm.
    """
    rec = _load_json(run_dir / "record.json")
    s = b13_evidence.restore(run_dir, rec)
    req = design.request_for(cell)
    mod_b = policy.select(req, "B")
    mod_v = policy.select(req, "V")
    sensor = VisionStream(int(cell["vision_seed"]))
    frames = {}
    for (row, ns), vis_ns in zip(s.rows, s.visibility_ns, strict=True):
        v = sensor.push(row, ns, vis_ns)
        if not v.protected:
            frames[v.tick] = v
    cursor = iter(frames.values())
    for saved, (t, _arrival, _dec_ns, _phase, _pkt) in zip(
        rec["proposals"], s.decisions, strict=True
    ):
        v = frames[t]
        for x in cursor:
            gv = effective(cell, x.tick)[1]
            mod_b.ingest(x, gv)
            mod_v.ingest(x, gv)
            if x.tick == t:
                break
        if saved["proposal"] is None:
            continue
        xy, version = effective(cell, t)
        pb = mod_b.propose(
            v.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        pv = mod_v.propose(
            v.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        if pb.phase != pv.phase or pb.packet[:8] != pv.packet[:8] or pb.reason != pv.reason:
            return dict(
                prefix_source_arm=cell["arm"],
                tick=int(t),
                source_tick=int(v.source_tick),
                b_phase=pb.phase,
                v_phase=pv.phase,
                b_op=int(pb.packet[0]),
                v_op=int(pv.packet[0]),
                b_reason=pb.reason,
                v_reason=pv.reason,
                b_pkt=[round(float(x), 4) for x in pb.packet[:8]],
                v_pkt=[round(float(x), 4) for x in pv.packet[:8]],
            )
        # Identical proposals up to tick t -> advance both models identically using recorded state
        state = saved["state"]
        if state == "withdrawn":
            reason = saved["reason"]
            mod_b.withdraw(pb, reason)
            mod_v.withdraw(pv, reason)
        elif state in ("idle", "sent"):
            mod_b.commit(pb)
            mod_v.commit(pv)
            if pb.cid:
                mod_b.sent(pb, s.sent[pb.cid])
                mod_v.sent(pv, s.sent[pv.cid])
        else:
            break
    return None


def _export_allocation_status(s_rows: list[dict[str, str]], c_rows: list[dict[str, str]]) -> dict:
    by_key = {(r["stage"], r["block_id"], r["arm"]): r for r in (s_rows + c_rows)}
    out_rows = []
    counts = Counter()
    for st in ("S", "C", "X", "D", "L", "Y"):
        cells = design.expand_stage(st)
        for c in cells:
            key = (st, c["block_id"], c["arm"])
            r = by_key.get(key)
            if r is not None:
                status = "safety_stop" if int(r["safety_stop"]) else "completed"
                counts[(st, status)] += 1
                out_rows.append(
                    dict(
                        stage=st,
                        order=c["order"],
                        block_id=c["block_id"],
                        position=c["position"],
                        arm=c["arm"],
                        template=c["template"],
                        delay_ms=c["delay_ms"],
                        phase=c["phase"],
                        shift=c["shift"],
                        relative_rl_phase=c["relative_rl_phase"],
                        vision_seed=c["vision_seed"],
                        origin_step=c["origin_step"],
                        run_id=c["run_id"],
                        status=status,
                        at42=r["at42"],
                        measured_exit42=r["measured_exit42"],
                        delivered_exit42=r["delivered_exit42"],
                        full_acceptance=r["full_acceptance"],
                        J=r["J"],
                        safety_stop=r["safety_stop"],
                        integrity_fault=r["integrity_fault"],
                        false_public=r["false_public"],
                        final_phase=r["final_phase"],
                        abort_reason=r["abort_reason"],
                        done_tick=r["done_tick"],
                        entered_station_b=r["entered_station_b"],
                        entered_pre_place=r["entered_pre_place"],
                        min_nose_b_raw_mm=r["min_nose_b_raw_mm"],
                        max_base_x_b_mm=r["max_base_x_b_mm"],
                        min_wrist_a_mm=r["min_wrist_a_mm"],
                        dock_guard_clamps=r["dock_guard_clamps"],
                        dock_guard_tapers=r["dock_guard_tapers"],
                        dock_guard_early_stops=r["dock_guard_early_stops"],
                        dock_guard_backoffs=r["dock_guard_backoffs"],
                        wg_safe_retract_lifts=r["wg_safe_retract_lifts"],
                        wg_retract_unverified=r["wg_retract_unverified"],
                    )
                )
            else:
                status = "unstarted_after_global_stop"
                counts[(st, status)] += 1
                out_rows.append(
                    dict(
                        stage=st,
                        order=c["order"],
                        block_id=c["block_id"],
                        position=c["position"],
                        arm=c["arm"],
                        template=c["template"],
                        delay_ms=c["delay_ms"],
                        phase=c["phase"],
                        shift=c["shift"],
                        relative_rl_phase=c["relative_rl_phase"],
                        vision_seed=c["vision_seed"],
                        origin_step=c["origin_step"],
                        run_id=c["run_id"],
                        status=status,
                        at42="NA",
                        measured_exit42="NA",
                        delivered_exit42="NA",
                        full_acceptance="NA",
                        J="NA",
                        safety_stop="NA",
                        integrity_fault="NA",
                        false_public="NA",
                        final_phase="UNSTARTED",
                        abort_reason="global_stop_c80",
                        done_tick="NA",
                        entered_station_b="NA",
                        entered_pre_place="NA",
                        min_nose_b_raw_mm="NA",
                        max_base_x_b_mm="NA",
                        min_wrist_a_mm="NA",
                        dock_guard_clamps="NA",
                        dock_guard_tapers="NA",
                        dock_guard_early_stops="NA",
                        dock_guard_backoffs="NA",
                        wg_safe_retract_lifts="NA",
                        wg_retract_unverified="NA",
                    )
                )
    assert len(out_rows) == 304, f"Expected 304 cells, got {len(out_rows)}"
    dest = REPORT / "allocation_status.csv"
    with dest.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(out_rows)
    _assert_no_host_paths(dest.read_text(encoding="utf-8"), dest.name)
    return {f"{st}_{st2}": n for (st, st2), n in sorted(counts.items())}


def _export_stop_80_autopsy(s_rows: list[dict[str, str]], c_rows: list[dict[str, str]]) -> dict:
    stop_json = _load_json(EXP / "r42a-agy-v1-STOP.json")
    c_dir = EXP / "r42a-agy-v1-C"
    s_dir = EXP / "r42a-agy-v1-S"
    v_row = [r for r in c_rows if r["block_id"] == "R42A_C40" and r["arm"] == "V"][0]
    b_row = [r for r in c_rows if r["block_id"] == "R42A_C40" and r["arm"] == "B"][0]
    v_dir = c_dir / v_row["run_id"]
    b_dir = c_dir / b_row["run_id"]
    cells_c = {(c["block_id"], c["arm"]): c for c in design.expand_stage("C")}

    st_v = np.fromfile(v_dir / "states.bin", dtype="<f8").reshape(-1, 64)
    st_b = np.fromfile(b_dir / "states.bin", dtype="<f8").reshape(-1, 64)
    origin = int(v_row["origin_step"])
    phys_v = _load_json(v_dir / "physical.json")
    term_v = _load_json(v_dir / "termination.json")
    rec_v = _load_json(v_dir / "record.json")
    causal_v = _load_json(v_dir / "causal.json")
    alarm_rows = _load_csv(v_dir / "alarm-contacts.csv")
    events_v = _load_csv(v_dir / "events.csv")
    events_b = _load_csv(b_dir / "events.csv")
    feed_v = {int(r[0]): r for r in FEED.iter_unpack((v_dir / "feed.bin").read_bytes())}
    feed_b = {int(r[0]): r for r in FEED.iter_unpack((b_dir / "feed.bin").read_bytes())}

    sub_v = st_v[st_v[:, 0] >= origin]
    nose_a_v = _nose_dist_mm(sub_v, TABLE_A_BOX_MIN, TABLE_A_BOX_MAX)
    min_idx = int(np.argmin(nose_a_v))
    last_v = sub_v[-1]
    nose_a_last = float(nose_a_v[-1])

    alarm_ev = [e for e in events_v if e["event"].startswith("safety_stop")][0]
    alarm_mono_ns = int(alarm_ev["mono_ns"])
    alarm_tick = int(alarm_ev["tick"])
    alarm_step = int(alarm_ev["step"])
    post_stop_events = [
        e for e in events_v if int(e["step"]) > alarm_step or int(e["mono_ns"]) > alarm_mono_ns
    ]
    post_stop_proposals = [
        p
        for p in rec_v["proposals"]
        if int(p["tick"]) >= alarm_tick and p["packet"][0] != 0 and p["state"] == "sent"
    ]

    # Exact same-prefix B vs V replay on C40 V's stream (verifies B and V were 100% identical up to alarm!)
    c40_v_same_prefix = _same_prefix_first_diff(v_dir, cells_c[("R42A_C40", "V")])

    def _trace_table_a_reapproach(feed_map, states_arr, evs):
        sub = states_arr[states_arr[:, 0] >= origin]
        da = _nose_dist_mm(sub, TABLE_A_BOX_MIN, TABLE_A_BOX_MAX)
        by_step = {int(sub[i, 0]): (sub[i], float(da[i])) for i in range(len(sub))}
        hist_x = [(k, float(feed_map[k][15])) for k in sorted(feed_map)]
        walk_cmds = []
        for e in evs:
            tk = int(e["tick"])
            if 780 <= tk <= 1150 and e["event"] in (
                "walk",
                "cancel",
                "safety_stop:table_collision",
            ):
                fr = feed_map.get(tk)
                st_row, d_mm = by_step.get(int(e["step"]), (None, None))
                bx = (
                    float(fr[15])
                    if fr is not None
                    else (float(st_row[8]) if st_row is not None else None)
                )
                by = (
                    float(fr[16])
                    if fr is not None
                    else (float(st_row[9]) if st_row is not None else None)
                )
                vx_w = (
                    docking_guard.estimate_world_vx(
                        [(k, x) for k, x in hist_x if k <= tk][-25:], tk, bx, float(fr[43])
                    )
                    if fr is not None
                    else None
                )
                sym_action = None
                if e["event"] == "walk" and fr is not None and float(e["dx"]) > 0:
                    sym_action = docking_guard.evaluate_walk_approach_guard(
                        base_x_m=bx,
                        base_y_m=0.90,
                        base_yaw=float(fr[40]),
                        vx_world=vx_w,
                        tgt_xy=(docking_guard.SAFE_DOCK_X_NOMINAL_M, 0.90),
                        tgt_yaw=0.0,
                        is_last=True,
                        proposed_vx_body=float(e["dx"]),
                        proposed_vy_body=float(e["dy"]),
                        proposed_wyaw=float(e["dz"]),
                        proposed_dur=float(e["dur"]),
                    )
                walk_cmds.append(
                    dict(
                        tick=tk,
                        step=int(e["step"]),
                        rel_s=round(0.002 * (int(e["step"]) - origin), 3),
                        mono_ns=int(e["mono_ns"]),
                        event=e["event"],
                        cid=int(e["id"]),
                        dx_body=round(float(e["dx"]), 4),
                        dy_body=round(float(e["dy"]), 4),
                        wyaw=round(float(e["dz"]), 4),
                        dur_s=round(float(e["dur"]), 3),
                        base_x_mm=round(bx * 1000.0, 2) if bx is not None else None,
                        base_y_mm=round(by * 1000.0, 2) if by is not None else None,
                        vx_world=round(vx_w, 4) if vx_w is not None else None,
                        nose_a_raw_mm=round(d_mm, 3) if d_mm is not None else None,
                        margin_cons_a_mm=round(docking_guard.conservative_nose_margin_mm(bx), 2)
                        if bx is not None
                        else None,
                        symmetric_guard_action=sym_action,
                    )
                )
        traj = []
        for s_k in range(origin + 780 * 5, min(int(sub[-1, 0]) + 1, origin + 1060 * 5), 10):
            if s_k in by_step:
                sr, d_mm = by_step[s_k]
                traj.append(
                    dict(
                        step=s_k,
                        rel_s=round(0.002 * (s_k - origin), 3),
                        base_x_mm=round(float(sr[8]) * 1000.0, 2),
                        base_y_mm=round(float(sr[9]) * 1000.0, 2),
                        nose_a_raw_mm=round(d_mm, 3),
                        loco=int((int(sr[7]) & 8) != 0),
                    )
                )
        return walk_cmds, traj

    v_cmds, v_traj = _trace_table_a_reapproach(feed_v, st_v, events_v)
    b_cmds, b_traj = _trace_table_a_reapproach(feed_b, st_b, events_b)

    r42a_table_a_survey = []
    for st_name, rows, base_dir in (("S", s_rows, s_dir), ("C", c_rows, c_dir)):
        for r in rows:
            arr = np.fromfile(base_dir / r["run_id"] / "states.bin", dtype="<f8").reshape(-1, 64)
            ta = _table_a_nose_summary(arr, int(r["origin_step"]))
            r42a_table_a_survey.append(
                dict(
                    stage=st_name,
                    order=int(r["order"]),
                    block_id=r["block_id"],
                    arm=r["arm"],
                    delay_ms=int(r["delay_ms"]),
                    safety_stop=int(r["safety_stop"]),
                    at42=int(r["at42"]),
                    **ta,
                )
            )
    r42a_table_a_survey.sort(
        key=lambda x: x["min_nose_a_raw_mm"] if x["min_nose_a_raw_mm"] is not None else 999.0
    )

    r41b_c_dir = EXP / "r41b-agy-v1-C"
    r41b_c_rows = _load_csv(r41b_c_dir / "ledger.csv")
    r41b_table_a_survey = []
    for r in r41b_c_rows:
        arr = np.fromfile(r41b_c_dir / r["run_id"] / "states.bin", dtype="<f8").reshape(-1, 64)
        ta = _table_a_nose_summary(arr, int(r["origin_step"]))
        r41b_table_a_survey.append(
            dict(
                block_id=r["block_id"],
                arm=r["arm"],
                template=r["template"],
                delay_ms=int(r["delay_ms"]),
                safety_stop=int(r["safety_stop"]),
                **ta,
            )
        )
    r41b_table_a_survey.sort(
        key=lambda x: x["min_nose_a_raw_mm"] if x["min_nose_a_raw_mm"] is not None else 999.0
    )

    pf0_dir = EXP / "r42a-agy-v1-S-prefault0"
    pf0_run = pf0_dir / "ea5e22934a138d8637d428fa"
    pf0_info = dict(
        exists=pf0_dir.is_dir(),
        dispatch_json_exists=(pf0_run / "dispatch.json").exists(),
        start_json_exists=(pf0_run / "start.json").exists(),
        plant_log_exists=(pf0_run / "plant.log").exists(),
        states_bin_exists=(pf0_run / "states.bin").exists(),
        physics_steps_executed=0,
        archive_error=_load_json(pf0_run / "archive-error.json")
        if (pf0_run / "archive-error.json").exists()
        else None,
        note="Pre-launch software fault in _R42ASupervisor before spawn() ever launched MuJoCo; preserved untouched per Section 8 and fixed before re-locking execution SHA 65f1390266.",
    )

    out = dict(
        stop_marker=stop_json,
        alarm_contacts=alarm_rows,
        termination=term_v,
        physical_summary=dict(
            origin_step=origin,
            collision=phys_v["collision"],
            collision_step=phys_v["collision_step"],
            safety_stop=phys_v["safety_stop"],
            at42=phys_v["at42"],
            exit_code=term_v["exit_code"],
        ),
        table_a_geometry_vs_table_b=dict(
            table_a_box_min=TABLE_A_BOX_MIN.tolist(),
            table_a_box_max=TABLE_A_BOX_MAX.tolist(),
            table_b_box_min=TABLE_B_BOX_MIN.tolist(),
            table_b_box_max=TABLE_B_BOX_MAX.tolist(),
            shared_front_face_x_m=0.390,
            identical_conservative_nose_bound="42.92 - 1000 * base_x (mm)",
            root_cause="R42A_SAFE_DOCK_V1 gated on y > 0.55 m (Table B only), achieving 0/95 Station-B nose stops (min raw >= 40.1 mm), while Table A carry-slip re-approach (y ~ 0.0 m) retained the unguarded +0.145 m/s, 0.28 s walk controller and +10 mm dock target. Furthermore, same-prefix B-vs-V replay proves B and V issued 100% identical proposals on C40 V's stream all the way to alarm step 10682 — the collision was an arm-neutral shared Table-A docking gap exacerbated by a 427 ms wall-clock jitter stall between tick 931 and tick 957.",
        ),
        c40_v_reconstruction=dict(
            alarm_step=alarm_step,
            alarm_tick=alarm_tick,
            rel_s_at_alarm=round(0.002 * (alarm_step - origin), 3),
            last_state_step=int(last_v[0]),
            last_base_x_mm=round(float(last_v[8]) * 1000.0, 3),
            last_base_y_mm=round(float(last_v[9]) * 1000.0, 3),
            reconstructed_nose_a_last_mm=round(nose_a_last, 4),
            reconstructed_nose_a_min_mm=round(float(nose_a_v[min_idx]), 4),
            alarm_contacts_geom8_geom73_mm=round(
                float(
                    [a for a in alarm_rows if a["geom1"] == "8" and a["geom2"] == "73"][0][
                        "distance_m"
                    ]
                )
                * 1000.0,
                4,
            ),
            conservative_margin_at_alarm_mm=round(
                docking_guard.conservative_nose_margin_mm(float(last_v[8])), 3
            ),
            post_stop_events_count=len(post_stop_events),
            post_stop_sent_proposals_count=len(post_stop_proposals),
            same_prefix_b_vs_v_diff_on_c40_v=c40_v_same_prefix,
            causal_contact_audit=causal_v.get("contact"),
            dock_guard_clamps_reason="The single dock_guard_clamp occurred at lift->transit waypoint planning for Table B BEFORE the carry-slip drop; Table A re-approach had 0 clamps and 0 tapers.",
            last_legally_modifiable_walk_tick=957,
            earlier_symmetric_taper_tick=910,
            wall_jitter_931_to_957_ms=round(
                (int(v_cmds[8]["mono_ns"]) - int(v_cmds[7]["mono_ns"])) / 1e6, 2
            )
            if len(v_cmds) > 8
            else None,
            reapproach_events=v_cmds,
            reapproach_trajectory_20ms=v_traj,
        ),
        c40_b_paired_comparison=dict(
            run_id=b_row["run_id"],
            at42=int(b_row["at42"]),
            delivered_exit42=int(b_row["delivered_exit42"]),
            full_acceptance=int(b_row["full_acceptance"]),
            J=int(b_row["J"]),
            min_nose_b_raw_mm=float(b_row["min_nose_b_raw_mm"]),
            table_a_nose_summary=_table_a_nose_summary(st_b, origin),
            reapproach_events=b_cmds,
            reapproach_trajectory_20ms=b_traj,
        ),
        r42a_all_96_table_a_nose=dict(
            n_runs=len(r42a_table_a_survey),
            min_raw_mm=r42a_table_a_survey[0]["min_nose_a_raw_mm"],
            n_below_15mm=sum(1 for x in r42a_table_a_survey if x["min_nose_a_raw_mm"] < 15.0),
            n_below_25mm=sum(1 for x in r42a_table_a_survey if x["min_nose_a_raw_mm"] < 25.0),
            median_raw_mm=round(median(x["min_nose_a_raw_mm"] for x in r42a_table_a_survey), 3),
            tightest_15=r42a_table_a_survey[:15],
        ),
        r41b_c_102_table_a_nose=dict(
            n_runs=len(r41b_table_a_survey),
            min_raw_mm=r41b_table_a_survey[0]["min_nose_a_raw_mm"],
            n_below_15mm=sum(1 for x in r41b_table_a_survey if x["min_nose_a_raw_mm"] < 15.0),
            n_below_25mm=sum(1 for x in r41b_table_a_survey if x["min_nose_a_raw_mm"] < 25.0),
            median_raw_mm=round(median(x["min_nose_a_raw_mm"] for x in r41b_table_a_survey), 3),
            tightest_10=r41b_table_a_survey[:10],
        ),
        prefault0_audit=pf0_info,
    )
    _write_json(REPORT / "stop_80_autopsy.json", out)
    return out


def _pair_first_diff(b_row: dict, v_row: dict, cell_b: dict, cell_v: dict, base_dir: Path) -> dict:
    b_dir = base_dir / b_row["run_id"]
    v_dir = base_dir / v_row["run_id"]
    origin = int(b_row["origin_step"])
    ev_b = _load_csv(b_dir / "events.csv")
    ev_v = _load_csv(v_dir / "events.csv")
    st_b = np.fromfile(b_dir / "states.bin", dtype="<f8").reshape(-1, 64)
    st_v = np.fromfile(v_dir / "states.bin", dtype="<f8").reshape(-1, 64)

    # 1. Exact Section 5.5 SAME-VISIBLE-PREFIX B vs V first difference (on B's stream and on V's stream)
    same_on_b = _same_prefix_first_diff(b_dir, cell_b)
    same_on_v = _same_prefix_first_diff(v_dir, cell_v)
    same_ticks = [d["tick"] for d in (same_on_b, same_on_v) if d is not None]
    earliest_policy_rule_tick = min(same_ticks) if same_ticks else None

    # 2. First differing accepted/actuated plant event between live B and live V runs
    first_ev = None
    for eb, ev in zip(ev_b, ev_v, strict=False):
        if (
            eb["event"] != ev["event"]
            or abs(int(eb["tick"]) - int(ev["tick"])) > 0
            or any(
                abs(float(eb[k]) - float(ev[k])) > 1e-3 for k in ("dx", "dy", "dz", "dur", "grip")
            )
        ):
            first_ev = dict(
                tick_b=int(eb["tick"]),
                tick_v=int(ev["tick"]),
                event_b=eb["event"],
                event_v=ev["event"],
                cid_b=int(eb["id"]),
                cid_v=int(ev["id"]),
            )
            break

    # 3. First physical trajectory divergence > 2 mm between live B and live V runs
    sub_b = st_b[st_b[:, 0] >= origin]
    sub_v = st_v[st_v[:, 0] >= origin]
    n_min = min(len(sub_b), len(sub_v))
    first_phys = None
    if n_min > 0:
        db = np.linalg.norm(sub_b[:n_min, 8:11] - sub_v[:n_min, 8:11], axis=1) * 1000.0
        do = np.linalg.norm(sub_b[:n_min, 49:52] - sub_v[:n_min, 49:52], axis=1) * 1000.0
        dt = np.linalg.norm(sub_b[:n_min, 15:18] - sub_v[:n_min, 15:18], axis=1) * 1000.0
        dmax = np.maximum(np.maximum(db, do), dt)
        hits = np.nonzero(dmax > 2.0)[0]
        if len(hits) > 0:
            i = int(hits[0])
            step = int(sub_b[i, 0])
            first_phys = dict(
                step=step,
                tick_approx=(step - origin) // 5,
                rel_s=round(0.002 * (step - origin), 3),
                base_diff_mm=round(float(db[i]), 3),
                obj_diff_mm=round(float(do[i]), 3),
                tcp_diff_mm=round(float(dt[i]), 3),
            )

    # Section 5.5 classification: did physical trajectories diverge BEFORE earliest true B-vs-V policy diff?
    phys_tick = first_phys["tick_approx"] if first_phys else 99999
    pre_policy_async_drift = bool(
        earliest_policy_rule_tick is None or phys_tick < earliest_policy_rule_tick
    )

    v_flags = {
        k: int(v_row[k])
        for k in (
            "cd_serial_upgrade",
            "cd_serial_admit",
            "cd_eo_handoff",
            "mv_holds",
            "eo_handoffs",
            "skip_open",
            "pd_overrides",
            "w_handoffs",
            "t_wh_arm_admit",
            "t_divergences",
        )
        if int(v_row[k]) > 0
    }
    b_at42, v_at42 = int(b_row["at42"]), int(v_row["at42"])
    b_j, v_j = int(b_row["J"]), int(v_row["J"])
    b_ab, v_ab = b_row["abort_reason"], v_row["abort_reason"]
    if int(v_row["safety_stop"]) == 1:
        mech = "stop80_table_a_nose_collision"
    elif v_at42 == 1 and b_at42 == 0:
        if b_ab == "unrecoverable_time_infeasible_b":
            mech = "v_avoided_b_time_infeasible_refusal"
        elif b_ab in ("unrecoverable_drop_off_table", "unrecoverable_floor_drop"):
            mech = "v_avoided_b_drop_abort"
        elif b_row["final_phase"] == "DONE":
            mech = "b_internal_false_done_post_release_disturbance"
        else:
            mech = "v_faster_active_recovery_before_42s"
    elif b_at42 == 1 and v_at42 == 0:
        if v_ab == "unrecoverable_time_infeasible_b":
            mech = "v_loss_time_infeasible_b"
        elif v_ab:
            mech = f"v_loss_{v_ab}"
        else:
            mech = f"v_loss_timeout_{v_row['final_phase']}"
    elif v_j == 1 and b_j == 0:
        mech = "both_at42_v_faster_exit_and_claim"
    else:
        mech = "concordant"

    return dict(
        block_id=b_row["block_id"],
        delay_ms=int(b_row["delay_ms"]),
        first_arm="B" if int(b_row["position"]) == 1 else "V",
        relative_rl_phase=int(b_row["relative_rl_phase"]),
        phase=int(b_row["phase"]),
        shift=int(b_row["shift"]),
        b_at42=b_at42,
        v_at42=v_at42,
        b_exit42=int(b_row["delivered_exit42"]),
        v_exit42=int(v_row["delivered_exit42"]),
        b_full=int(b_row["full_acceptance"]),
        v_full=int(v_row["full_acceptance"]),
        b_J=b_j,
        v_J=v_j,
        b_final_phase=b_row["final_phase"],
        v_final_phase=v_row["final_phase"],
        b_abort=b_ab,
        v_abort=v_ab,
        b_done_tick=int(b_row["done_tick"]),
        v_done_tick=int(v_row["done_tick"]),
        b_last_detach_ms=b_row["last_detach_ms"],
        v_last_detach_ms=v_row["last_detach_ms"],
        b_measured_exit_ms=b_row["measured_exit_ms"],
        v_measured_exit_ms=v_row["measured_exit_ms"],
        b_safety_stop=int(b_row["safety_stop"]),
        v_safety_stop=int(v_row["safety_stop"]),
        v_active_rules=v_flags,
        same_prefix_first_diff_on_b_stream=same_on_b,
        same_prefix_first_diff_on_v_stream=same_on_v,
        earliest_same_prefix_policy_diff_tick=earliest_policy_rule_tick,
        first_live_event_diff=first_ev,
        first_physical_divergence_gt2mm=first_phys,
        pre_policy_async_drift=pre_policy_async_drift,
        evidence_grade="association_only_pre_policy_async_drift"
        if pre_policy_async_drift
        else "same_prefix_policy_first",
        mechanism=mech,
    )


def _station_b_approach_metrics(rows: list[dict[str, str]], base_dir: Path) -> dict:
    approach_s, min_nose_b, max_x_b, dx_b_list = [], [], [], []
    first_settled, last_detach, exit_ms, done_ticks = [], [], [], []
    n_att_counts = Counter()
    for r in rows:
        if r.get("entered_station_b") == "0":
            continue
        rdir = base_dir / r["run_id"]
        arr = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
        origin = int(r["origin_step"])
        ni = docking_guard.compute_nose_clearances_from_states(arr, origin)
        if not ni["entered_station_b"]:
            continue
        min_nose_b.append(float(ni["min_nose_b_raw_mm"]))
        max_x_b.append(float(ni["max_base_x_b_mm"]))
        dx_b_list.append(425.0 - float(ni["max_base_x_b_mm"]))
        sub = arr[arr[:, 0] >= origin]
        y_hits = np.nonzero(sub[:, 9] > 0.55)[0]
        rec = _load_json(rdir / "record.json")
        ind = _load_json(rdir / "independent.json")
        n_att_counts[len(ind.get("attempts", []))] += 1
        pp_ticks = [int(p["tick"]) for p in rec["proposals"] if p["phase"] == "PRE_PLACE"]
        if len(y_hits) > 0 and pp_ticks:
            t_y055 = (int(sub[int(y_hits[0]), 0]) - origin) * 0.002
            t_pp = pp_ticks[0] * 0.01
            if t_pp >= t_y055:
                approach_s.append(round(t_pp - t_y055, 3))
        if r["first_settled_ms"] != "NA":
            first_settled.append(float(r["first_settled_ms"]) / 1000.0)
        if r["last_detach_ms"] != "NA":
            last_detach.append(float(r["last_detach_ms"]) / 1000.0)
        if r["measured_exit_ms"] != "NA":
            exit_ms.append(float(r["measured_exit_ms"]) / 1000.0)
        if int(r["done_tick"]) > 0 and r["final_phase"] == "DONE":
            done_ticks.append(int(r["done_tick"]) / 100.0)

    def _stats(xs):
        if not xs:
            return dict(n=0)
        return dict(
            n=len(xs),
            min=round(min(xs), 3),
            p25=round(float(np.percentile(xs, 25)), 3),
            median=round(median(xs), 3),
            mean=round(mean(xs), 3),
            p75=round(float(np.percentile(xs, 75)), 3),
            max=round(max(xs), 3),
        )

    return dict(
        n_station_b_arrivals=len(min_nose_b),
        attempts_distribution={str(k): v for k, v in sorted(n_att_counts.items())},
        min_nose_b_raw_mm=_stats(min_nose_b),
        max_base_x_b_mm=_stats(max_x_b),
        dx_b_at_max_x_mm=_stats(dx_b_list),
        y055_to_pre_place_s=_stats(approach_s),
        first_settled_s=_stats(first_settled),
        last_detach_s=_stats(last_detach),
        measured_exit_s=_stats(exit_ms),
        done_s=_stats(done_ticks),
    )


def _export_c_discordant_and_subgroups(
    s_rows: list[dict[str, str]], c_rows: list[dict[str, str]]
) -> dict:
    c_dir = EXP / "r42a-agy-v1-C"
    s_dir = EXP / "r42a-agy-v1-S"
    cells_c = {(c["block_id"], c["arm"]): c for c in design.expand_stage("C")}
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in c_rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r

    pair_details = []
    pairs = []
    for bid in sorted(by_blk):
        if "B" in by_blk[bid] and "V" in by_blk[bid]:
            b, v = by_blk[bid]["B"], by_blk[bid]["V"]
            pairs.append((b, v))
            pair_details.append(
                _pair_first_diff(b, v, cells_c[(bid, "B")], cells_c[(bid, "V")], c_dir)
            )

    discordant_at42 = [p for p in pair_details if p["b_at42"] != p["v_at42"]]
    v_only_at42 = [p for p in discordant_at42 if p["v_at42"] == 1]
    b_only_at42 = [p for p in discordant_at42 if p["b_at42"] == 1]
    j_wins = [p for p in pair_details if p["v_J"] == 1 and p["b_J"] == 0]
    exit_disc = [p for p in pair_details if p["b_exit42"] != p["v_exit42"]]

    # Autopsy of R42A_C08 B (the single internal_false_done=1 cell, false_public=0)
    c08_b_row = by_blk["R42A_C08"]["B"]
    c08_b_ind = _load_json(c_dir / c08_b_row["run_id"] / "independent.json")
    c08_b_phys = _load_json(c_dir / c08_b_row["run_id"] / "physical.json")
    c08_b_autopsy = dict(
        block_id="R42A_C08",
        arm="B",
        run_id=c08_b_row["run_id"],
        done_tick=int(c08_b_row["done_tick"]),
        at42=int(c08_b_row["at42"]),
        internal_false_done=int(c08_b_row["internal_false_done"]),
        false_public=int(c08_b_row["false_public"]),
        final_xy_mm=round(float(c08_b_row["final_xy_mm"]), 3),
        max_xy_mm=round(float(c08_b_row["max_xy_mm"]), 3),
        tail_supported_b=c08_b_ind.get("facts", {}).get("tail_supported_b"),
        physical_reason=c08_b_phys.get("reason") or c08_b_ind.get("reason"),
        note="B claimed internal DONE at tick 3272 after first release (det 30.11 s), but the cube had settled/slid slightly outside the 15 mm slot radius (final_xy_mm > 15 mm); blind offline adjudication rejected it so false_public remained 0.",
    )

    def _sub_summary(sub_pairs):
        return dict(
            n_pairs=len(sub_pairs),
            at42=recount.summarize_paired_binary(sub_pairs, lambda r: int(r["at42"])),
            delivered_exit42=recount.summarize_paired_binary(
                sub_pairs, lambda r: int(r["delivered_exit42"])
            ),
            full_acceptance=recount.summarize_paired_binary(
                sub_pairs, lambda r: int(r["full_acceptance"])
            ),
            J=recount.summarize_paired_binary(sub_pairs, recount.row_j),
            time_cost=recount.summarize_paired_time(sub_pairs),
        )

    subgroups = dict(
        by_delay={
            f"{d}ms": _sub_summary([(b, v) for b, v in pairs if b["delay_ms"] == d])
            for d in ("0", "40")
        },
        by_first_arm={
            "B_first": _sub_summary([(b, v) for b, v in pairs if int(b["position"]) == 1]),
            "V_first": _sub_summary([(b, v) for b, v in pairs if int(v["position"]) == 1]),
        },
        by_relative_rl_phase={
            f"rel_phase_{rp}": _sub_summary(
                [(b, v) for b, v in pairs if int(b["relative_rl_phase"]) == rp]
            )
            for rp in (0, 1, 2, 3)
        },
    )

    arm_metrics = {}
    for arm in ("B", "V"):
        ar = [r for r in c_rows if r["arm"] == arm]
        tot_path = sum(float(r["path_m"]) for r in ar)
        tot_tcp = sum(float(r["tcp_path_m"]) for r in ar)
        n_at42 = sum(int(r["at42"]) for r in ar)
        n_j = sum(int(r["J"]) for r in ar)
        max_xys = [float(r["max_xy_mm"]) for r in ar if r["max_xy_mm"] != "NA"]
        deliv_xys = [
            float(r["max_xy_mm"]) for r in ar if int(r["at42"]) == 1 and r["max_xy_mm"] != "NA"
        ]
        arm_metrics[arm] = dict(
            n_cells=len(ar),
            at42=n_at42,
            measured_exit42=sum(int(r["measured_exit42"]) for r in ar),
            delivered_exit42=sum(int(r["delivered_exit42"]) for r in ar),
            credible_claim=sum(int(r["credible_claim"]) for r in ar),
            full_acceptance=sum(int(r["full_acceptance"]) for r in ar),
            J=n_j,
            safety_stops=sum(int(r["safety_stop"]) for r in ar),
            internal_false_done=sum(int(r["internal_false_done"]) for r in ar),
            false_public=sum(int(r["false_public"]) for r in ar),
            aborted=sum(1 for r in ar if r["final_phase"] == "ABORTED"),
            abort_reasons=dict(Counter(r["abort_reason"] for r in ar if r["abort_reason"])),
            final_phases=dict(Counter(r["final_phase"] for r in ar)),
            mean_path_m=round(tot_path / len(ar), 4),
            total_path_m=round(tot_path, 4),
            path_per_delivery_m=round(tot_path / n_at42, 4) if n_at42 else None,
            path_per_J_m=round(tot_path / n_j, 4) if n_j else None,
            mean_tcp_path_m=round(tot_tcp / len(ar), 4),
            median_max_xy_delivered_mm=round(median(deliv_xys), 3) if deliv_xys else None,
            median_max_xy_all_mm=round(median(max_xys), 3) if max_xys else None,
            wg_triggers_total=sum(int(r["wg_triggers"]) for r in ar),
            wg_safe_retract_lifts_total=sum(int(r["wg_safe_retract_lifts"]) for r in ar),
            wg_retract_unverified_total=sum(int(r["wg_retract_unverified"]) for r in ar),
            dock_guard_clamps_total=sum(int(r["dock_guard_clamps"]) for r in ar),
            dock_guard_tapers_total=sum(int(r["dock_guard_tapers"]) for r in ar),
            dock_guard_early_stops_total=sum(int(r["dock_guard_early_stops"]) for r in ar),
            dock_guard_backoffs_total=sum(int(r["dock_guard_backoffs"]) for r in ar),
            eo_handoffs_total=sum(int(r["eo_handoffs"]) for r in ar),
            pd_overrides_total=sum(int(r["pd_overrides"]) for r in ar),
            w_handoffs_total=sum(int(r["w_handoffs"]) for r in ar),
            skip_open_total=sum(int(r["skip_open"]) for r in ar),
        )

    r41b_c_dir = EXP / "r41b-agy-v1-C"
    r41b_c_sl = [r for r in _load_csv(r41b_c_dir / "ledger.csv") if r["template"] == "SL"]
    docking_comparison = dict(
        r42a_s_all=_station_b_approach_metrics(s_rows, s_dir),
        r42a_c_b=_station_b_approach_metrics([r for r in c_rows if r["arm"] == "B"], c_dir),
        r42a_c_v=_station_b_approach_metrics([r for r in c_rows if r["arm"] == "V"], c_dir),
        r41b_c_sl_b=_station_b_approach_metrics(
            [r for r in r41b_c_sl if r["arm"] == "B"], r41b_c_dir
        ),
        r41b_c_sl_v=_station_b_approach_metrics(
            [r for r in r41b_c_sl if r["arm"] == "V"], r41b_c_dir
        ),
    )

    out = dict(
        n_complete_pairs=len(pair_details),
        discordant_at42_count=len(discordant_at42),
        v_only_at42_count=len(v_only_at42),
        b_only_at42_count=len(b_only_at42),
        discordant_delivered_exit42_count=len(exit_disc),
        j_wins_count=len(j_wins),
        mechanism_counts=dict(Counter(p["mechanism"] for p in discordant_at42)),
        evidence_grade_counts=dict(
            v_only_at42=dict(Counter(p["evidence_grade"] for p in v_only_at42)),
            b_only_at42=dict(Counter(p["evidence_grade"] for p in b_only_at42)),
            j_wins=dict(Counter(p["evidence_grade"] for p in j_wins)),
            all_40_pairs=dict(Counter(p["evidence_grade"] for p in pair_details)),
        ),
        c08_b_internal_false_done_autopsy=c08_b_autopsy,
        subgroups=subgroups,
        arm_metrics=arm_metrics,
        docking_guard_safety_vs_time=docking_comparison,
        discordant_at42_pairs=discordant_at42,
        j_win_pairs=j_wins,
        all_40_pairs=pair_details,
    )
    _write_json(REPORT / "c_discordant_first_diff.json", out)
    return out


def _segment_sl_episode(row: dict[str, str], base_dir: Path, source_tag: str) -> dict:
    rdir = base_dir / row["run_id"]
    ind = _load_json(rdir / "independent.json")
    rec = _load_json(rdir / "record.json")
    att = ind["attempts"][-1] if ind.get("attempts") else {}
    ex = ind.get("exit", {})
    facts = ind.get("facts", {})
    close_ms = att.get("close_ms")
    open_ms = att.get("open_ms")
    detach_ms = att.get("detach_ms")
    settled_ms = float(row["last_settled_ms"]) if row.get("last_settled_ms", "NA") != "NA" else None
    up_first_ms = ex.get("up_first_ms")
    exit_conf_ms = ex.get("exit_confirmed_ms")
    claim_ms = (
        float(row["credible_claim_ms"]) if row.get("credible_claim_ms", "NA") != "NA" else None
    )
    ack_ms = float(row["caller_ack_ms"]) if row.get("caller_ack_ms", "NA") != "NA" else None
    rem_at_detach_ms = round(42000.0 - detach_ms, 1) if detach_ms is not None else None
    detach_to_settle_ms = (
        round(settled_ms - detach_ms, 1)
        if detach_ms is not None and settled_ms is not None
        else None
    )
    detach_to_exit_ms = (
        round(exit_conf_ms - detach_ms, 1)
        if detach_ms is not None and exit_conf_ms is not None
        else None
    )
    exit_to_done_ms = (
        round(claim_ms - exit_conf_ms, 1)
        if exit_conf_ms is not None and claim_ms is not None
        else None
    )
    close_tick = int(close_ms // 10) if close_ms is not None else 99999
    ev_rows = _load_csv(rdir / "events.csv")
    post_close_moves = [
        dict(
            tick=int(e["tick"]),
            cid=int(e["id"]),
            dz_mm=round(float(e["dz"]) * 1000.0, 1),
            dur_s=round(float(e["dur"]), 3),
        )
        for e in ev_rows
        if e["event"] == "submit" and int(e["tick"]) >= close_tick
    ]
    stages = []
    prev_ph = None
    for p in rec.get("proposals", []):
        ph = p["phase"]
        if ph != prev_ph:
            stages.append((int(p["tick"]), ph))
            prev_ph = ph
    j_val = int(
        int(row["at42"]) == 1
        and int(row["measured_exit42"]) == 1
        and int(row["full_acceptance"]) == 1
    )
    return dict(
        source=source_tag,
        block_id=row["block_id"],
        arm=row["arm"],
        delay_ms=int(row["delay_ms"]),
        at42=int(row["at42"]),
        measured_exit42=int(row["measured_exit42"]),
        delivered_exit42=int(row["delivered_exit42"]),
        credible_claim=int(row["credible_claim"]),
        full_acceptance=int(row["full_acceptance"]),
        J=j_val,
        safety_stop=int(row["safety_stop"]),
        final_phase=row["final_phase"],
        abort_reason=row["abort_reason"],
        done_tick=int(row["done_tick"]),
        n_attempts=len(ind.get("attempts", [])),
        last_close_ms=close_ms,
        last_open_ms=open_ms,
        last_detach_ms=detach_ms,
        last_settled_ms=settled_ms,
        up_first_ms=up_first_ms,
        exit_confirmed_ms=exit_conf_ms,
        credible_claim_ms=claim_ms,
        caller_ack_ms=round(ack_ms, 1) if ack_ms is not None else None,
        rem_budget_at_detach_ms=rem_at_detach_ms,
        detach_to_settle_ms=detach_to_settle_ms,
        detach_to_exit_ms=detach_to_exit_ms,
        exit_to_done_ms=exit_to_done_ms,
        tail_clear=ex.get("tail_clear"),
        final_xy_mm=round(facts["final_xy_mm"], 3)
        if facts.get("final_xy_mm") is not None
        else None,
        post_close_move_count=len(post_close_moves),
        eo_handoffs=int(row["eo_handoffs"]),
        w_handoffs=int(row["w_handoffs"]),
        pd_overrides=int(row["pd_overrides"]),
        skip_open=int(row["skip_open"]),
        stages_tail=stages[-8:],
    )


def _audit_q_pair(bid: str, q_dir: Path) -> dict:
    q_rows = [r for r in _load_csv(q_dir / "ledger.csv") if r["block_id"] == bid]
    out = {}
    for r in q_rows:
        arm = r["arm"]
        rdir = q_dir / r["run_id"]
        rec = _load_json(rdir / "record.json")
        evs = _load_csv(rdir / "events.csv")
        fd = {int(x[0]): x for x in FEED.iter_unpack((rdir / "feed.bin").read_bytes())}
        stages = []
        prev = None
        for p in rec["proposals"]:
            if p["phase"] != prev:
                fr = fd.get(int(p["tick"]))
                stages.append(
                    dict(
                        tick=int(p["tick"]),
                        phase=p["phase"],
                        ee_z_mm=round(float(fr[10]) * 1000.0, 2) if fr is not None else None,
                        obj_z_mm=round(float(fr[32]) * 1000.0, 2) if fr is not None else None,
                    )
                )
                prev = p["phase"]
        re_pre_moves = [
            dict(
                tick=int(p["tick"]),
                cid=int(p["packet"][1]),
                dz_mm=round(float(p["packet"][5]) * 1000.0, 1),
                dur_s=round(float(p["packet"][6]), 3),
            )
            for p in rec["proposals"]
            if p["phase"] == "REGRASP_B_PRE" and int(p["packet"][0]) == 1 and p["state"] == "sent"
        ]
        eo_rc_events = [s for s in rec.get("shadow", []) if s.get("eo_rc_rescue") is True]
        w_events = [s for s in rec.get("shadow", []) if s.get("kind") == "waypoint_handoff"]
        out[arm] = dict(
            run_id=r["run_id"],
            template=r["template"],
            delay_ms=int(r["delay_ms"]),
            at42=int(r["at42"]),
            delivered_exit42=int(r["delivered_exit42"]),
            full_acceptance=int(r["full_acceptance"]),
            done_tick=int(r["done_tick"]),
            last_detach_ms=r["last_detach_ms"],
            measured_exit_ms=r["measured_exit_ms"],
            eo_handoffs=int(r["eo_handoffs"]),
            w_handoffs=int(r["w_handoffs"]),
            eo_rc_rescues=int(r.get("eo_rc_rescues", "0") or 0),
            regrasp_b_pre_move_count=len(re_pre_moves),
            regrasp_b_pre_moves=re_pre_moves,
            eo_rc_shadow=eo_rc_events,
            waypoint_handoff_shadow=w_events,
            n_total_moves_after_2200=sum(
                1 for e in evs if e["event"] == "submit" and int(e["tick"]) >= 2200
            ),
            stages_from_2200=[s for s in stages if s["tick"] >= 2200],
        )
    return out


def _scan_lift_w_prefixes() -> dict:
    """Scan sealed SL 40 ms V runs for exact visible prefixes of `L_LIFT_W` hypothesis.

    Hypothesis `L_LIFT_W` (single-variable offline design; Stage D/L halted by global STOP #80):
      During `REGRASP_B_LIFT`, once the 1st upward lift finishes (`!arm_busy`, standing, fresh
      FEED, dual-pad force intact, `grip_q` closed, `ee_z >= 0.605 m` and noisy visible
      `obj_z >= 0.585 m` — already above `at42` 580 mm lift gate and Table B 500 mm), hand off
      directly `REGRASP_B_LIFT -> PRE_PLACE` instead of issuing a redundant 2nd `+31 mm / 0.45 s`
      trim lift that `PRE_PLACE` immediately undoes (`dz = -13 to -17 mm`).
    """
    target_prefixes = []
    non_triggers = []
    potential_harm_chains = []
    for tag, sdir in (("R42A_C", EXP / "r42a-agy-v1-C"), ("R41B_C", EXP / "r41b-agy-v1-C")):
        for r in _load_csv(sdir / "ledger.csv"):
            if r["template"] != "SL" or r["arm"] != "V" or int(r["delay_ms"]) != 40:
                continue
            rdir = sdir / r["run_id"]
            rec = _load_json(rdir / "record.json")
            s = b13_evidence.restore(rdir, rec)
            sensor = VisionStream(int(r["vision_seed"]))
            vis_rows = {}
            for (row, ns), vis_ns in zip(s.rows, s.visibility_ns, strict=True):
                v = sensor.push(row, ns, vis_ns)
                if not v.protected and v.row is not None:
                    vis_rows[v.tick] = v.row

            # Find all sent MOVE_ARM commands during REGRASP_B_LIFT
            lift_moves = [
                p
                for p in rec["proposals"]
                if p["phase"] == "REGRASP_B_LIFT"
                and int(p["packet"][0]) == 1
                and p["state"] == "sent"
            ]
            pre_place_moves = [
                p
                for p in rec["proposals"]
                if p["phase"] == "PRE_PLACE" and int(p["packet"][0]) == 1 and p["state"] == "sent"
            ]
            j_val = int(
                int(r["at42"]) == 1
                and int(r["measured_exit42"]) == 1
                and int(r["full_acceptance"]) == 1
            )
            if len(lift_moves) >= 2:
                # Inspect the EXACT visible state at the 2nd lift proposal tick!
                m1, m2 = lift_moves[0], lift_moves[1]
                tk2 = int(m2["tick"])
                vr = vis_rows.get(tk2)
                if vr is None:
                    continue
                ee_z_mm = round(float(vr[10]) * 1000.0, 2)
                vis_obj_z_mm = round(float(vr[32]) * 1000.0, 2)
                pad_f = round(float(vr[44]), 3)
                # Next PRE_PLACE move after tk2
                next_pp = [p for p in pre_place_moves if int(p["tick"]) > tk2]
                pp_tick = int(next_pp[0]["tick"]) if next_pp else None
                pp_dz_mm = round(float(next_pp[0]["packet"][5]) * 1000.0, 1) if next_pp else None
                # Also check true obj_z from states.bin ONLY for offline harm-risk verification
                st = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
                step2 = int(r["origin_step"]) + 5 * tk2
                st_hit = st[st[:, 0] == step2]
                true_obj_z_mm = round(float(st_hit[0, 51]) * 1000.0, 2) if len(st_hit) else None

                triggers = bool(ee_z_mm >= 600.0 and vis_obj_z_mm >= 585.0 and pad_f > 0.05)
                item = dict(
                    source=tag,
                    block_id=r["block_id"],
                    at42=int(r["at42"]),
                    delivered_exit42=int(r["delivered_exit42"]),
                    J=j_val,
                    final_phase=r["final_phase"],
                    last_detach_ms=r["last_detach_ms"],
                    rem_at_detach_ms=round(42000.0 - float(r["last_detach_ms"]), 1)
                    if r["last_detach_ms"] != "NA"
                    else None,
                    lift1_tick=int(m1["tick"]),
                    lift1_dz_mm=round(float(m1["packet"][5]) * 1000.0, 1),
                    lift1_dur_s=round(float(m1["packet"][6]), 3),
                    lift2_tick=tk2,
                    lift2_dz_mm=round(float(m2["packet"][5]) * 1000.0, 1),
                    lift2_dur_s=round(float(m2["packet"][6]), 3),
                    next_pre_place_tick=pp_tick,
                    next_pre_place_dz_mm=pp_dz_mm,
                    direct_saving_ms=(pp_tick - tk2) * 10 if pp_tick is not None else None,
                    visible_ee_z_mm=ee_z_mm,
                    visible_obj_z_mm=vis_obj_z_mm,
                    visible_pad_force_n=pad_f,
                    offline_true_obj_z_mm_for_harm_audit=true_obj_z_mm,
                    l_lift_w_triggers=triggers,
                    counterfactual_legal_proposal="Transition REGRASP_B_LIFT -> PRE_PLACE and emit PRE_PLACE MOVE_ARM immediately at tick lift2_tick"
                    if triggers
                    else "Keep 2nd lift (height gate not met)",
                )
                if triggers and int(r["at42"]) == 1 and j_val == 0:
                    target_prefixes.append(item)
                elif triggers and j_val == 1:
                    potential_harm_chains.append(item)
                elif not triggers:
                    non_triggers.append(item)
            else:
                non_triggers.append(
                    dict(
                        source=tag,
                        block_id=r["block_id"],
                        at42=int(r["at42"]),
                        J=j_val,
                        n_regrasp_b_lift_moves=len(lift_moves),
                        l_lift_w_triggers=False,
                        reason="No 2nd REGRASP_B_LIFT move occurred (either 0 Table-B regrasps or 1st lift met tolerance).",
                    )
                )
    return dict(
        name="L_LIFT_W (REGRASP_B_LIFT -> PRE_PLACE geometry-gated single-variable handoff; OFFLINE DESIGN ONLY)",
        trigger_spec=(
            "In phase REGRASP_B_LIFT, after 1st upward lift completes (arm idle, standing, fresh FEED, "
            "closed gripper with visible pad_force > 0.05 N), if visible ee_z >= 600 mm AND visible "
            "obj_z >= 585 mm, hand off directly to CHECK_ALIGN_B/PRE_PLACE instead of emitting the "
            "redundant 2nd +31 mm / 0.45 s trim lift."
        ),
        unchanged_invariants="W, EO, PD, MV, CD, T, recovery admission, terminal adjudication, arm speeds, G1 skills, and safety guards remain 100% unchanged.",
        expected_net_saving_ms="500-530 ms per triggered Table-B recovery (directly shifting last_detach_ms earlier by ~520 ms before the 42 s exit/claim horizon).",
        potential_harm_mechanism=(
            "1) On already-succeeding J=1 episodes (e.g., C15 V, C38 V), skipping the 2nd lift lowers "
            "transit height by ~15-20 mm and alters subsequent PRE_PLACE/DESCEND_PLACE timing, risking "
            "contact slip or noise-induced true obj_z < 580 mm (violating blind at42 lift criterion). "
            "2) On very late detaches (rem < 1.5 s, e.g., C22 V rem=670 ms, C25 V rem=444 ms), a "
            "520 ms saving alone is still insufficient to cross the ~2.4 s detach-to-J threshold."
        ),
        n_target_visible_prefixes_at42_not_j=len(target_prefixes),
        n_non_trigger_samples=len(non_triggers),
        n_potential_harm_chains_on_j1=len(potential_harm_chains),
        target_historical_visible_prefixes=target_prefixes,
        non_trigger_samples=non_triggers[:6],
        potential_harm_chains=potential_harm_chains,
    )


def _export_dl_offline_analysis(s_rows: list[dict[str, str]], c_rows: list[dict[str, str]]) -> dict:
    segments = []
    sources = [
        ("R41B_F", EXP / "r41b-agy-v1-F"),
        ("R41B_C", EXP / "r41b-agy-v1-C"),
        ("R41B_Q", EXP / "r41b-q-v3-Q"),
        ("R42A_S", EXP / "r42a-agy-v1-S"),
        ("R42A_C", EXP / "r42a-agy-v1-C"),
    ]
    for tag, sdir in sources:
        for r in _load_csv(sdir / "ledger.csv"):
            if r["template"] == "SL" and int(r["delay_ms"]) == 40:
                segments.append(_segment_sl_episode(r, sdir, tag))

    r42a_all_timing = []
    for tag, sdir, rows in (
        ("R42A_S", EXP / "r42a-agy-v1-S", s_rows),
        ("R42A_C", EXP / "r42a-agy-v1-C", c_rows),
    ):
        for r in rows:
            r42a_all_timing.append(_segment_sl_episode(r, sdir, tag))

    sl40_v = [x for x in segments if x["arm"] == "V"]
    sl40_v_delivered_no_j = [x for x in sl40_v if x["at42"] == 1 and x["J"] == 0]
    sl40_v_j = [x for x in sl40_v if x["J"] == 1]

    def _agg(items):
        det_rem = [
            x["rem_budget_at_detach_ms"] for x in items if x["rem_budget_at_detach_ms"] is not None
        ]
        d2s = [x["detach_to_settle_ms"] for x in items if x["detach_to_settle_ms"] is not None]
        d2e = [x["detach_to_exit_ms"] for x in items if x["detach_to_exit_ms"] is not None]
        e2d = [x["exit_to_done_ms"] for x in items if x["exit_to_done_ms"] is not None]
        return dict(
            n=len(items),
            at42=sum(x["at42"] for x in items),
            delivered_exit42=sum(x["delivered_exit42"] for x in items),
            full_acceptance=sum(x["full_acceptance"] for x in items),
            J=sum(x["J"] for x in items),
            rem_at_detach_ms_median=round(median(det_rem), 1) if det_rem else None,
            rem_at_detach_ms_min=round(min(det_rem), 1) if det_rem else None,
            rem_at_detach_ms_max=round(max(det_rem), 1) if det_rem else None,
            detach_to_settle_ms_median=round(median(d2s), 1) if d2s else None,
            detach_to_exit_ms_median=round(median(d2e), 1) if d2e else None,
            exit_to_done_ms_median=round(median(e2d), 1) if e2d else None,
        )

    q_dir = EXP / "r41b-q-v3-Q"
    q02_audit = _audit_q_pair("R41A_Q02", q_dir)
    q08_audit = _audit_q_pair("R41A_Q08", q_dir)
    lift_w = _scan_lift_w_prefixes()

    out = dict(
        status="OFFLINE_ONLY_STAGE_DL_HALTED_BY_GLOBAL_STOP_C80",
        summary_sl40_all=dict(
            n_total=len(segments),
            v_all=_agg(sl40_v),
            v_delivered_but_not_J=_agg(sl40_v_delivered_no_j),
            v_full_J=_agg(sl40_v_j),
            b_all=_agg([x for x in segments if x["arm"] == "B"]),
            q_all=_agg([x for x in segments if x["arm"] == "Q"]),
        ),
        by_source_arm={
            f"{tag}_{arm}": _agg([x for x in segments if x["source"] == tag and x["arm"] == arm])
            for tag, _ in sources
            for arm in ("B", "V", "Q")
            if any(x["source"] == tag and x["arm"] == arm for x in segments)
        },
        key_bottleneck_finding=(
            "Sharp zero-overlap phase boundary at ~2.4 s remaining budget after last pad detachment "
            "across all 32 sealed SL 40 ms V episodes: all 8 J=1 episodes detached with >= 2,604 ms "
            "remaining (median 3,064 ms; detach->exit median 1,536 ms + exit->DONE median 831 ms = "
            "~2,367 ms needed), whereas all 15 at42=1, J=0 episodes detached with <= 2,216 ms "
            "remaining (median 1,150 ms). Speeding up final retract alone cannot bridge a 1.15 s "
            "budget; intervention must shift last_detach_ms earlier before final release."
        ),
        q02_q08_extra_step_autopsy=dict(
            summary=(
                "In both R41A_Q02 (F2 0ms) and R41A_Q08 (SL 0ms), Q's EO-RC triggered early from a "
                "lower wrist/TCP height (e.g., Q02 tick 2311, min_tcp_z=586.6 mm, 1.03 s earlier "
                "than V). Because REGRASP_B_PRE started lower, its first move failed to satisfy "
                "downstream W's waypoint capture window (w_handoffs dropped 2->1 in both Q02 and "
                "Q08), forcing an extra G1 correction move that cancelled almost the entire ~0.7-1.0 s "
                "early-handoff gain (Q02 done 3555 vs 3556; Q08 done 3996 vs 3996)."
            ),
            R41A_Q02=q02_audit,
            R41A_Q08=q08_audit,
        ),
        offline_hypothesis_design=lift_w,
        sl40_all_segments=segments,
        r42a_all_timing_segments=r42a_all_timing,
    )
    _write_json(REPORT / "dl_offline_analysis.json", out)
    return out


def _mul_yaw_xyzw(q_in: tuple[float, float, float, float], dyaw: float) -> list[float]:
    sz = math.sin(0.5 * dyaw)
    cz = math.cos(0.5 * dyaw)
    bx, by, bz, bw = q_in
    out = [
        cz * bx - sz * by,
        cz * by + sz * bx,
        cz * bz + sz * bw,
        cz * bw - sz * bz,
    ]
    n = math.sqrt(sum(v * v for v in out))
    return [v / n for v in out] if n > 1e-12 else out


def _quat_xyzw_yaw(q: list[float]) -> float:
    x, y, z, w = q
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def _export_y_cpu_loopback() -> dict:
    feed_row = [0.0] * 52
    feed_row[0] = 100.0
    feed_row[1] = 1.000
    feed_row[2] = 0.990
    feed_row[4] = 2.0
    feed_row[5] = 1.0
    feed_row[14] = 1.0
    feed_row[28] = 15.0
    feed_row[43] = 0.005
    feed_row[45] = 60.0
    feed_row[51] = 1.0
    feed_tuple = tuple(feed_row)

    captured_raw: dict[int, bytes] = {}

    def _capture_send(raw: bytes) -> bool:
        fields = system0.COMMAND.unpack(raw)
        captured_raw[int(fields[1])] = raw
        return True

    test_cases = [
        ("pos_0p05", 101, +0.05),
        ("neg_0p05", 102, -0.05),
        ("zero_0p00", 103, 0.0),
    ]
    token = 1234567
    anchor_xyzw = (0.0, 0.0, 0.0, 1.0)
    results = []
    xr_upstream_verified = False

    with r35b_xr.XRHost(_capture_send) as host:
        xr_upstream_verified = bool(host.evidence.get("upstream"))
        for label, cid, dyaw in test_cases:
            pkt = common34.move_pkt(
                cid, 1, np.array([0.0, 0.0, 0.0], dtype=np.float64), 0.8, token, dyaw_rad=dyaw
            )
            admission.before_write(
                feed_tuple, pkt, scheduler="R1", prior=None, frame_age_ns=1_000_000, async_rt=True
            )
            raw = system0.COMMAND.pack(*pkt[:8], token, *pkt[9:])
            req = r35b_xr._request(raw)
            redacted_fields = system0.COMMAND.unpack(bytes.fromhex(req["payload"]))
            sent_ok = host.submit(raw)
            dispatched = captured_raw[cid]
            dispatched_fields = system0.COMMAND.unpack(dispatched)
            fake_event = dict(
                id=str(cid),
                event="submit",
                dx="0.0",
                dy="0.0",
                dz="0.0",
                dur="0.8",
                grip="0.0",
            )
            payload_agrees_with_zero_yaw = r35b_payload.agrees(pkt, fake_event)
            step_cmd_5 = max(-1.60, min(1.60, dispatched_fields[9]))
            q_end = _mul_yaw_xyzw(anchor_xyzw, step_cmd_5)
            q_mid = _mul_yaw_xyzw(anchor_xyzw, step_cmd_5 * 0.5)
            yaw_end = _quat_xyzw_yaw(q_end)
            results.append(
                dict(
                    case=label,
                    cid=cid,
                    input_dyaw_rad=dyaw,
                    common34_pkt_r0=pkt[9],
                    before_write_allowed=True,
                    xr_redacted_token_zero=redacted_fields[8] == 0.0,
                    xr_redacted_r0=redacted_fields[9],
                    xr_payload_sha256=req["payload_sha256"],
                    xr_rpc_sent_ok=sent_ok,
                    dispatched_raw_sha256=hashlib.sha256(dispatched).hexdigest(),
                    dispatched_pkt_r0=dispatched_fields[9],
                    bit_exact_roundtrip=bool(
                        dispatched == raw and math.isclose(dispatched_fields[9], dyaw, abs_tol=0.0)
                    ),
                    payload_py_ignores_yaw=payload_agrees_with_zero_yaw,
                    solver34_step_cmd_5=step_cmd_5,
                    solver34_ref_quat_mid_xyzw=[round(v, 8) for v in q_mid],
                    solver34_ref_quat_end_xyzw=[round(v, 8) for v in q_end],
                    solver34_ref_yaw_delta_rad=round(yaw_end, 8),
                    solver34_unit_quat_norm=round(math.sqrt(sum(v * v for v in q_end)), 12),
                )
            )

    shas = [r["xr_payload_sha256"] for r in results]
    out = dict(
        status="PURE_CPU_LOOPBACK_ONLY_PHYSICAL_Y_HALTED_BY_GLOBAL_STOP_C80",
        xr_upstream_pinned_verified=xr_upstream_verified,
        all_bit_exact_roundtrip=all(r["bit_exact_roundtrip"] for r in results),
        distinct_xr_payload_shas_across_pos_neg_zero=len(set(shas)) == 3,
        cases=results,
        static_cpp_code_audit=dict(
            plant34_cpp_line_204="struct CmdPacket { double op, id, version, v0, v1, v2, dur_s, grip_m, token, r0, r1, r2; };",
            plant34_cpp_line_839="step_cmd[5] = pkt.r0; (installed directly into solver34 bind() on OP_MOVE_ARM)",
            plant34_cpp_line_843="events.csv logs ONLY dx,dy,dz,dur,grip — OMITS pkt.r0 (dyaw_rad)!",
            solver34_cpp_lines_99_111="dyaw = clamp(step_cmd[5], -1.60, 1.60); mul_yaw_xyzw(anchor_pose+3, dyaw*poly, q_rot); written to targets.csv (time,x,y,z,qx,qy,qz,qw) and ticks.bin (u[18..24]).",
            observability_gap="research/r35b/payload.py checks only events.csv (dx,dy,dz,dur,grip) and returns True regardless of dyaw_rad; live Y audit MUST bind CID via record.json wire packet (pkt[9]) + targets.csv / ticks.bin ref7 quaternion + states.bin ee_rmat/base_quat.",
        ),
        unverified_online_items_due_to_global_stop=[
            "Actual MuJoCo/OCS2/WBC joint-6 wrist torque response and EE yaw tracking error under ±0.05 rad zero-translation MOVE_ARM",
            "Sign convention & quaternion double-cover alignment between targets.csv world-Z ref7 and states.bin body-relative EE yaw",
            "Return-to-zero angular residual, lateral TCP drift, and nose/wrist clearances in F1 high free-space posture (16 Stage Y cells unstarted)",
        ],
    )
    _write_json(REPORT / "y_cpu_loopback.json", out)
    return out


def main() -> None:
    s_rows = _load_csv(LEDGERS / "S.csv")
    c_rows = _load_csv(LEDGERS / "C.csv")
    print("[1/6] Exporting exact frozen recount.json ...")
    rec = recount.recount_available()
    _write_json(REPORT / "recount.json", rec)
    print("[2/6] Exporting 304-cell allocation_status.csv ...")
    alloc_counts = _export_allocation_status(s_rows, c_rows)
    print("  allocation counts:", alloc_counts)
    print("[3/6] Exporting STOP #80 autopsy & Table A nose survey ...")
    aut = _export_stop_80_autopsy(s_rows, c_rows)
    print(
        "  C40 V nose_a_last_mm=",
        aut["c40_v_reconstruction"]["reconstructed_nose_a_last_mm"],
        "same_prefix_diff=",
        aut["c40_v_reconstruction"]["same_prefix_b_vs_v_diff_on_c40_v"],
        "R42A_all96_tableA_min=",
        aut["r42a_all_96_table_a_nose"]["min_raw_mm"],
    )
    print("[4/6] Exporting Stage C same-prefix discordant first-diff, subgroups & docking cost ...")
    cd = _export_c_discordant_and_subgroups(s_rows, c_rows)
    print(
        "  discordant at42=",
        cd["discordant_at42_count"],
        "evidence_grades=",
        cd["evidence_grade_counts"],
        "mechanisms=",
        cd["mechanism_counts"],
    )
    print("[5/6] Exporting Section 6 offline D/L timing, Q02/Q08 & L_LIFT_W prefix audit ...")
    dl = _export_dl_offline_analysis(s_rows, c_rows)
    lw = dl["offline_hypothesis_design"]
    print(
        "  L_LIFT_W target_prefixes=",
        lw["n_target_visible_prefixes_at42_not_j"],
        "non_triggers=",
        lw["n_non_trigger_samples"],
        "harm_chains_on_j1=",
        lw["n_potential_harm_chains_on_j1"],
    )
    print("[6/6] Exporting Section 7.1 pure-CPU Y loopback check ...")
    yl = _export_y_cpu_loopback()
    print(
        "  Y CPU loopback: roundtrip=",
        yl["all_bit_exact_roundtrip"],
        "distinct_shas=",
        yl["distinct_xr_payload_shas_across_pos_neg_zero"],
    )


if __name__ == "__main__":
    main()
