"""A6.1 read-only backward timeline, strict completed-down cutoff audit, G2_032 50 ms
critical-age sensitivity check, and B-table post-relift loss budget across all 260 V sources.

Strictly read-only over sealed archives; ZERO new physics; ZERO private paths in outputs.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
import struct
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from research.r36b.vision import VisionStream
from research.r40 import grasp_verify

FEED_BIN_FMT = struct.Struct("<52dQ")
FEED_BIN_SIZE = FEED_BIN_FMT.size
LIMIT_STEPS = 21000  # 42.0 s at 500 Hz
LIMIT_TICKS = 4200  # 42.0 s at 100 Hz

SPLITS = (
    (
        "dev_r44_g2",
        "3dfd2ff71423ec03203de43df089755569ca2c13",
        "G2",
        "r44-agy-v1-G2",
        "reports/r44/ledgers/G2.csv",
    ),
    (
        "retro_r45_m",
        "cf4ca675ecf7035bc3299b9c124c92d208061a54",
        "M",
        "r45-agy-v1-M",
        "reports/r45/ledgers/M.csv",
    ),
    (
        "retro_r45_t",
        "cf4ca675ecf7035bc3299b9c124c92d208061a54",
        "T",
        "r45-agy-v1-T",
        "reports/r45/ledgers/T.csv",
    ),
)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _read_feed(path: Path) -> list[tuple[tuple[float, ...], int]]:
    raw = path.read_bytes()
    n = len(raw) // FEED_BIN_SIZE
    out: list[tuple[tuple[float, ...], int]] = []
    for i in range(n):
        unp = FEED_BIN_FMT.unpack_from(raw, i * FEED_BIN_SIZE)
        out.append((unp[:52], int(unp[52])))
    return out


def _build_vision_frames(
    run_dir: Path, rec: dict[str, Any], vision_seed: int
) -> tuple[dict[int, Any], dict[int, tuple[float, ...]], bool]:
    """Reconstruct exact online VisionFrame stream from feed.bin + record['vision']."""
    raw_feeds = _read_feed(run_dir / "feed.bin")
    vis_audit = rec.get("vision") or []
    sensor = VisionStream(vision_seed)
    frames: dict[int, Any] = {}
    raw_map: dict[int, tuple[float, ...]] = {}
    exact_ok = len(raw_feeds) == len(vis_audit)
    for idx, (row, arrival_ns) in enumerate(raw_feeds):
        obs = vis_audit[idx] if idx < len(vis_audit) else None
        vis_ns = obs.get("visible_ns") if isinstance(obs, dict) else None
        vf = sensor.push(row, arrival_ns, vis_ns)
        if obs is not None and vf.audit().get("row_sha256") != obs.get("row_sha256"):
            exact_ok = False
        tk = int(round(row[0]))
        raw_map[tk] = row
        if not vf.protected:
            frames[vf.tick] = vf
    return frames, raw_map, exact_ok


def _body_rel_xy(
    base_xy: tuple[float, float], base_yaw: float, target_xy: tuple[float, float]
) -> tuple[float, float]:
    dx = float(target_xy[0]) - float(base_xy[0])
    dy = float(target_xy[1]) - float(base_xy[1])
    c = math.cos(base_yaw)
    s = math.sin(base_yaw)
    return (c * dx + s * dy, -s * dx + c * dy)


def _fmt(val: float | int | None, nd: int = 2) -> str:
    if val is None:
        return "NA"
    if isinstance(val, int):
        return str(val)
    return str(round(float(val), nd))


def _med_iqr(vals: list[float]) -> tuple[str, str, str]:
    if not vals:
        return "NA", "NA", "NA"
    sv = sorted(vals)
    med = statistics.median(sv)
    q25 = float(np.percentile(sv, 25))
    q75 = float(np.percentile(sv, 75))
    return str(round(med, 1)), str(round(q25, 1)), str(round(q75, 1))


def audit_g2_032_tick_2917(exp_root: Path, repo_root: Path) -> dict[str, Any]:
    """Explicit sensitivity audit of R44_G2_032 around tick 2917 (50 ms critical vision age)."""
    lrows = [
        r
        for r in _read_csv(repo_root / "reports/r44/ledgers/G2.csv")
        if r["arm"] == "V" and r["block_id"] == "R44_G2_032"
    ]
    assert len(lrows) == 1
    lrow = lrows[0]
    rid = lrow["run_id"]
    cdir = exp_root / "r44-agy-v1-G2" / rid
    rec = _read_json(cdir / "record.json")
    vseed = int(lrow["vision_seed"])
    frames, raw_map, exact = _build_vision_frames(cdir, rec, vseed)
    goal_xy = [0.425, 1.12]
    ticks_info = []
    for tk in (2910, 2915, 2916, 2917, 2918, 2920, 2968):
        vf = frames.get(tk)
        if vf is None or vf.row is None:
            continue
        r = vf.row
        raw_r = raw_map[tk]
        src_tk = vf.source_tick
        src_raw = raw_map.get(src_tk) if src_tk is not None else None
        float_age_ms = float(vf.vision_age_ms) if vf.vision_age_ms is not None else None
        sim_diff_ms = (
            (float(raw_r[1]) - float(src_raw[1])) * 1000.0 if src_raw is not None else None
        )
        int_tick_age_ms = (tk - int(src_tk)) * 10 if src_tk is not None else None
        err_mm = math.hypot(float(r[30]) - goal_xy[0], float(r[31]) - goal_xy[1]) * 1000.0
        ticks_info.append(
            {
                "tick": tk,
                "source_tick": src_tk,
                "raw_sim_s": repr(float(raw_r[1])),
                "src_sim_s": repr(float(src_raw[1])) if src_raw is not None else None,
                "unrounded_vision_age_ms": repr(float_age_ms),
                "unrounded_sim_diff_ms": repr(sim_diff_ms),
                "int_source_tick_age_ms": int_tick_age_ms,
                "passes_le_50_float": bool(
                    float_age_ms is not None and 0.0 <= float_age_ms <= 50.0
                ),
                "passes_le_50_int_tick": bool(
                    int_tick_age_ms is not None and 0 <= int_tick_age_ms <= 50
                ),
                "tcp_z_mm": round(float(r[10]) * 1000.0, 4),
                "vis_obj_z_mm": round(float(r[32]) * 1000.0, 4),
                "vis_obj_err_mm": round(err_mm, 4),
                "vis_zone": int(round(float(r[37]))),
                "arm_busy": int(round(float(r[7]))),
            }
        )

    r46a_votes = [
        r
        for r in _read_csv(repo_root / "reports/r46a/shadow_votes.csv")
        if r["block_id"] == "R44_G2_032"
    ]
    return {
        "block_id": "R44_G2_032",
        "run_id": rid,
        "vision_exact": exact,
        "ticks": ticks_info,
        "r46a_sealed_shadow_votes": r46a_votes,
    }


def _find_strict_active_and_complete(
    frames: dict[int, Any],
    all_ticks_sorted: list[int],
    cid: int,
    write_tick: int,
    send_ns: int,
    epoch: int,
    cutoff_tick: int,
) -> dict[str, Any]:
    """Strict cutoff version: NEVER reads past cutoff_tick (fixes R46-A extract_a1 +5 tick lookahead!)."""
    active_tk: int | None = None
    active_z: float | None = None
    comp_tk: int | None = None
    for tk in all_ticks_sorted:
        if tk <= write_tick:
            continue
        if tk > cutoff_tick:
            break
        vf = frames[tk]
        r = vf.row
        if r is None:
            continue
        if active_tk is None:
            if (
                int(round(r[6])) == cid
                and int(round(r[5])) == epoch
                and int(round(r[4])) == 2
                and 0.0 <= float(r[1]) - float(r[2]) <= 0.025
                and min(int(r[3]), vf.arrival_ns) >= send_ns
            ):
                active_tk = tk
                active_z = float(r[10])
                if r[7] == 0.0:
                    comp_tk = tk
                    break
        else:
            if int(round(r[6])) == cid and r[7] == 0.0:
                comp_tk = tk
                break
            if int(round(r[6])) != cid:
                break
    return {
        "active_tick": active_tk,
        "active_z_m": active_z,
        "completed_tick": comp_tk,
    }


def _extract_source(
    split: str,
    source_sha: str,
    stage: str,
    raw_dir: Path,
    lrow: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rid = lrow["run_id"]
    bid = lrow["block_id"]
    arm = lrow["arm"]
    delay_ms = int(lrow.get("xr_added_ms") or lrow["delay_ms"])
    rel_phase = int(lrow["relative_rl_phase"])
    template = lrow["template"]
    vseed = int(lrow["vision_seed"])
    at42 = int(lrow["at42"])
    J = int(lrow["J"])
    final_phase = lrow["final_phase"]
    abort_reason = lrow.get("abort_reason", "")
    cdir = raw_dir / rid

    rec = _read_json(cdir / "record.json")
    phys = _read_json(cdir / "physical.json")
    origin = int(phys["origin_step"])
    frames, raw_map, vis_exact = _build_vision_frames(cdir, rec, vseed)
    all_ticks = sorted(frames.keys())
    max_tick = all_ticks[-1] if all_ticks else 0

    st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
    k_limit = min(len(st) - 1, origin + LIMIT_STEPS)

    # Events from events.csv (real plant accepts: id = cid, step = physics step)
    events = _read_csv(cdir / "events.csv") if (cdir / "events.csv").exists() else []
    ev_by_cid: dict[int, dict[str, str]] = {}
    for ev in events:
        if (
            ev.get("id")
            and ev["id"].isdigit()
            and ev.get("event") in ("submit", "grip", "walk", "cancel", "release")
        ):
            c = int(ev["id"])
            if c not in ev_by_cid:
                ev_by_cid[c] = ev

    props = rec.get("proposals") or []
    sent_map = rec.get("sent") or {}
    pol_sum = rec.get("policy") or {}
    trace = pol_sum.get("trace") or []
    decisions = pol_sum.get("decisions") or []
    shadow = rec.get("shadow") or []

    phase_spans: list[dict[str, Any]] = []
    for idx, item in enumerate(trace):
        tk0 = int(item[0])
        ph = str(item[1])
        tk1 = int(trace[idx + 1][0]) if idx + 1 < len(trace) else min(max_tick, LIMIT_TICKS)
        phase_spans.append({"idx": idx, "phase": ph, "start_tick": tk0, "end_tick": tk1})

    def first_phase_tick(ph: str, after_tick: int = -1) -> int | None:
        for sp in phase_spans:
            if sp["phase"] == ph and sp["start_tick"] > after_tick:
                return sp["start_tick"]
        return None

    # First grasp & first lift from physical.json["attempts"] (station A)
    attempts = phys.get("attempts") or []
    a_atts = [a for a in attempts if a.get("station") == "A"]
    first_grasp_ms = None
    first_lift_ms = None
    for a in a_atts:
        if first_grasp_ms is None and a.get("dual_step") is not None:
            first_grasp_ms = (int(a["dual_step"]) - origin) * 2
        if first_lift_ms is None and a.get("lift_step") is not None:
            first_lift_ms = (int(a["lift_step"]) - origin) * 2

    first_pp_tk = first_phase_tick("PRE_PLACE")
    first_place_enter_ms = first_pp_tk * 10 if first_pp_tk is not None else None

    b_rels = [rel for rel in (phys.get("releases") or []) if rel.get("release_b_eligible")]
    first_open_ms = (
        (int(b_rels[0]["open_step"]) - origin) * 2
        if b_rels and b_rels[0].get("open_step") is not None
        else None
    )
    rel_b_trig = phys.get("release_b_trigger_step")
    disturbance_ms = (int(rel_b_trig) - origin) * 2 if rel_b_trig is not None else None
    if disturbance_ms is None:
        for rel in b_rels:
            if rel.get("wrench_step") is not None:
                disturbance_ms = (int(rel["wrench_step"]) - origin) * 2
                break

    m_exit_raw = lrow.get("measured_exit_ms", "")
    measured_exit_ms = float(m_exit_raw) if m_exit_raw not in ("", "NA", "None") else None
    tail_ok = int(at42)

    rec_starts = [sp for sp in phase_spans if sp["phase"] == "REGRASP_B_OPEN"]
    d3_b_decs = [d for d in decisions if d.get("stage") == "D3_recover_b"]

    def props_in(t0: int, t1: int) -> list[dict[str, Any]]:
        return [p for p in props if t0 <= int(p["tick"]) <= t1]

    def goal_xy_at(tk: int) -> tuple[float, float]:
        g = [0.425, 1.12]
        for p in props:
            if int(p["tick"]) <= tk:
                pxy = (p.get("proposal") or {}).get("goal_xy")
                if pxy and len(pxy) >= 2:
                    g = [float(pxy[0]), float(pxy[1])]
        return (g[0], g[1])

    w_events = [s for s in shadow if s.get("kind") == "waypoint_handoff"]
    nose_events = [s for s in shadow if s.get("kind") in ("r42b_dock_guard", "r42b_nose_backoff")]
    pd_events = [s for s in shadow if s.get("kind") == "grasp_verify"]

    rows_out: list[dict[str, Any]] = []
    n_b_rec = max(len(rec_starts), len(d3_b_decs))

    if n_b_rec == 0:
        ep_specs: list[tuple[int, int | None, int | None]] = [(0, None, None)]
    else:
        ep_specs = []
        anchors = (
            [int(d["tick"]) for d in d3_b_decs]
            if d3_b_decs
            else [sp["start_tick"] for sp in rec_starts]
        )
        for i, a_tk in enumerate(anchors):
            next_tk = anchors[i + 1] - 1 if i + 1 < len(anchors) else min(max_tick, LIMIT_TICKS)
            ep_specs.append((i + 1, a_tk, next_tk))

    diag_ep_list: list[dict[str, Any]] = []

    for rec_idx, ep_start_tk, ep_end_tk in ep_specs:
        if rec_idx == 0:
            if at42 == 1:
                term_cat = "delivered_no_b_recovery"
            elif abort_reason:
                term_cat = f"aborted_no_b_recovery:{abort_reason}"
            else:
                term_cat = f"failed_no_b_recovery:{final_phase}"
            last_rel = b_rels[-1] if b_rels else {}
            last_open_ms = (
                (int(last_rel["open_step"]) - origin) * 2
                if last_rel.get("open_step") is not None
                else None
            )
            last_det_ms = (
                (int(last_rel["pad_loss_step"]) - origin) * 2
                if last_rel.get("pad_loss_step") is not None
                else None
            )
            rows_out.append(
                {
                    "split": split,
                    "source_sha": source_sha,
                    "stage": stage,
                    "block_id": bid,
                    "arm": arm,
                    "run_id": rid,
                    "template": template,
                    "delay_ms": delay_ms,
                    "relative_rl_phase": rel_phase,
                    "recovery_idx": 0,
                    "total_b_recoveries": 0,
                    "vision_exact": int(vis_exact),
                    "first_grasp_ms": _fmt(first_grasp_ms),
                    "first_lift_ms": _fmt(first_lift_ms),
                    "first_place_enter_ms": _fmt(first_place_enter_ms),
                    "first_open_ms": _fmt(first_open_ms),
                    "disturbance_ms": _fmt(disturbance_ms),
                    "recover_b_decide_ms": "NA",
                    "pre_regrasp_repo_ms": "NA",
                    "b_close_enter_ms": "NA",
                    "b_close_accept_ms": "NA",
                    "true_relift_ms": "NA",
                    "vis_relift_obs_ms": "NA",
                    "relift_enter_ms": "NA",
                    "relift_cmd_count": 0,
                    "relift_last_cmd_complete_ms": "NA",
                    "check_align_enter_ms": "NA",
                    "post_relift_reposition_count": 0,
                    "post_relift_repo_walk_ms": 0,
                    "post_relift_check_align_wait_ms": "NA",
                    "check_align_dx_b_mm": "NA",
                    "check_align_dy_b_mm": "NA",
                    "check_align_body_box": "NA",
                    "same_tick_ca_to_pp": 0,
                    "ca_to_pp_tick": "NA",
                    "ca_to_pp_pkt_op": "NA",
                    "ca_to_pp_pkt_state": "NA",
                    "ca_to_pp_pkt_accepted": "NA",
                    "ca_to_pp_tcp_z_mm": "NA",
                    "ca_to_pp_xy_err_mm": "NA",
                    "ca_to_pp_w_geom_ok": 0,
                    "pre_place_enter_ms": "NA",
                    "pre_place_cmd_sent": 0,
                    "pre_place_cmd_accepted": 0,
                    "pre_place_cmd_withdrawn": 0,
                    "pre_place_dur_ms": "NA",
                    "had_w_handoff_post_relift": 0,
                    "w_handoff_tick": "NA",
                    "w_handoff_phase": "NA",
                    "dp_enter_ms": "NA",
                    "dp_first_accept_ms": "NA",
                    "dp_first_complete_ms": "NA",
                    "dp_strict_completed_down": 0,
                    "dp_strict_completed_xy": 0,
                    "dp_old_a1_completed_down": 0,
                    "dp_propose_to_write_ms_sum": 0,
                    "dp_accept_to_active_ms_sum": 0,
                    "dp_busy_to_idle_ms_sum": 0,
                    "dp_idle_wait_ms_sum": 0,
                    "dp_obs_dur_ms": "NA",
                    "dp_right_censored": 0,
                    "last_open_accept_ms": _fmt(last_open_ms),
                    "last_detach_ms": _fmt(last_det_ms),
                    "tail_ok": tail_ok,
                    "measured_exit_ms": _fmt(measured_exit_ms),
                    "at42": at42,
                    "J": J,
                    "final_phase": final_phase,
                    "abort_reason": abort_reason,
                    "terminal_category": term_cat,
                    "rem_after_true_relift_ms": "NA",
                    "earliest_actionable_stage": "no_b_recovery",
                }
            )
            continue

        assert ep_start_tk is not None and ep_end_tk is not None
        ep_spans = [
            sp
            for sp in phase_spans
            if sp["start_tick"] >= ep_start_tk and sp["start_tick"] <= ep_end_tk
        ]

        def ep_first(
            ph: str,
            after_tk: int = -1,
            spans: list[dict[str, Any]] = ep_spans,
        ) -> dict[str, Any] | None:
            for sp in spans:
                if sp["phase"] == ph and sp["start_tick"] > after_tk:
                    return sp
            return None

        sp_open = ep_first("REGRASP_B_OPEN")
        pre_repo_ms = 0
        if sp_open is not None:
            for sp in ep_spans:
                if sp["phase"] == "WALK_EXEC" and sp["start_tick"] < sp_open["start_tick"]:
                    pre_repo_ms += (sp["end_tick"] - sp["start_tick"]) * 10

        sp_close = ep_first("REGRASP_B_CLOSE")
        sp_lift = ep_first("REGRASP_B_LIFT")
        b_close_enter_ms = sp_close["start_tick"] * 10 if sp_close else None

        b_close_accept_ms = None
        b_close_accept_step = None
        if sp_close:
            for p in props_in(sp_close["start_tick"], sp_close["end_tick"]):
                pkt = p.get("packet")
                if pkt and int(round(float(pkt[0]))) == 3 and float(pkt[7]) < 0.01:
                    cid = int(round(float(pkt[1])))
                    ev = ev_by_cid.get(cid)
                    if ev:
                        b_close_accept_step = int(ev["step"])
                        b_close_accept_ms = (b_close_accept_step - origin) * 2
                        break

        # True physical re-lift anchor: first 500 Hz step after close with pad==3, sup==0, obj_z>=0.580
        true_relift_step = None
        true_relift_ms = None
        scan_k0 = (
            b_close_accept_step
            if b_close_accept_step is not None
            else (origin + sp_lift["start_tick"] * 5 if sp_lift else None)
        )
        if scan_k0 is not None:
            scan_k1 = min(k_limit, origin + ep_end_tk * 5)
            seg = st[scan_k0 : scan_k1 + 1]
            if len(seg) > 0:
                pads = np.rint(seg[:, 59]).astype(int)
                sups = np.rint(seg[:, 61]).astype(int)
                obj_z = seg[:, 51]
                mask = (pads == 3) & (sups == 0) & (obj_z >= 0.580)
                hits = np.flatnonzero(mask)
                if len(hits) > 0:
                    true_relift_step = int(scan_k0 + int(hits[0]))
                    true_relift_ms = (true_relift_step - origin) * 2

        vis_relift_obs_ms = None
        if sp_lift is not None:
            for tk in all_ticks:
                if tk < sp_lift["start_tick"]:
                    continue
                if tk > ep_end_tk:
                    break
                r = frames[tk].row
                if r is None:
                    continue
                if int(round(r[36])) == 3 and int(round(r[37])) == 0 and float(r[32]) >= 0.580:
                    vis_relift_obs_ms = tk * 10
                    break

        relift_enter_ms = sp_lift["start_tick"] * 10 if sp_lift else None
        relift_cmds: list[dict[str, Any]] = []
        last_relift_comp_ms = None
        if sp_lift:
            for p in props_in(sp_lift["start_tick"], sp_lift["end_tick"]):
                pkt = p.get("packet")
                if not pkt or int(round(float(pkt[0]))) != 1:
                    continue
                if p.get("state") != "sent":
                    continue
                cid = int(round(float(pkt[1])))
                ev = ev_by_cid.get(cid)
                if not ev:
                    continue
                ev_sent = sent_map.get(str(cid)) or {}
                w_tk = int(ev_sent.get("latest_tick", p["tick"]))
                send_ns = int(ev_sent.get("send_ns", 0))
                ep_num = int(round(float(pkt[2])))
                act = _find_strict_active_and_complete(
                    frames, all_ticks, cid, w_tk, send_ns, ep_num, sp_lift["end_tick"]
                )
                relift_cmds.append(
                    {
                        "cid": cid,
                        "propose_tick": int(p["tick"]),
                        "write_tick": w_tk,
                        "accept_ms": (int(ev["step"]) - origin) * 2,
                        "dz_mm": round(float(pkt[5]) * 1000.0, 2),
                        "dur_s": round(float(pkt[6]), 3),
                        **act,
                    }
                )
                if act["completed_tick"] is not None:
                    last_relift_comp_ms = act["completed_tick"] * 10

        ca_spans = [
            sp
            for sp in ep_spans
            if sp["phase"] == "CHECK_ALIGN_B"
            and (sp_lift is None or sp["start_tick"] >= sp_lift["end_tick"])
        ]
        sp_ca_first = ca_spans[0] if ca_spans else None
        sp_ca_last = ca_spans[-1] if ca_spans else None
        ca_enter_ms = sp_ca_first["start_tick"] * 10 if sp_ca_first else None

        sp_pp = ep_first(
            "PRE_PLACE", after_tk=sp_lift["start_tick"] if sp_lift else ep_start_tk - 1
        )
        post_repo_spans = []
        if sp_ca_first is not None:
            pp_bound = sp_pp["start_tick"] if sp_pp else ep_end_tk
            post_repo_spans = [
                sp
                for sp in ep_spans
                if sp["phase"] == "WALK_EXEC"
                and sp_ca_first["start_tick"] <= sp["start_tick"] <= pp_bound
            ]
        post_repo_count = len(post_repo_spans)
        post_repo_walk_ms = sum((sp["end_tick"] - sp["start_tick"]) * 10 for sp in post_repo_spans)

        ca_dx_b_mm = None
        ca_dy_b_mm = None
        ca_body_box = "NA"
        if sp_ca_first is not None and sp_ca_first["start_tick"] in raw_map:
            rr = raw_map[sp_ca_first["start_tick"]]
            gxy = goal_xy_at(sp_ca_first["start_tick"])
            dx_b, dy_b = _body_rel_xy((rr[15], rr[16]), float(rr[42]), gxy)
            ca_dx_b_mm = dx_b * 1000.0
            ca_dy_b_mm = dy_b * 1000.0
            if abs(dy_b) <= 0.095 and 0.375 <= dx_b <= 0.445:
                ca_body_box = "B_safe_box"
            elif abs(dy_b) <= 0.165 and 0.360 <= dx_b <= 0.460:
                ca_body_box = "H_borderline_arm"
            else:
                ca_body_box = "outside_arm_reach"

        ca_wait_ms = None
        if sp_ca_first is not None:
            end_ca = sp_pp["start_tick"] if sp_pp else ep_end_tk
            ca_wait_ms = max(0, (end_ca - sp_ca_first["start_tick"]) * 10 - post_repo_walk_ms)

        # CHECK_ALIGN_B -> PRE_PLACE same-tick fall-through check!
        same_tick_ca_to_pp = 0
        ca_to_pp_tick = None
        ca_to_pp_pkt_op = "NA"
        ca_to_pp_pkt_state = "NA"
        ca_to_pp_pkt_accepted = "NA"
        ca_to_pp_tcp_z_mm = None
        ca_to_pp_xy_err_mm = None
        ca_to_pp_w_geom_ok = 0

        if (
            sp_ca_last is not None
            and sp_pp is not None
            and sp_ca_last["end_tick"] == sp_pp["start_tick"]
        ):
            t_tr = sp_pp["start_tick"]
            ca_to_pp_tick = t_tr
            p_at = [p for p in props if int(p["tick"]) == t_tr]
            if p_at:
                p0 = p_at[0]
                pkt = p0.get("packet")
                op_code = int(round(float(pkt[0]))) if pkt else 0
                ca_to_pp_pkt_op = str(op_code)
                ca_to_pp_pkt_state = str(p0.get("state", "NA"))
                if op_code == 1:
                    same_tick_ca_to_pp = 1
                    cid = int(round(float(pkt[1])))
                    ca_to_pp_pkt_accepted = "1" if cid in ev_by_cid else "0"
            if t_tr in frames and frames[t_tr].row is not None:
                vr = frames[t_tr].row
                gxy = goal_xy_at(t_tr)
                ok_w, _ = grasp_verify.should_handoff_waypoint(
                    "PRE_PLACE", (vr[8], vr[9], vr[10]), gxy
                )
                ca_to_pp_tcp_z_mm = float(vr[10]) * 1000.0
                ca_to_pp_xy_err_mm = (
                    math.hypot(float(vr[8]) - gxy[0], float(vr[9]) - gxy[1]) * 1000.0
                )
                ca_to_pp_w_geom_ok = int(ok_w)

        pp_enter_ms = sp_pp["start_tick"] * 10 if sp_pp else None
        pp_dur_ms = (sp_pp["end_tick"] - sp_pp["start_tick"]) * 10 if sp_pp else None
        pp_sent = 0
        pp_acc = 0
        pp_wd = 0
        if sp_pp:
            for p in props_in(sp_pp["start_tick"], sp_pp["end_tick"]):
                pkt = p.get("packet")
                if not pkt or int(round(float(pkt[0]))) != 1:
                    continue
                if p.get("state") == "sent":
                    pp_sent += 1
                    if int(round(float(pkt[1]))) in ev_by_cid:
                        pp_acc += 1
                elif p.get("state") == "withdrawn":
                    pp_wd += 1

        w_post = [
            w
            for w in w_events
            if w.get("phase") == "PRE_PLACE"
            and sp_pp is not None
            and sp_pp["start_tick"] <= int(w["tick"]) <= sp_pp["end_tick"]
        ]
        had_w_post = 1 if w_post else 0
        w_tk = int(w_post[0]["tick"]) if w_post else None
        w_ph = str(w_post[0]["phase"]) if w_post else "NA"

        sp_dp = ep_first(
            "DESCEND_PLACE", after_tk=sp_lift["start_tick"] if sp_lift else ep_start_tk - 1
        )
        dp_enter_ms = sp_dp["start_tick"] * 10 if sp_dp else None
        dp_first_acc_ms = None
        dp_first_comp_ms = None
        dp_strict_down = 0
        dp_strict_xy = 0
        dp_old_down = 0
        dp_p2w_sum = 0
        dp_a2act_sum = 0
        dp_b2i_sum = 0
        dp_idle_sum = 0
        dp_obs_dur_ms = None
        dp_right_censored = 0

        if sp_dp is not None:
            cutoff_tk = min(sp_dp["end_tick"], LIMIT_TICKS)
            dp_obs_dur_ms = (cutoff_tk - sp_dp["start_tick"]) * 10
            dp_is_last = sp_dp["idx"] == len(phase_spans) - 1
            dp_right_censored = 1 if (dp_is_last and final_phase == "DESCEND_PLACE") else 0

            prev_comp_tk = sp_dp["start_tick"]
            for p in props_in(sp_dp["start_tick"], cutoff_tk):
                pkt = p.get("packet")
                if not pkt or int(round(float(pkt[0]))) != 1:
                    continue
                if p.get("state") != "sent":
                    continue
                cid = int(round(float(pkt[1])))
                ev = ev_by_cid.get(cid)
                if not ev:
                    continue
                dz_m = float(pkt[5])
                prop_tk = int(p["tick"])
                ev_sent = sent_map.get(str(cid)) or {}
                w_tk_p = int(ev_sent.get("latest_tick", prop_tk))
                send_ns = int(ev_sent.get("send_ns", 0))
                ep_num = int(round(float(pkt[2])))
                acc_ms = (int(ev["step"]) - origin) * 2

                st_act = _find_strict_active_and_complete(
                    frames, all_ticks, cid, w_tk_p, send_ns, ep_num, cutoff_tk
                )
                old_act = _find_strict_active_and_complete(
                    frames, all_ticks, cid, w_tk_p, send_ns, ep_num, cutoff_tk + 5
                )

                dp_p2w_sum += max(0, (w_tk_p - prop_tk) * 10)
                if st_act["active_tick"] is not None:
                    dp_a2act_sum += max(0, st_act["active_tick"] * 10 - acc_ms)
                if st_act["active_tick"] is not None and st_act["completed_tick"] is not None:
                    dp_b2i_sum += max(0, (st_act["completed_tick"] - st_act["active_tick"]) * 10)
                dp_idle_sum += max(0, (prop_tk - prev_comp_tk) * 10)
                if st_act["completed_tick"] is not None:
                    prev_comp_tk = st_act["completed_tick"]

                if dz_m < -1e-6:
                    if dp_first_acc_ms is None:
                        dp_first_acc_ms = acc_ms
                    if dp_first_comp_ms is None and st_act["completed_tick"] is not None:
                        dp_first_comp_ms = st_act["completed_tick"] * 10
                    if st_act["completed_tick"] is not None:
                        dp_strict_down += 1
                    if old_act["completed_tick"] is not None:
                        dp_old_down += 1
                else:
                    if st_act["completed_tick"] is not None:
                        dp_strict_xy += 1

        ep_open_ms = None
        ep_det_ms = None
        ep_rel_list = [
            rel
            for rel in b_rels
            if rel.get("open_step") is not None
            and ep_start_tk * 5 <= (int(rel["open_step"]) - origin) <= ep_end_tk * 5
        ]
        if ep_rel_list:
            er = ep_rel_list[-1]
            ep_open_ms = (int(er["open_step"]) - origin) * 2
            if er.get("pad_loss_step") is not None:
                ep_det_ms = (int(er["pad_loss_step"]) - origin) * 2

        if at42 == 1:
            term_cat = "delivered_at42"
        elif abort_reason:
            term_cat = f"aborted:{abort_reason}"
        elif true_relift_ms is None:
            term_cat = f"no_true_relift:{final_phase}"
        elif final_phase == "PRE_PLACE":
            term_cat = "timeout_in_pre_place"
        elif final_phase == "DESCEND_PLACE":
            term_cat = f"timeout_in_descend_place_down{dp_strict_down}"
        elif final_phase in ("RELEASE", "RETRACT", "VERIFY_TERMINAL"):
            term_cat = f"timeout_after_open:{final_phase}"
        else:
            term_cat = f"other_fail:{final_phase}"

        rem_after_relift_ms = (42000 - true_relift_ms) if true_relift_ms is not None else None

        if at42 == 1:
            earliest_stage = "delivered"
        elif true_relift_ms is None:
            earliest_stage = "unreachable_before_relift"
        elif abort_reason:
            earliest_stage = "aborted_before_finish"
        elif len(relift_cmds) >= 2 and (
            last_relift_comp_ms is not None and last_relift_comp_ms - true_relift_ms >= 300
        ):
            earliest_stage = "post_true_relift_extra_lift_polish"
        elif post_repo_count >= 1:
            earliest_stage = "post_relift_base_reposition"
        elif same_tick_ca_to_pp == 1 and ca_to_pp_w_geom_ok == 1:
            earliest_stage = "check_align_b_same_tick_w_entry"
        elif pp_acc >= 1:
            earliest_stage = "pre_place_moves"
        elif dp_enter_ms is not None:
            earliest_stage = "descend_place_or_late_release"
        else:
            earliest_stage = "late_after_relift"

        row_dict = {
            "split": split,
            "source_sha": source_sha,
            "stage": stage,
            "block_id": bid,
            "arm": arm,
            "run_id": rid,
            "template": template,
            "delay_ms": delay_ms,
            "relative_rl_phase": rel_phase,
            "recovery_idx": rec_idx,
            "total_b_recoveries": n_b_rec,
            "vision_exact": int(vis_exact),
            "first_grasp_ms": _fmt(first_grasp_ms),
            "first_lift_ms": _fmt(first_lift_ms),
            "first_place_enter_ms": _fmt(first_place_enter_ms),
            "first_open_ms": _fmt(first_open_ms),
            "disturbance_ms": _fmt(disturbance_ms),
            "recover_b_decide_ms": _fmt(ep_start_tk * 10),
            "pre_regrasp_repo_ms": _fmt(pre_repo_ms),
            "b_close_enter_ms": _fmt(b_close_enter_ms),
            "b_close_accept_ms": _fmt(b_close_accept_ms),
            "true_relift_ms": _fmt(true_relift_ms),
            "vis_relift_obs_ms": _fmt(vis_relift_obs_ms),
            "relift_enter_ms": _fmt(relift_enter_ms),
            "relift_cmd_count": len(relift_cmds),
            "relift_last_cmd_complete_ms": _fmt(last_relift_comp_ms),
            "check_align_enter_ms": _fmt(ca_enter_ms),
            "post_relift_reposition_count": post_repo_count,
            "post_relift_repo_walk_ms": post_repo_walk_ms,
            "post_relift_check_align_wait_ms": _fmt(ca_wait_ms),
            "check_align_dx_b_mm": _fmt(ca_dx_b_mm),
            "check_align_dy_b_mm": _fmt(ca_dy_b_mm),
            "check_align_body_box": ca_body_box,
            "same_tick_ca_to_pp": same_tick_ca_to_pp,
            "ca_to_pp_tick": _fmt(ca_to_pp_tick),
            "ca_to_pp_pkt_op": ca_to_pp_pkt_op,
            "ca_to_pp_pkt_state": ca_to_pp_pkt_state,
            "ca_to_pp_pkt_accepted": ca_to_pp_pkt_accepted,
            "ca_to_pp_tcp_z_mm": _fmt(ca_to_pp_tcp_z_mm),
            "ca_to_pp_xy_err_mm": _fmt(ca_to_pp_xy_err_mm),
            "ca_to_pp_w_geom_ok": ca_to_pp_w_geom_ok,
            "pre_place_enter_ms": _fmt(pp_enter_ms),
            "pre_place_cmd_sent": pp_sent,
            "pre_place_cmd_accepted": pp_acc,
            "pre_place_cmd_withdrawn": pp_wd,
            "pre_place_dur_ms": _fmt(pp_dur_ms),
            "had_w_handoff_post_relift": had_w_post,
            "w_handoff_tick": _fmt(w_tk),
            "w_handoff_phase": w_ph,
            "dp_enter_ms": _fmt(dp_enter_ms),
            "dp_first_accept_ms": _fmt(dp_first_acc_ms),
            "dp_first_complete_ms": _fmt(dp_first_comp_ms),
            "dp_strict_completed_down": dp_strict_down,
            "dp_strict_completed_xy": dp_strict_xy,
            "dp_old_a1_completed_down": dp_old_down,
            "dp_propose_to_write_ms_sum": dp_p2w_sum,
            "dp_accept_to_active_ms_sum": dp_a2act_sum,
            "dp_busy_to_idle_ms_sum": dp_b2i_sum,
            "dp_idle_wait_ms_sum": dp_idle_sum,
            "dp_obs_dur_ms": _fmt(dp_obs_dur_ms),
            "dp_right_censored": dp_right_censored,
            "last_open_accept_ms": _fmt(ep_open_ms),
            "last_detach_ms": _fmt(ep_det_ms),
            "tail_ok": tail_ok,
            "measured_exit_ms": _fmt(measured_exit_ms),
            "at42": at42,
            "J": J,
            "final_phase": final_phase,
            "abort_reason": abort_reason,
            "terminal_category": term_cat,
            "rem_after_true_relift_ms": _fmt(rem_after_relift_ms),
            "earliest_actionable_stage": earliest_stage,
        }
        rows_out.append(row_dict)
        diag_ep_list.append(
            {
                "block_id": bid,
                "rec_idx": rec_idx,
                "relift_cmds": relift_cmds,
                "nose_events_after_relift": [
                    e
                    for e in nose_events
                    if sp_lift and int(e.get("tick", -1)) >= sp_lift["start_tick"]
                ],
                "pd_events_after_relift": [
                    e
                    for e in pd_events
                    if sp_lift and int(e.get("tick", -1)) >= sp_lift["start_tick"]
                ],
            }
        )

    return rows_out, {"block_id": bid, "vision_exact": vis_exact, "episodes": diag_ep_list}


def _build_loss_budget(timeline_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _num(r: dict[str, Any], key: str) -> float | None:
        v = r[key]
        return None if v in ("NA", "", None) else float(v)

    def _summarize(
        group_kind: str, group_val: str, split: str, subset: list[dict[str, Any]]
    ) -> dict[str, Any]:
        n = len(subset)
        n_at42 = sum(int(r["at42"]) for r in subset)
        n_j = sum(int(r["J"]) for r in subset)
        n_fail = n - n_at42

        d_close_to_true = []
        d_true_to_ca = []
        d_ca_to_pp = []
        d_pp_to_dp = []
        d_dp_to_open = []
        d_true_to_open = []
        d_relift_cmds = []
        d_pp_acc = []

        for r in subset:
            tc = _num(r, "b_close_accept_ms")
            tr = _num(r, "true_relift_ms")
            tca = _num(r, "check_align_enter_ms")
            tpp = _num(r, "pre_place_enter_ms")
            tdp = _num(r, "dp_enter_ms")
            top = _num(r, "last_open_accept_ms")
            if tc is not None and tr is not None:
                d_close_to_true.append(tr - tc)
            if tr is not None and tca is not None:
                d_true_to_ca.append(tca - tr)
            if tca is not None and tpp is not None:
                d_ca_to_pp.append(tpp - tca)
            if tpp is not None and tdp is not None:
                d_pp_to_dp.append(tdp - tpp)
            if tdp is not None and top is not None:
                d_dp_to_open.append(top - tdp)
            if tr is not None and top is not None:
                d_true_to_open.append(top - tr)
            d_relift_cmds.append(float(r["relift_cmd_count"]))
            d_pp_acc.append(float(r["pre_place_cmd_accepted"]))

        m1, q1a, q1b = _med_iqr(d_close_to_true)
        m2, q2a, q2b = _med_iqr(d_true_to_ca)
        m3, q3a, q3b = _med_iqr(d_ca_to_pp)
        m4, q4a, q4b = _med_iqr(d_pp_to_dp)
        m5, q5a, q5b = _med_iqr(d_dp_to_open)
        m6, q6a, q6b = _med_iqr(d_true_to_open)
        return {
            "split": split,
            "group_kind": group_kind,
            "group_value": group_val,
            "n_episodes": n,
            "at42_pass": n_at42,
            "at42_fail": n_fail,
            "J_pass": n_j,
            "close_to_true_relift_med_ms": m1,
            "close_to_true_relift_iqr_ms": f"{q1a}..{q1b}" if m1 != "NA" else "NA",
            "true_relift_to_check_align_med_ms": m2,
            "true_relift_to_check_align_iqr_ms": f"{q2a}..{q2b}" if m2 != "NA" else "NA",
            "check_align_to_pre_place_med_ms": m3,
            "check_align_to_pre_place_iqr_ms": f"{q3a}..{q3b}" if m3 != "NA" else "NA",
            "pre_place_to_dp_med_ms": m4,
            "pre_place_to_dp_iqr_ms": f"{q4a}..{q4b}" if m4 != "NA" else "NA",
            "dp_to_open_med_ms": m5,
            "dp_to_open_iqr_ms": f"{q5a}..{q5b}" if m5 != "NA" else "NA",
            "true_relift_to_open_med_ms": m6,
            "true_relift_to_open_iqr_ms": f"{q6a}..{q6b}" if m6 != "NA" else "NA",
            "mean_relift_cmds": round(sum(d_relift_cmds) / n, 2) if n else 0.0,
            "mean_pre_place_acc_cmds": round(sum(d_pp_acc) / n, 2) if n else 0.0,
            "same_tick_ca_to_pp_count": sum(int(r["same_tick_ca_to_pp"]) for r in subset),
            "ca_to_pp_w_geom_ok_count": sum(int(r["ca_to_pp_w_geom_ok"]) for r in subset),
            "had_w_handoff_count": sum(int(r["had_w_handoff_post_relift"]) for r in subset),
        }

    out: list[dict[str, Any]] = []
    for split in ("dev_r44_g2", "retro_r45_m", "retro_r45_t"):
        relifted = [r for r in timeline_rows if r["split"] == split and r["true_relift_ms"] != "NA"]
        if not relifted:
            continue
        out.append(_summarize("all_relifted", "all", split, relifted))
        out.append(
            _summarize("outcome", "at42=1", split, [r for r in relifted if int(r["at42"]) == 1])
        )
        out.append(
            _summarize("outcome", "at42=0", split, [r for r in relifted if int(r["at42"]) == 0])
        )

        rem_bins = [
            ("rem_gt_8s (relift<34s)", lambda x: x > 8000.0),
            ("rem_5_to_8s (34<=relift<37s)", lambda x: 5000.0 < x <= 8000.0),
            ("rem_le_5s_posthoc (relift>=37s)", lambda x: x <= 5000.0),
        ]
        for lbl, fn in rem_bins:
            sub = [r for r in relifted if fn(float(r["rem_after_true_relift_ms"]))]
            if sub:
                out.append(_summarize("rem_time_posthoc", lbl, split, sub))

        for repo_lbl, fn in [
            ("repo=0", lambda r: int(r["post_relift_reposition_count"]) == 0),
            ("repo>=1", lambda r: int(r["post_relift_reposition_count"]) >= 1),
        ]:
            sub = [r for r in relifted if fn(r)]
            if sub:
                out.append(_summarize("post_relift_reposition", repo_lbl, split, sub))

        for box in ("B_safe_box", "H_borderline_arm", "outside_arm_reach"):
            sub = [r for r in relifted if r["check_align_body_box"] == box]
            if sub:
                out.append(_summarize("body_offset", box, split, sub))

        for w_lbl, wv in [("W_handoff=1", 1), ("W_handoff=0", 0)]:
            sub = [r for r in relifted if int(r["had_w_handoff_post_relift"]) == wv]
            if sub:
                out.append(_summarize("existing_W_handoff", w_lbl, split, sub))

        for d_ms in (0, 40):
            sub = [r for r in relifted if int(r["delay_ms"]) == d_ms]
            if sub:
                out.append(_summarize("delay_ms", f"delay={d_ms}ms", split, sub))

    return out


def run_a61(exp_root: Path, repo_root: Path, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    all_rows: list[dict[str, Any]] = []
    all_diags: dict[str, Any] = {}
    vis_exact_by_split: Counter[str] = Counter()

    for split, sha, stage, raw_sub, ledger_rel in SPLITS:
        lrows = [r for r in _read_csv(repo_root / ledger_rel) if r["arm"] == "V"]
        raw_dir = exp_root / raw_sub
        for lr in lrows:
            ep_rows, diag = _extract_source(split, sha, stage, raw_dir, lr)
            all_rows.extend(ep_rows)
            all_diags[f"{split}:{lr['block_id']}"] = diag
            if diag["vision_exact"]:
                vis_exact_by_split[split] += 1

    tl_cols = list(all_rows[0].keys())
    with (out_dir / "b_timeline.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=tl_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(all_rows)

    lb_rows = _build_loss_budget(all_rows)
    lb_cols = list(lb_rows[0].keys())
    with (out_dir / "loss_budget.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=lb_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(lb_rows)

    g2_032_audit = audit_g2_032_tick_2917(exp_root, repo_root)

    summary: dict[str, Any] = {
        "schema": "rua.r46a_relift.a61_summary.v1",
        "total_timeline_rows": len(all_rows),
        "unique_v_sources": len({r["run_id"] for r in all_rows}),
        "vision_exact_by_split": dict(vis_exact_by_split),
        "g2_032_tick_2917_audit": g2_032_audit,
        "by_split": {},
    }

    for split in ("dev_r44_g2", "retro_r45_m", "retro_r45_t"):
        srows = [r for r in all_rows if r["split"] == split]
        relifted = [r for r in srows if r["true_relift_ms"] != "NA"]
        rel_fail = [r for r in relifted if int(r["at42"]) == 0]
        no_open_after_relift = [r for r in relifted if r["last_open_accept_ms"] == "NA"]
        ge37 = [r for r in relifted if float(r["true_relift_ms"]) >= 37000.0]
        old_vs_strict_diff = [
            {
                "block_id": r["block_id"],
                "final_phase": r["final_phase"],
                "strict_down": int(r["dp_strict_completed_down"]),
                "old_a1_down": int(r["dp_old_a1_completed_down"]),
            }
            for r in relifted
            if int(r["dp_strict_completed_down"]) != int(r["dp_old_a1_completed_down"])
        ]
        summary["by_split"][split] = {
            "n_sources": len({r["run_id"] for r in srows}),
            "n_relifted_episodes": len(relifted),
            "relifted_at42_pass": sum(int(r["at42"]) for r in relifted),
            "relifted_at42_fail": len(rel_fail),
            "relifted_J_pass": sum(int(r["J"]) for r in relifted),
            "relifted_no_last_open": len(no_open_after_relift),
            "relifted_no_last_open_terms": dict(
                Counter(r["terminal_category"] for r in no_open_after_relift)
            ),
            "first_relift_ge_37s_posthoc": {
                "n": len(ge37),
                "at42": sum(int(r["at42"]) for r in ge37),
                "J": sum(int(r["J"]) for r in ge37),
            },
            "same_tick_ca_to_pp_total": sum(int(r["same_tick_ca_to_pp"]) for r in relifted),
            "same_tick_ca_to_pp_w_geom_ok": sum(
                1
                for r in relifted
                if int(r["same_tick_ca_to_pp"]) == 1 and int(r["ca_to_pp_w_geom_ok"]) == 1
            ),
            "same_tick_ca_to_pp_w_geom_ok_fail": sum(
                1
                for r in relifted
                if int(r["same_tick_ca_to_pp"]) == 1
                and int(r["ca_to_pp_w_geom_ok"]) == 1
                and int(r["at42"]) == 0
            ),
            "earliest_actionable_on_relift_fail": dict(
                Counter(r["earliest_actionable_stage"] for r in rel_fail)
            ),
            "strict_vs_old_a1_down_diffs": old_vs_strict_diff,
        }

    (out_dir / "a61_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    repo = Path(__file__).resolve().parents[2]
    out = repo / "reports/r46a_relift"
    res = run_a61(exp, repo, out)
    print(json.dumps(res, indent=2))
