"""A1 read-only extraction of B-table placement timelines, stall/recontact anatomy,
R45 errata reconciliation, 18 near-target M failures, 10 M-V midgap landing locations,
and Stage D right-censored fixed-window diagnostics.

Strictly read-only over sealed archives; ZERO new physics; ZERO private paths in outputs.
"""

from __future__ import annotations

import csv
import json
import math
import struct
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from research.r36b.vision import VisionStream

FEED_BIN_FMT = struct.Struct("<52dQ")
FEED_BIN_SIZE = FEED_BIN_FMT.size
LIMIT_STEPS = 21000  # 42.0 s at 500 Hz
PLACE_Z_M = 0.530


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
) -> tuple[dict[int, Any], bool]:
    """Reconstruct exact online VisionFrame stream from feed.bin + record['vision']."""
    raw_feeds = _read_feed(run_dir / "feed.bin")
    vis_audit = rec.get("vision") or []
    sensor = VisionStream(vision_seed)
    frames: dict[int, Any] = {}
    exact_ok = len(raw_feeds) == len(vis_audit)
    for idx, (row, arrival_ns) in enumerate(raw_feeds):
        obs = vis_audit[idx] if idx < len(vis_audit) else None
        vis_ns = obs.get("visible_ns") if isinstance(obs, dict) else None
        vf = sensor.push(row, arrival_ns, vis_ns)
        if obs is not None and vf.audit().get("row_sha256") != obs.get("row_sha256"):
            exact_ok = False
        if not vf.protected:
            frames[vf.tick] = vf
    return frames, exact_ok


def _gt_contact_class(
    st: np.ndarray, k_step: int, origin: int
) -> tuple[str, int, int, float, float, float]:
    """Classify ground-truth cube contact state at physics step `k_step` (strictly score-only)."""
    k = max(0, min(len(st) - 1, k_step))
    sup = int(round(float(st[k, 61])))
    pad = int(round(float(st[k, 59])))
    obj_z_mm = float(st[k, 51]) * 1000.0
    spd_mm_s = float(np.linalg.norm(st[k, 56:59])) * 1000.0
    # Tilt from cube quaternion st[k, 52:56] (w, x, y, z) -> angle of local z from world z
    qw, qx, qy, qz = st[k, 52:56]
    r22 = max(-1.0, min(1.0, 1.0 - 2.0 * (qx * qx + qy * qy)))
    tilt_deg = math.degrees(math.acos(r22))

    # Check 100 ms (50 steps) lookback window for sustained Table-B contact
    k0 = max(origin, k - 49)
    sups_win = np.rint(st[k0 : k + 1, 61]).astype(int)
    pads_win = np.rint(st[k0 : k + 1, 59]).astype(int)
    if sup != 4:
        cls = "unsupported"
    elif pad == 0 and np.all(sups_win == 4) and np.all(pads_win == 0) and spd_mm_s < 5.0:
        cls = "detached_settled"
    elif len(sups_win) >= 25 and np.all(sups_win[-25:] == 4):
        cls = "sustained_contact"
    else:
        cls = "transient_contact"
    return cls, sup, pad, obj_z_mm, spd_mm_s, tilt_deg


def _analyze_v_source(
    split: str,
    source_sha: str,
    stage: str,
    exp_dir: Path,
    lrow: dict[str, str],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract source summary, placement attempts, and command/tick opportunities for one V run."""
    rid = lrow["run_id"]
    bid = lrow["block_id"]
    cdir = exp_dir / rid
    rec = _read_json(cdir / "record.json")
    phys = _read_json(cdir / "physical.json")
    origin = int(phys["origin_step"])
    vseed = int(lrow["vision_seed"])
    delay_ms = int(lrow.get("xr_added_ms") or lrow["delay_ms"])

    frames, vis_exact = _build_vision_frames(cdir, rec, vseed)
    st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
    evs = _read_csv(cdir / "events.csv")
    ev_by_cid = {int(e["id"]): e for e in evs if e.get("id") and e["id"].isdigit()}

    pol = rec.get("policy") or {}
    trace = pol.get("trace") or []
    proposals = rec.get("proposals") or []
    sent_map = rec.get("sent") or {}

    # Identify all DESCEND_PLACE episodes from trace
    dp_eps: list[tuple[int, int, str]] = []
    for i, (tk, ph) in enumerate(trace):
        if ph == "DESCEND_PLACE":
            t0 = int(tk)
            if i + 1 < len(trace):
                t1 = int(trace[i + 1][0])
                nxt = str(trace[i + 1][1])
            else:
                t1 = 4200
                nxt = "TRUNCATED_4200"
            dp_eps.append((t0, t1, nxt))

    # Also check REGRASP_B_DESCEND stall on the EXACT same V run_id!
    rg_entered = int(any(ph == "REGRASP_B_DESCEND" for _, ph in trace))
    rg_stalled = 0
    if rg_entered:
        rg_sent = [
            p
            for p in proposals
            if p.get("state") == "sent"
            and p.get("phase") == "REGRASP_B_DESCEND"
            and p.get("packet")
            and int(p["packet"][0]) == 1
            and float(p["packet"][5]) < 0.0
        ]
        if len(rg_sent) >= 3:
            ee_zs = [
                float(frames[int(p["tick"])].row[10]) * 1000.0
                for p in rg_sent
                if int(p["tick"]) in frames and frames[int(p["tick"])].row is not None
            ]
            drops = [ee_zs[j] - ee_zs[j + 1] for j in range(len(ee_zs) - 1)]
            if len(drops) >= 2 and min(drops[1:]) < 2.5:
                rg_stalled = 1

    # Helper to compute active_tick (first observable enactment) and completed_tick (active->idle)
    all_ticks_sorted = sorted(frames.keys())

    def find_active_and_complete(cid: int, write_tick: int, send_ns: int, epoch: int, t_end: int):
        active_tk = None
        active_z = None
        active_sim_s = None
        active_arr_ns = None
        comp_tk = None
        for tk in all_ticks_sorted:
            if tk <= write_tick:
                continue
            if tk > t_end + 5:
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
                    active_sim_s = float(r[1])
                    active_arr_ns = vf.arrival_ns
                    if r[7] == 0.0:
                        comp_tk = tk
                        break
            else:
                if int(round(r[6])) == cid and r[7] == 0.0:
                    comp_tk = tk
                    break
                if int(round(r[6])) != cid:
                    break
        return active_tk, active_z, active_sim_s, active_arr_ns, comp_tk

    # Build releases list from physical.json (station B releases)
    b_releases = [rel for rel in (phys.get("releases") or []) if rel.get("release_b_eligible")]
    windows_ms = [((w[0] - origin) * 2, (w[1] - origin) * 2) for w in (phys.get("windows") or [])]

    place_rows: list[dict[str, Any]] = []
    opp_rows: list[dict[str, Any]] = []
    place_stalled_any = 0
    place_stalled_first = 0
    place_stalled_re = 0
    place_stalled_ep_count = 0

    # Pre-index proposals by tick inside each DESCEND_PLACE episode
    for ep_idx, (t0, t1, nxt_phase) in enumerate(dp_eps, start=1):
        is_first = int(ep_idx == 1)
        ep_props = [
            p for p in proposals if p.get("phase") == "DESCEND_PLACE" and t0 <= int(p["tick"]) <= t1
        ]
        n_prop_move = 0
        n_sent_move = 0
        n_withdrawn_move = 0
        n_cancel = 0
        enacted_down: list[dict[str, Any]] = []
        enacted_xy_polish = 0
        cum_req_dz_mm = 0.0
        cum_act_dz_mm = 0.0
        max_xy_shift_mm = 0.0
        max_vis_age_ms = 0.0

        # Track each sent MOVE_ARM command in this episode
        for p in ep_props:
            pkt = p.get("packet") or [0.0] * 12
            op = int(round(float(pkt[0])))
            state = p.get("state")
            tk = int(p["tick"])
            if op == 2:
                n_cancel += 1
            if op != 1:
                continue
            n_prop_move += 1
            if state == "withdrawn":
                n_withdrawn_move += 1
                continue
            if state != "sent":
                continue
            n_sent_move += 1
            cid = int(round(float(pkt[1])))
            epoch = int(round(float(pkt[2])))
            dx_mm = float(pkt[3]) * 1000.0
            dy_mm = float(pkt[4]) * 1000.0
            dz_mm = float(pkt[5]) * 1000.0
            dur_s = float(pkt[6])
            xy_shift = math.hypot(dx_mm, dy_mm)
            max_xy_shift_mm = max(max_xy_shift_mm, xy_shift)

            ev_sent = sent_map.get(str(cid)) or {}
            write_tk = int(ev_sent.get("latest_tick", tk))
            send_ns = int(ev_sent.get("send_ns", 0))
            ev_rx = ev_by_cid.get(cid)
            rx_tk = int(ev_rx["tick"]) if ev_rx else None

            act_tk, act_z, act_sim_s, act_arr_ns, comp_tk = find_active_and_complete(
                cid, write_tk, send_ns, epoch, t1
            )
            vf_prop = frames.get(tk)
            if vf_prop and vf_prop.vision_age_ms is not None:
                max_vis_age_ms = max(max_vis_age_ms, float(vf_prop.vision_age_ms))

            is_down = dz_mm < -1e-6
            if is_down and act_tk is not None:
                # Measure actual drop at completion (or next decision/t1)
                eval_tk = comp_tk if comp_tk is not None else min(t1, all_ticks_sorted[-1])
                vf_eval = frames.get(eval_tk)
                end_z = float(vf_eval.row[10]) if (vf_eval and vf_eval.row) else act_z
                act_drop_mm = (
                    (act_z - end_z) * 1000.0 if (act_z is not None and end_z is not None) else None
                )
                cum_req_dz_mm += abs(dz_mm)
                if act_drop_mm is not None:
                    cum_act_dz_mm += act_drop_mm
                # Ground-truth contact classification at eval_tk
                k_eval = origin + eval_tk * 5
                gt_cls, gt_sup, gt_pad, gt_obj_z, gt_spd, gt_tilt = _gt_contact_class(
                    st, k_eval, origin
                )
                goal_xy = (p.get("proposal") or {}).get("goal_xy") or [0.425, 1.12]
                gt_err = (
                    math.hypot(
                        st[min(len(st) - 1, k_eval), 49] - goal_xy[0],
                        st[min(len(st) - 1, k_eval), 50] - goal_xy[1],
                    )
                    * 1000.0
                )

                vis_r = vf_eval.row if vf_eval else None
                vis_err = (
                    math.hypot(float(vis_r[30]) - goal_xy[0], float(vis_r[31]) - goal_xy[1])
                    * 1000.0
                    if vis_r
                    else None
                )
                vis_obj_z = float(vis_r[32]) * 1000.0 if vis_r else None
                vis_zone = int(round(float(vis_r[37]))) if vis_r else None
                tcp_z = float(vis_r[10]) * 1000.0 if vis_r else None
                vis_age = (
                    float(vf_eval.vision_age_ms)
                    if (vf_eval and vf_eval.vision_age_ms is not None)
                    else None
                )

                cmd_rec = {
                    "split": split,
                    "source_sha": source_sha,
                    "stage": stage,
                    "block_id": bid,
                    "run_id": rid,
                    "arm": "V",
                    "template": lrow["template"],
                    "delay_ms": delay_ms,
                    "attempt_index": ep_idx,
                    "is_first_place": is_first,
                    "down_cmd_idx": len(enacted_down) + 1,
                    "cid": cid,
                    "epoch": epoch,
                    "propose_tick": tk,
                    "propose_ms": tk * 10,
                    "rx_tick": "NA" if rx_tk is None else rx_tk,
                    "active_tick": act_tk,
                    "active_ms": act_tk * 10,
                    "completed_tick": "NA" if comp_tk is None else comp_tk,
                    "active_to_idle_ok": int(comp_tk is not None and comp_tk > act_tk),
                    "eval_tick": eval_tk,
                    "eval_step": k_eval,
                    "obs_source_tick": "NA"
                    if (vf_eval is None or vf_eval.source_tick is None)
                    else vf_eval.source_tick,
                    "vis_age_ms": "NA" if vis_age is None else round(vis_age, 2),
                    "req_dz_mm": round(dz_mm, 3),
                    "xy_shift_mm": round(xy_shift, 3),
                    "dur_s": round(dur_s, 3),
                    "active_start_z_mm": round(act_z * 1000.0, 3),
                    "eval_tcp_z_mm": "NA" if tcp_z is None else round(tcp_z, 3),
                    "actual_drop_mm": "NA" if act_drop_mm is None else round(act_drop_mm, 4),
                    "cum_ref_err_z_mm": round(cum_req_dz_mm - cum_act_dz_mm, 3),
                    "vis_obj_err_mm": "NA" if vis_err is None else round(vis_err, 3),
                    "vis_obj_z_mm": "NA" if vis_obj_z is None else round(vis_obj_z, 3),
                    "vis_zone": "NA" if vis_zone is None else vis_zone,
                    "gt_contact_class": gt_cls,
                    "gt_support": gt_sup,
                    "gt_pad": gt_pad,
                    "gt_obj_z_mm": round(gt_obj_z, 3),
                    "gt_obj_err_mm": round(gt_err, 3),
                    "gt_speed_mm_s": round(gt_spd, 3),
                    "gt_tilt_deg": round(gt_tilt, 3),
                    "at42": int(lrow["at42"]),
                    "J": int(lrow["J"]) if lrow.get("J") not in ("", "NA", None) else "NA",
                }
                enacted_down.append(cmd_rec)
                opp_rows.append(cmd_rec)
            elif not is_down and act_tk is not None:
                enacted_xy_polish += 1

        # Determine slowdown / stall (consistent with R45 definition: after >=2 cmds, drop < 2.5mm & vis_zone==4)
        first_slow_idx = None
        first_slow_tick = None
        first_slow_drop = None
        min_drop_after2 = None
        v_next_after_slow = "NA"
        for c_i, c in enumerate(enacted_down):
            dr = c["actual_drop_mm"]
            if c_i >= 1 and dr != "NA":
                if min_drop_after2 is None or float(dr) < min_drop_after2:
                    min_drop_after2 = float(dr)
                if first_slow_idx is None and float(dr) < 2.5:
                    first_slow_idx = c["down_cmd_idx"]
                    first_slow_tick = c["eval_tick"]
                    first_slow_drop = float(dr)
                    # What did V do next after this slowdown?
                    if c_i + 1 < len(enacted_down):
                        v_next_after_slow = "MOVE_ARM_DOWN"
                    else:
                        v_next_after_slow = nxt_phase

        # Re-check exact R45 shadow definition (cmd-to-cmd ee_z drop < 2.5mm and feed[37]==4 on sent cmds)
        sent_dp_ticks = [
            int(p["tick"])
            for p in ep_props
            if p.get("state") == "sent"
            and p.get("packet")
            and int(round(float(p["packet"][0]))) == 1
        ]
        raw_feed_map = {int(round(r[0])): r for r, _ in _read_feed(cdir / "feed.bin")}
        r45_shadow_stall = 0
        if len(sent_dp_ticks) >= 3:
            ee_zs_s = [raw_feed_map[tk][10] * 1000.0 for tk in sent_dp_ticks if tk in raw_feed_map]
            sups_s = [
                int(round(raw_feed_map[tk][37])) for tk in sent_dp_ticks if tk in raw_feed_map
            ]
            drops_s = [ee_zs_s[j] - ee_zs_s[j + 1] for j in range(len(ee_zs_s) - 1)]
            for k_d in range(1, len(drops_s)):
                if drops_s[k_d] < 2.5 and sups_s[k_d + 1] == 4:
                    r45_shadow_stall = 1
                    break

        if r45_shadow_stall:
            place_stalled_any = 1
            place_stalled_ep_count += 1
            if is_first:
                place_stalled_first = 1
            else:
                place_stalled_re = 1

        # Match corresponding Station B release from physical.json (by open_step near t1)
        rel_match = None
        for rel in b_releases:
            rel_tk = (int(rel["open_step"]) - origin) // 5
            if t0 - 5 <= rel_tk <= t1 + 60:
                rel_match = rel
                break

        open_acc_tk = "NA"
        open_acc_ms = "NA"
        detach_ms = "NA"
        table_b_ms = "NA"
        recontact_ms = "NA"
        reslip_ms = "NA"
        retract_start_ms = "NA"
        dist_trig_ms = "NA"
        dist_minus_open = "NA"
        dist_minus_detach = "NA"
        dist_minus_retract = "NA"
        had_recontact_after_dist = 0

        if rel_match is not None:
            o_step = int(rel_match["open_step"])
            open_acc_tk = (o_step - origin) // 5
            open_acc_ms = (o_step - origin) * 2
            if rel_match.get("pad_loss_step") is not None:
                detach_ms = (int(rel_match["pad_loss_step"]) - origin) * 2
            if rel_match.get("b_support_runs"):
                table_b_ms = (int(rel_match["b_support_runs"][0][0]) - origin) * 2
            if rel_match.get("recontact_step") is not None:
                recontact_ms = (int(rel_match["recontact_step"]) - origin) * 2
            if rel_match.get("first_up_arm_step") is not None:
                retract_start_ms = (int(rel_match["first_up_arm_step"]) - origin) * 2
            if rel_match.get("wrench_step") is not None:
                w_step = int(rel_match["wrench_step"])
                dist_trig_ms = (w_step - origin) * 2
                dist_minus_open = dist_trig_ms - open_acc_ms
                if detach_ms != "NA":
                    dist_minus_detach = dist_trig_ms - detach_ms
                if retract_start_ms != "NA":
                    dist_minus_retract = dist_trig_ms - retract_start_ms
                if rel_match.get("first_pad_under_or_after_wrench") is not None:
                    had_recontact_after_dist = 1
            # Check reslip (speed > 20 mm/s after detach before next grasp or end)
            if detach_ms != "NA":
                k_det = int(rel_match["pad_loss_step"])
                k_hi = min(len(st) - 1, origin + LIMIT_STEPS, k_det + 1500)
                if k_det < k_hi:
                    spds = np.linalg.norm(st[k_det:k_hi, 56:59], axis=1) * 1000.0
                    hit = np.where(spds > 20.0)[0]
                    if len(hit):
                        reslip_ms = int((k_det + int(hit[0]) - origin) * 2)

        # Qualifying windows (>=200 ms continuous)
        first_200_start = "NA"
        first_200_end = "NA"
        last_post_det_start = "NA"
        last_post_det_end = "NA"
        for ws, we in windows_ms:
            if we - ws >= 200:
                if first_200_start == "NA":
                    first_200_start, first_200_end = ws, we
                if detach_ms != "NA" and ws >= detach_ms:
                    last_post_det_start, last_post_det_end = ws, we

        vf0 = frames.get(t0)
        place_rows.append(
            {
                "split": split,
                "source_sha": source_sha,
                "stage": stage,
                "block_id": bid,
                "run_id": rid,
                "arm": "V",
                "template": lrow["template"],
                "delay_ms": delay_ms,
                "attempt_index": ep_idx,
                "total_attempts_in_run": len(dp_eps),
                "is_first_place": is_first,
                "enter_tick": t0,
                "enter_ms": t0 * 10,
                "enter_step": origin + t0 * 5,
                "enter_obs_source_tick": "NA"
                if (vf0 is None or vf0.source_tick is None)
                else vf0.source_tick,
                "enter_arrival_ns": "NA" if vf0 is None else vf0.arrival_ns,
                "exit_tick": t1,
                "exit_ms": t1 * 10,
                "dur_ms": (t1 - t0) * 10,
                "exit_next_phase": nxt_phase,
                "right_censored_4200": int(nxt_phase == "TRUNCATED_4200"),
                "n_proposed_move": n_prop_move,
                "n_sent_move": n_sent_move,
                "n_withdrawn_move": n_withdrawn_move,
                "n_cancel": n_cancel,
                "n_enacted_down": len(enacted_down),
                "n_completed_down": sum(c["active_to_idle_ok"] for c in enacted_down),
                "n_enacted_xy_polish": enacted_xy_polish,
                "r45_shadow_stall": r45_shadow_stall,
                "first_slowdown_cmd_idx": "NA" if first_slow_idx is None else first_slow_idx,
                "first_slowdown_tick": "NA" if first_slow_tick is None else first_slow_tick,
                "first_slowdown_drop_mm": "NA"
                if first_slow_drop is None
                else round(first_slow_drop, 3),
                "min_drop_after_cmd2_mm": "NA"
                if min_drop_after2 is None
                else round(min_drop_after2, 3),
                "v_next_action_after_slowdown": v_next_after_slow,
                "cum_ref_err_z_mm": round(cum_req_dz_mm - cum_act_dz_mm, 3),
                "max_xy_shift_mm": round(max_xy_shift_mm, 3),
                "max_vis_age_ms": round(max_vis_age_ms, 2),
                "open_accept_tick": open_acc_tk,
                "open_accept_ms": open_acc_ms,
                "dual_pad_detach_ms": detach_ms,
                "table_b_contact_ms": table_b_ms,
                "first_200ms_qual_start_ms": first_200_start,
                "first_200ms_qual_end_ms": first_200_end,
                "last_post_detach_qual_start_ms": last_post_det_start,
                "last_post_detach_qual_end_ms": last_post_det_end,
                "recontact_ms": recontact_ms,
                "reslip_ms": reslip_ms,
                "retract_start_ms": retract_start_ms,
                "disturb_b_trigger_ms": dist_trig_ms,
                "disturb_b_minus_open_ms": dist_minus_open,
                "disturb_b_minus_detach_ms": dist_minus_detach,
                "disturb_b_minus_retract_ms": dist_minus_retract,
                "had_recontact_after_disturb": had_recontact_after_dist,
                "measured_exit_ms": lrow.get("measured_exit_ms", "NA"),
                "claim_ms": lrow.get("credible_claim_ms", "NA"),
                "full_acceptance": lrow.get("full_acceptance", "NA"),
                "at42": int(lrow["at42"]),
                "J": lrow.get("J", "NA"),
            }
        )

    src_row = {
        "split": split,
        "source_sha": source_sha,
        "stage": stage,
        "block_id": bid,
        "run_id": rid,
        "arm": "V",
        "template": lrow["template"],
        "delay_ms": delay_ms,
        "relative_rl_phase": int(lrow["relative_rl_phase"]),
        "vision_seed": vseed,
        "origin_step": origin,
        "vision_stream_exact": int(vis_exact),
        "n_place_attempts": len(dp_eps),
        "first_place_enter_ms": dp_eps[0][0] * 10 if dp_eps else "NA",
        "re_place_count": max(0, len(dp_eps) - 1),
        "regrasp_b_descend_entered": rg_entered,
        "regrasp_b_stalled": rg_stalled,
        "place_stalled_any": place_stalled_any,
        "place_stalled_first": place_stalled_first,
        "place_stalled_re": place_stalled_re,
        "place_stalled_ep_count": place_stalled_ep_count,
        "final_dp_sent_cmds": place_rows[-1]["n_sent_move"] if place_rows else 0,
        "at42": int(lrow["at42"]),
        "measured_exit42": int(lrow["measured_exit42"]),
        "delivered_exit42": int(lrow["delivered_exit42"]),
        "full_acceptance": int(lrow["full_acceptance"]),
        "J": int(lrow["J"]),
        "final_phase": lrow["final_phase"],
        "abort_reason": lrow.get("abort_reason", ""),
    }
    return src_row, place_rows, opp_rows


def _audit_18_near_target_m_failures(exp_m: Path) -> list[dict[str, Any]]:
    """500 Hz frame-by-frame audit of the 18 close-to-goal M failures across all 3 arms."""
    m_rows = _read_csv(exp_m / "ledger.csv")
    out = []
    for r in m_rows:
        if r["at42"] != "0":
            continue
        if r["final_phase"] not in ("RELEASE", "RETRACT"):
            continue
        fxy = float(r["final_xy_mm"]) if r["final_xy_mm"] not in ("", "NA") else 999.0
        if fxy > 15.0:
            continue
        rid = r["run_id"]
        cdir = exp_m / rid
        phys = _read_json(cdir / "physical.json")
        origin = int(phys["origin_step"])
        st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
        rels = [x for x in (phys.get("releases") or []) if x.get("release_b_eligible")]
        last_rel = rels[-1] if rels else {}
        open_ms = (
            (int(last_rel["open_step"]) - origin) * 2
            if last_rel.get("open_step") is not None
            else None
        )
        det_ms = (
            (int(last_rel["pad_loss_step"]) - origin) * 2
            if last_rel.get("pad_loss_step") is not None
            else None
        )
        recontact_ms = (
            (int(last_rel["recontact_step"]) - origin) * 2
            if last_rel.get("recontact_step") is not None
            else None
        )
        up_ms = (
            (int(last_rel["first_up_arm_step"]) - origin) * 2
            if last_rel.get("first_up_arm_step") is not None
            else None
        )
        wrench_ms = (
            (int(last_rel["wrench_step"]) - origin) * 2
            if last_rel.get("wrench_step") is not None
            else None
        )

        wins = [((w[0] - origin) * 2, (w[1] - origin) * 2) for w in (phys.get("windows") or [])]
        post_det_wins = [(ws, we) for ws, we in wins if det_ms is not None and ws >= det_ms]

        if det_ms is None:
            cat = "detach_NA"
        elif 42000 - det_ms < 200:
            cat = "under_200ms"
        elif not post_det_wins:
            cat = "no_subsequent_qualifying_window"
        else:
            cat = "post_detach_settled_but_failed_at42"

        # Inspect tail window [41800..42000 ms] (steps origin+20900..origin+21000) to find exact cause of tail fail!
        k0 = origin + 20900
        k1 = min(len(st), origin + 21000)
        tail = st[k0:k1]
        tail_sups = Counter(int(round(x)) for x in tail[:, 61])
        tail_pads = Counter(int(round(x)) for x in tail[:, 59])
        tail_spds = np.linalg.norm(tail[:, 56:59], axis=1) * 1000.0
        tail_errs = np.hypot(tail[:, 49] - 0.425, tail[:, 50] - 1.12) * 1000.0
        tail_ee_z = tail[:, 17] * 1000.0
        tail_obj_z = tail[:, 51] * 1000.0

        # For post_detach_settled_but_failed_at42 (and no_subsequent_qualifying_window), find exact first post-window break!
        break_info = {}
        if (
            cat in ("post_detach_settled_but_failed_at42", "no_subsequent_qualifying_window")
            and det_ms is not None
        ):
            k_scan_start = int(last_rel["pad_loss_step"])
            if post_det_wins:
                k_scan_start = origin + post_det_wins[-1][1] // 2
            k_scan_end = min(len(st), origin + 21000)
            seg = st[k_scan_start:k_scan_end]
            seg_spds = np.linalg.norm(seg[:, 56:59], axis=1) * 1000.0
            seg_errs = np.hypot(seg[:, 49] - 0.425, seg[:, 50] - 1.12) * 1000.0
            seg_pads = np.rint(seg[:, 59]).astype(int)
            seg_sups = np.rint(seg[:, 61]).astype(int)
            seg_ee_z = seg[:, 17] * 1000.0
            # Min 3D dist between TCP and cube center during scan
            seg_tcp_cube_mm = np.linalg.norm(seg[:, 15:18] - seg[:, 49:52], axis=1) * 1000.0
            max_spd_idx = int(np.argmax(seg_spds)) if len(seg_spds) else 0
            break_info = {
                "scan_start_ms": (k_scan_start - origin) * 2,
                "max_spd_mm_s": round(float(seg_spds[max_spd_idx]), 2) if len(seg_spds) else None,
                "max_spd_ms": (k_scan_start + max_spd_idx - origin) * 2 if len(seg_spds) else None,
                "max_err_mm": round(float(seg_errs.max()), 2) if len(seg_errs) else None,
                "any_pad_recontact_steps": int(np.sum(seg_pads > 0)),
                "non_b_support_steps": int(np.sum(seg_sups != 4)),
                "min_ee_z_mm": round(float(seg_ee_z.min()), 2) if len(seg_ee_z) else None,
                "min_tcp_cube_mm": round(float(seg_tcp_cube_mm.min()), 2)
                if len(seg_tcp_cube_mm)
                else None,
                "obj_z_range_mm": [
                    round(float(seg[:, 51].min() * 1000), 2),
                    round(float(seg[:, 51].max() * 1000), 2),
                ]
                if len(seg)
                else [],
            }

        out.append(
            {
                "block_id": r["block_id"],
                "arm": r["arm"],
                "run_id": rid,
                "category": cat,
                "final_phase": r["final_phase"],
                "b_regrasp": int(r["b_regrasp"]),
                "final_xy_mm": round(fxy, 3),
                "open_ms": open_ms,
                "detach_ms": det_ms,
                "rem_after_detach_ms": (42000 - det_ms) if det_ms is not None else None,
                "recontact_ms": recontact_ms,
                "up_ms": up_ms,
                "wrench_ms": wrench_ms,
                "n_b_releases": len(rels),
                "post_det_windows_ms": post_det_wins,
                "tail_max_spd_mm_s": round(float(tail_spds.max()), 2),
                "tail_max_err_mm": round(float(tail_errs.max()), 2),
                "tail_pad_steps": int(sum(v for k, v in tail_pads.items() if k > 0)),
                "tail_sup4_steps": int(tail_sups.get(4, 0)),
                "tail_ee_z_min_mm": round(float(tail_ee_z.min()), 2),
                "tail_obj_z_max_mm": round(float(tail_obj_z.max()), 2),
                "break_info": break_info,
            }
        )
    return out


def _audit_m_v_midgap_landings(exp_m: Path) -> list[dict[str, Any]]:
    """Read-only localization of M's 10 V midgap runs using Codex C2.md exact geometry."""
    m_rows = _read_csv(exp_m / "ledger.csv")
    out = []
    for r in m_rows:
        if r["arm"] != "V" or r["abort_reason"] != "unrecoverable_midgap_floor_drop":
            continue
        rid = r["run_id"]
        cdir = exp_m / rid
        phys = _read_json(cdir / "physical.json")
        origin = int(phys["origin_step"])
        st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
        evs = _read_csv(cdir / "events.csv")

        # First carry WALK (first walk event after first lift, or first walk with pad>0 & obj_z>0.54)
        walk_evs = [e for e in evs if e.get("event") == "walk"]
        first_walk_step = None
        sl_anchor_step = None
        for e in walk_evs:
            k = int(e["step"])
            if k < len(st):
                if first_walk_step is None and int(round(st[k, 59])) > 0:
                    first_walk_step = k
                if (
                    sl_anchor_step is None
                    and int(round(st[k, 59])) >= 2
                    and float(st[k, 51]) > 0.540
                ):
                    sl_anchor_step = k
                    break
        if first_walk_step is None and walk_evs:
            first_walk_step = int(walk_evs[0]["step"])

        # After sl_anchor_step (or origin), track: first pad==0, first A-table touch (sup==1), first floor touch (sup==2)
        k_start = sl_anchor_step if sl_anchor_step is not None else origin
        seg = st[k_start:]
        pads = np.rint(seg[:, 59]).astype(int)
        sups = np.rint(seg[:, 61]).astype(int)
        no_pad_idx = np.where(pads == 0)[0]
        a_touch_idx = np.where(sups == 1)[0]
        floor_idx = np.where(sups == 2)[0]

        k_no_pad = (k_start + int(no_pad_idx[0])) if len(no_pad_idx) else None
        k_a_touch = (k_start + int(a_touch_idx[0])) if len(a_touch_idx) else None
        k_floor = (k_start + int(floor_idx[0])) if len(floor_idx) else None

        floor_xy_mm = None
        mx_mm = None
        my_mm = None
        max_y_before_floor_mm = None
        zone = "unknown"
        if k_floor is not None:
            fx = float(st[k_floor, 49]) * 1000.0
            fy = float(st[k_floor, 50]) * 1000.0
            floor_xy_mm = [round(fx, 2), round(fy, 2)]
            mx_mm = round(fx - 390.0, 2)
            my_mm = round(220.0 - fy, 2)
            max_y_before_floor_mm = round(float(st[k_start : k_floor + 1, 50].max()) * 1000.0, 2)
            # Codex C2 geometry: Table A is x in [390, 750], y in [-360, 220]; near edge x < 390 & y <= 220
            if fx < 390.0 and fy <= 220.0:
                zone = "A_near_edge"
            elif fy > 220.0 and fy < 680.0:
                zone = "between_tables"
            else:
                zone = "other"

        out.append(
            {
                "block_id": r["block_id"],
                "run_id": rid,
                "delay_ms": int(r["delay_ms"]),
                "relative_rl_phase": int(r["relative_rl_phase"]),
                "shift": int(r["shift"]),
                "first_walk_step": first_walk_step,
                "sl_anchor_step": sl_anchor_step,
                "walk_to_sl_steps": (sl_anchor_step - first_walk_step)
                if (first_walk_step and sl_anchor_step)
                else None,
                "sl_to_no_pad_ms": (k_no_pad - k_start) * 2 if k_no_pad is not None else None,
                "sl_to_a_touch_ms": (k_a_touch - k_start) * 2 if k_a_touch is not None else None,
                "sl_to_floor_ms": (k_floor - k_start) * 2 if k_floor is not None else None,
                "floor_xy_mm": floor_xy_mm,
                "mx_x_minus_390_mm": mx_mm,
                "my_220_minus_y_mm": my_mm,
                "max_y_before_floor_mm": max_y_before_floor_mm,
                "landing_zone": zone,
            }
        )
    return out


def _audit_stage_d_fixed_windows(exp_d: Path) -> list[dict[str, Any]]:
    """Right-censoring aware fixed-window (200ms / 500ms) comparison for D_01/03/09/11/15."""
    d_rows = _read_csv(exp_d / "ledger.csv")
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in d_rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r

    out = []
    for bid in ("R45_D_01", "R45_D_03", "R45_D_09", "R45_D_11", "R45_D_15"):
        arms_data = {}
        for arm in ("V", "V_Cap2", "V_DS", "V_DS_Ratio"):
            r = by_blk[bid][arm]
            cdir = exp_d / r["run_id"]
            ds = _read_json(cdir / "d_summary.json")
            phys = _read_json(cdir / "physical.json")
            origin = int(phys["origin_step"])
            st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
            tr = ds["policy"]["trace"]
            fk = int(r["fork_tick"])
            # Find DESCEND_PLACE start post-fork
            dp_start = next(
                (int(tk) for tk, ph in tr if int(tk) >= fk and ph == "DESCEND_PLACE"), None
            )
            rel_start = next((int(tk) for tk, ph in tr if int(tk) >= fk and ph == "RELEASE"), None)
            win200_drop = "NA"
            win500_drop = "NA"
            if dp_start is not None:
                k0 = origin + dp_start * 5
                k200 = k0 + 100
                k500 = k0 + 250
                k_end = origin + LIMIT_STEPS
                if k200 <= k_end and k200 < len(st):
                    win200_drop = round((float(st[k0, 17]) - float(st[k200, 17])) * 1000.0, 2)
                if k500 <= k_end and k500 < len(st):
                    win500_drop = round((float(st[k0, 17]) - float(st[k500, 17])) * 1000.0, 2)
            arms_data[arm] = {
                "at42": int(r["at42"]),
                "final_phase": r["final_phase"],
                "dp_start_tick": dp_start,
                "rel_start_tick": rel_start,
                "right_censored_in_dp": int(r["final_phase"] == "DESCEND_PLACE"),
                "dp_200ms_drop_mm": win200_drop,
                "dp_500ms_drop_mm": win500_drop,
            }
        out.append(
            {
                "block_id": bid,
                "source_block_id": by_blk[bid]["V"]["source_block_id"],
                "stratum": by_blk[bid]["V"]["stratum"],
                "arms": arms_data,
            }
        )
    return out


def run_a1_extraction(exp_root: Path, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    datasets = [
        (
            "dev_r44_g2",
            "3dfd2ff71423ec03203de43df089755569ca2c13",
            "G2",
            exp_root / "r44-agy-v1-G2",
        ),
        ("retro_r45_m", "cf4ca675ecf7035bc3299b9c124c92d208061a54", "M", exp_root / "r45-agy-v1-M"),
        ("retro_r45_t", "cf4ca675ecf7035bc3299b9c124c92d208061a54", "T", exp_root / "r45-agy-v1-T"),
    ]

    all_sources: list[dict[str, Any]] = []
    all_places: list[dict[str, Any]] = []
    all_opps: list[dict[str, Any]] = []

    for split, src_sha, stage, sdir in datasets:
        lrows = [r for r in _read_csv(sdir / "ledger.csv") if r["arm"] == "V"]
        for r in lrows:
            s_row, p_rows, o_rows = _analyze_v_source(split, src_sha, stage, sdir, r)
            all_sources.append(s_row)
            all_places.extend(p_rows)
            all_opps.extend(o_rows)

    def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    write_csv(out_dir / "sources.csv", all_sources)
    write_csv(out_dir / "place_events.csv", all_places)
    write_csv(out_dir / "opportunities.csv", all_opps)

    # Compute exact same-run_id intersection/union & R45 reconciliation per split
    split_stats: dict[str, Any] = {}
    for split in ("dev_r44_g2", "retro_r45_m", "retro_r45_t"):
        ss = [x for x in all_sources if x["split"] == split]
        pp = [x for x in all_places if x["split"] == split]
        oo = [x for x in all_opps if x["split"] == split]
        n_src = len(ss)
        n_entered_dp = sum(1 for x in ss if x["n_place_attempts"] > 0)
        final_cmd_dist = Counter(
            "0"
            if x["final_dp_sent_cmds"] == 0
            else (">=4" if x["final_dp_sent_cmds"] >= 4 else str(x["final_dp_sent_cmds"]))
            for x in ss
            if x["n_place_attempts"] > 0
        )
        rg_s = {x["run_id"] for x in ss if x["regrasp_b_stalled"] == 1}
        pl_s = {x["run_id"] for x in ss if x["place_stalled_any"] == 1}
        pl_s_first = {x["run_id"] for x in ss if x["place_stalled_first"] == 1}
        pl_s_re = {x["run_id"] for x in ss if x["place_stalled_re"] == 1}
        inter = rg_s & pl_s
        union = rg_s | pl_s
        fails = {x["run_id"] for x in ss if x["at42"] == 0}
        midgap_fails = {
            x["run_id"] for x in ss if x["abort_reason"] == "unrecoverable_midgap_floor_drop"
        }
        time_inf_pl = {
            x["run_id"]
            for x in ss
            if x["run_id"] in pl_s and x["abort_reason"] == "unrecoverable_time_infeasible_b"
        }
        split_stats[split] = {
            "n_sources": n_src,
            "vision_exact_count": sum(x["vision_stream_exact"] for x in ss),
            "n_sources_zero_place": sum(1 for x in ss if x["n_place_attempts"] == 0),
            "n_sources_entered_place": n_entered_dp,
            "n_place_attempts": len(pp),
            "n_first_place_attempts": sum(1 for x in pp if x["is_first_place"] == 1),
            "n_re_place_attempts": sum(1 for x in pp if x["is_first_place"] == 0),
            "n_enacted_down_cmds": len(oo),
            "n_completed_down_cmds": sum(x["active_to_idle_ok"] for x in oo),
            "final_dp_cmd_dist_entered": dict(final_cmd_dist),
            "at42_pass": sum(x["at42"] for x in ss),
            "at42_fail": len(fails),
            "J_pass": sum(x["J"] for x in ss),
            "midgap_fails": len(midgap_fails),
            "same_v_regrasp_stall_sources": len(rg_s),
            "same_v_place_stall_sources": len(pl_s),
            "same_v_place_stall_episodes": sum(x["place_stalled_ep_count"] for x in ss),
            "same_v_place_stall_first_sources": len(pl_s_first),
            "same_v_place_stall_re_sources": len(pl_s_re),
            "same_v_intersection_sources": len(inter),
            "same_v_union_sources": len(union),
            "place_stall_fails": len(pl_s & fails),
            "place_stall_time_infeasible_b": len(time_inf_pl),
            "regrasp_stall_fails": len(rg_s & fails),
            "union_stall_fails": len(union & fails),
            "place_stall_block_ids": sorted(x["block_id"] for x in ss if x["run_id"] in pl_s),
            "gt_contact_dist_low_drop_lt2p5": dict(
                Counter(
                    o["gt_contact_class"]
                    for o in oo
                    if o["down_cmd_idx"] >= 2
                    and o["actual_drop_mm"] != "NA"
                    and float(o["actual_drop_mm"]) < 2.5
                )
            ),
        }

    near18 = _audit_18_near_target_m_failures(exp_root / "r45-agy-v1-M")
    midgap10 = _audit_m_v_midgap_landings(exp_root / "r45-agy-v1-M")
    d_win = _audit_stage_d_fixed_windows(exp_root / "r45-agy-v1-D")

    reconcile = {
        "schema": "rua.r46a.a1_reconcile.v1",
        "total_independent_v_sources": len(all_sources),
        "total_place_attempts": len(all_places),
        "total_enacted_down_cmds": len(all_opps),
        "splits": split_stats,
        "m_18_near_target_failures": {
            "count": len(near18),
            "category_counts": dict(Counter(x["category"] for x in near18)),
            "details": near18,
        },
        "m_10_v_midgap_landings": {
            "count": len(midgap10),
            "zone_counts": dict(Counter(x["landing_zone"] for x in midgap10)),
            "details": midgap10,
        },
        "stage_d_fixed_windows": d_win,
    }
    (out_dir / "a1_reconcile.json").write_text(
        json.dumps(reconcile, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return reconcile


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    out = Path(__file__).resolve().parents[2] / "reports/r46a"
    res = run_a1_extraction(exp, out)
    # Print compact high-signal summary
    print(
        "Total V sources:",
        res["total_independent_v_sources"],
        "place attempts:",
        res["total_place_attempts"],
        "down cmds:",
        res["total_enacted_down_cmds"],
    )
    for sp, d in res["splits"].items():
        print(f"\n=== {sp} ===")
        print(json.dumps(d, indent=2))
    print("\n=== M 18 NEAR-TARGET FAILURES ===")
    print("Counts:", res["m_18_near_target_failures"]["category_counts"])
    for x in res["m_18_near_target_failures"]["details"]:
        if x["category"] in (
            "post_detach_settled_but_failed_at42",
            "no_subsequent_qualifying_window",
        ):
            print(
                f"  {x['block_id']} {x['arm']:6s} cat={x['category']} open={x['open_ms']} det={x['detach_ms']} up={x['up_ms']} rec={x['recontact_ms']} wr={x['wrench_ms']} wins={x['post_det_windows_ms']} break={x['break_info']}"
            )
    print("\n=== M 10 V MIDGAP LANDINGS (Codex C2 geometry) ===")
    print("Zones:", res["m_10_v_midgap_landings"]["zone_counts"])
    for x in res["m_10_v_midgap_landings"]["details"]:
        print(
            f"  {x['block_id']} d={x['delay_ms']} rl={x['relative_rl_phase']} sh={x['shift']} w2sl={x['walk_to_sl_steps']} no_pad={x['sl_to_no_pad_ms']}ms a_tch={x['sl_to_a_touch_ms']}ms flr={x['sl_to_floor_ms']}ms xy={x['floor_xy_mm']} mx={x['mx_x_minus_390_mm']} my={x['my_220_minus_y_mm']} maxY={x['max_y_before_floor_mm']} -> {x['landing_zone']}"
        )
    print("\n=== STAGE D FIXED WINDOWS (D_01/03/09/11/15) ===")
    print(json.dumps(res["stage_d_fixed_windows"], indent=2))
