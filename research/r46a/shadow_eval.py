"""A2/A3 frozen shadow evaluation, strict tick-by-tick V parity verification,
pre-outcome deterministic 24-state candidate export, and independent ground-truth scoring.

Strict Charter discipline:
1. Phase 1 (Pure Replay, ZERO outcome access): Replays frozen `R46APlacementPolicy(req, "V")` on
   all 260 independent `V` sources (`144` R44 G2 + `96` R45 M + `20` R45 T), verifying 100%
   tick-by-tick proposal & terminal policy parity, writing pure pre-decision `shadow_votes.csv`.
2. Phase 2 (Pre-Outcome Candidate Selection): Deterministically exports `fork_candidates.csv`
   (<=24 independent sources stratified by first_place/re_place x P_also_releases/P_continues,
   <=6/stratum, <=3 per 0/40ms, sorted by SHA-256("R46A-v1|" + source_run_id)) using ONLY
   `shadow_votes.csv` (ZERO outcome peeking!).
3. Phase 3 (Independent Ground-Truth & Outcome Scoring): Joins frozen votes with `states.bin`,
   `physical.json`, and `ledger.csv` to write `score_only.csv` and `a2_a3_summary.json`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from research.r35b.b2.intake import same
from research.r36b.allocation import goal_history
from research.r36b.vision import VisionStream
from research.r46a.policy import R46APlacementPolicy
from rua.harness.mobile import MobileRequest

FEED_BIN_FMT = struct.Struct("<52dQ")
FEED_BIN_SIZE = FEED_BIN_FMT.size


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _read_feed(path: Path) -> list[tuple[tuple[float, ...], int]]:
    raw = path.read_bytes()
    n = len(raw) // FEED_BIN_SIZE
    return [
        (
            FEED_BIN_FMT.unpack_from(raw, i * FEED_BIN_SIZE)[:52],
            int(FEED_BIN_FMT.unpack_from(raw, i * FEED_BIN_SIZE)[52]),
        )
        for i in range(n)
    ]


def _effective_goal(template: str, tick: int) -> tuple[tuple[float, float], int]:
    sched = goal_history(template)
    xy = sched[0][1]
    ver = 1
    for i, (tk, gxy) in enumerate(sched, start=1):
        if tick >= int(tk):
            xy = gxy
            ver = i
    return (float(xy[0]), float(xy[1])), ver


def _gt_state_at_tick(
    st: np.ndarray, origin: int, tick: int, goal_xy: tuple[float, float]
) -> dict[str, Any]:
    k = max(0, min(len(st) - 1, origin + tick * 5))
    sup = int(round(float(st[k, 61])))
    pad = int(round(float(st[k, 59])))
    obj_z_mm = float(st[k, 51]) * 1000.0
    obj_err_mm = math.hypot(float(st[k, 49]) - goal_xy[0], float(st[k, 50]) - goal_xy[1]) * 1000.0
    spd_mm_s = float(np.linalg.norm(st[k, 56:59])) * 1000.0
    qw, qx, qy, qz = st[k, 52:56]
    r22 = max(-1.0, min(1.0, 1.0 - 2.0 * (qx * qx + qy * qy)))
    tilt_deg = math.degrees(math.acos(r22))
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
    return {
        "gt_step": k,
        "gt_support": sup,
        "gt_pad": pad,
        "gt_obj_z_mm": round(obj_z_mm, 3),
        "gt_obj_err_mm": round(obj_err_mm, 3),
        "gt_speed_mm_s": round(spd_mm_s, 3),
        "gt_tilt_deg": round(tilt_deg, 3),
        "gt_contact_class": cls,
    }


def _replay_one_v_source(
    split: str,
    source_sha: str,
    stage: str,
    exp_dir: Path,
    lrow: dict[str, str],
) -> tuple[bool, list[dict[str, Any]], dict[str, Any]]:
    """Exact tick-by-tick replay of frozen V with read-only H/P shadow votes."""
    rid = lrow["run_id"]
    bid = lrow["block_id"]
    tpl = lrow["template"]
    delay_ms = int(lrow.get("xr_added_ms") or lrow["delay_ms"])
    vseed = int(lrow["vision_seed"])
    cdir = exp_dir / rid

    rec = _read_json(cdir / "record.json")
    raw_feeds = _read_feed(cdir / "feed.bin")
    vis_audit = rec.get("vision") or []
    sensor = VisionStream(vseed)
    frames: dict[int, Any] = {}
    for idx, (row, arr_ns) in enumerate(raw_feeds):
        obs = vis_audit[idx] if idx < len(vis_audit) else None
        vis_ns = obs.get("visible_ns") if isinstance(obs, dict) else None
        vf = sensor.push(row, arr_ns, vis_ns)
        if not vf.protected:
            frames[vf.tick] = vf

    req = MobileRequest(task_id=rid, goal_xy=goal_history(tpl)[0][1], max_retries=3)
    model = R46APlacementPolicy(req, "V", record_shadow_votes=True)

    cursor = iter(frames.values())
    sent_map = rec.get("sent") or {}
    withdrawn_map = rec.get("withdrawn") or {}
    exact_match = True
    mismatch_detail = "ok"
    released = False
    frozen = False

    # Map phase_enter_tick -> attempt_index (1-based) strictly from online phase transitions
    enter_to_attempt: dict[int, int] = {}

    for saved in rec.get("proposals") or []:
        t = int(saved["tick"])
        if t not in frames:
            continue
        vf = frames[t]
        for x in cursor:
            if x.tick > t:
                break
            _, gv = _effective_goal(tpl, x.tick)
            model.ingest(x, gv)
            if x.tick == t:
                break

        pkt = tuple(map(float, saved["packet"]))
        state = saved["state"]
        if released:
            continue
        if saved.get("proposal") is None:
            released = state == "sent" and int(round(pkt[0])) == 4
            continue
        if frozen:
            continue

        gxy, gv = _effective_goal(tpl, t)
        if model.phase == "DESCEND_PLACE":
            etk = int(model._model.phase_enter_tick)
            if etk not in enter_to_attempt:
                enter_to_attempt[etk] = len(enter_to_attempt) + 1

        p = model.propose(
            vf.row,
            goal_xy=gxy,
            goal_version=gv,
            vision_tick=vf.source_tick,
            vision_age_ms=vf.vision_age_ms,
        )
        if not (
            p.packet == pkt and p.phase == saved["phase"] and same(saved["proposal"], asdict(p))
        ):
            exact_match = False
            mismatch_detail = f"tick={t}:p_phase={p.phase}/{saved['phase']}"
            break

        if state == "withdrawn":
            cid_s = str(int(round(pkt[1])))
            reason = (
                saved.get("reason") or (withdrawn_map.get(cid_s) or {}).get("reason") or "withdrawn"
            )
            model.withdraw(p, reason)
        elif state in ("idle", "sent"):
            model.commit(p)
            if p.cid is not None:
                model.sent(p, sent_map[str(int(p.cid))])
        else:
            model.unresolved(p)
            frozen = True
        released = state == "sent" and int(round(pkt[0])) == 4

    if exact_match and not same(rec.get("policy"), model.summary()):
        exact_match = False
        mismatch_detail = "terminal_policy_summary_mismatch"

    # Build pure pre-decision shadow_votes rows (NO outcome or ground-truth columns!)
    vote_rows: list[dict[str, Any]] = []
    seen_first_h = False
    seen_first_p = False
    for v in model.place_shadow_votes:
        att_idx = enter_to_attempt.get(v.phase_enter_tick, 0)
        is_first_h = False
        hyp_after_h = False
        if v.h_vote_release:
            if not seen_first_h:
                is_first_h = True
                seen_first_h = True
            else:
                hyp_after_h = True
        is_first_p = False
        hyp_after_p = False
        if v.p_vote_release:
            if not seen_first_p:
                is_first_p = True
                seen_first_p = True
            else:
                hyp_after_p = True

        vote_rows.append(
            {
                "split": split,
                "source_sha": source_sha,
                "stage": stage,
                "block_id": bid,
                "run_id": rid,
                "arm": "V",
                "template": tpl,
                "delay_ms": delay_ms,
                "attempt_index": att_idx,
                "is_first_place": int(att_idx == 1),
                "tick": v.tick,
                "task_rel_ms": v.tick * 10,
                "phase_enter_tick": v.phase_enter_tick,
                "v_dz_mm": round(v.v_dz_mm, 3),
                "eligible_common_gate": int(v.eligible_common_gate),
                "skip_reason": v.skip_reason,
                "n_place_steps": v.n_place_steps,
                "n_completed_down": v.n_completed_down,
                "last_cid": "NA" if v.last_cid is None else v.last_cid,
                "last_active_tick": "NA" if v.last_active_tick is None else v.last_active_tick,
                "last_completed_tick": "NA"
                if v.last_completed_tick is None
                else v.last_completed_tick,
                "active_to_idle_ok": int(v.active_to_idle_ok),
                "sampling_lag_prop_to_active": "NA"
                if v.sampling_lag_prop_to_active is None
                else v.sampling_lag_prop_to_active,
                "sampling_lag_active_to_dec": "NA"
                if v.sampling_lag_active_to_dec is None
                else v.sampling_lag_active_to_dec,
                "sampling_lag_comp_to_dec": "NA"
                if v.sampling_lag_comp_to_dec is None
                else v.sampling_lag_comp_to_dec,
                "active_sim_s": "NA" if v.active_sim_s is None else round(v.active_sim_s, 4),
                "decision_sim_s": round(v.decision_sim_s, 4),
                "vis_source_tick": "NA" if v.vis_source_tick is None else v.vis_source_tick,
                "vis_age_ms": "NA" if v.vis_age_ms is None else round(v.vis_age_ms, 3),
                "vis_obj_err_mm": "NA" if v.vis_obj_err_mm is None else round(v.vis_obj_err_mm, 4),
                "vis_obj_z_mm": "NA" if v.vis_obj_z_mm is None else round(v.vis_obj_z_mm, 4),
                "vis_zone": "NA" if v.vis_zone is None else v.vis_zone,
                "tcp_z_mm": round(v.tcp_z_mm, 4),
                "active_start_z_mm": "NA"
                if v.active_start_z_mm is None
                else round(v.active_start_z_mm, 4),
                "actual_drop_mm": "NA" if v.actual_drop_mm is None else round(v.actual_drop_mm, 4),
                "is_rebound": int(v.is_rebound),
                "h_vote_release": int(v.h_vote_release),
                "p_vote_release": int(v.p_vote_release),
                "is_first_h_divergence": int(is_first_h),
                "hypothetical_after_first_h": int(hyp_after_h),
                "is_first_p_divergence": int(is_first_p),
                "hypothetical_after_first_p": int(hyp_after_p),
            }
        )

    meta = {
        "split": split,
        "source_sha": source_sha,
        "stage": stage,
        "block_id": bid,
        "run_id": rid,
        "template": tpl,
        "delay_ms": delay_ms,
        "exact_parity": exact_match,
        "mismatch_detail": mismatch_detail,
        "n_dp_descend_ticks": len(vote_rows),
        "has_h_div": seen_first_h,
        "has_p_div": seen_first_p,
    }
    return exact_match, vote_rows, meta


def select_fork_candidates_pre_outcome(shadow_votes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic A4 candidate selector using STRICTLY pre-decision shadow_votes ONLY.

    Charter A4 rules:
    - Take each independent source's FIRST `H` actionable tick (`is_first_h_divergence == 1`).
      (Automatically guarantees no source repeats across first_place and re_place, and no D duplicates.)
    - Stratify into 4 cells: `(first_place | re_place) x (P_also_releases | P_continues)`.
    - Max 6 per stratum; within each stratum, max 3 each for delay 0 ms and 40 ms.
    - Sort ascending by `SHA-256("R46A-v1|" + source_run_id)`.
    - NEVER peek at outcomes, NEVER fill empty strata, NEVER relax thresholds!
    """
    first_h = [v for v in shadow_votes if int(v["is_first_h_divergence"]) == 1]
    # Deduplicate safety assert (should already be unique by run_id)
    seen_rids = set()
    strata: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for v in first_h:
        rid = v["run_id"]
        assert rid not in seen_rids, f"duplicate first H run_id {rid}"
        seen_rids.add(rid)
        place_kind = "first_place" if int(v["is_first_place"]) == 1 else "re_place"
        p_kind = "P_also_releases" if int(v["p_vote_release"]) == 1 else "P_continues"
        d_ms = int(v["delay_ms"])
        key_hash = hashlib.sha256(f"R46A-v1|{rid}".encode()).hexdigest()
        strata[(place_kind, p_kind, d_ms)].append(
            {**v, "selection_sha256": key_hash, "place_stratum": place_kind, "p_stratum": p_kind}
        )

    selected: list[dict[str, Any]] = []
    order_idx = 0
    for place_kind in ("first_place", "re_place"):
        for p_kind in ("P_also_releases", "P_continues"):
            stratum_picks: list[dict[str, Any]] = []
            for d_ms in (0, 40):
                pool = sorted(
                    strata[(place_kind, p_kind, d_ms)], key=lambda x: x["selection_sha256"]
                )
                stratum_picks.extend(pool[:3])
            # Re-sort within stratum by hash (already max 6: <=3 at 0ms + <=3 at 40ms)
            stratum_picks.sort(key=lambda x: (int(x["delay_ms"]), x["selection_sha256"]))
            for pick in stratum_picks[:6]:
                order_idx += 1
                selected.append(
                    {
                        "candidate_id": f"R46A_C_{order_idx:02d}",
                        "stratum": f"{place_kind}__{p_kind}",
                        "place_stratum": place_kind,
                        "p_stratum": p_kind,
                        "delay_ms": int(pick["delay_ms"]),
                        "selection_sha256": pick["selection_sha256"],
                        "split": pick["split"],
                        "source_sha": pick["source_sha"],
                        "stage": pick["stage"],
                        "block_id": pick["block_id"],
                        "run_id": pick["run_id"],
                        "arm": "V",
                        "template": pick["template"],
                        "attempt_index": int(pick["attempt_index"]),
                        "fork_tick": int(pick["tick"]),
                        "task_rel_ms": int(pick["task_rel_ms"]),
                        "n_completed_down": int(pick["n_completed_down"]),
                        "last_cid": pick["last_cid"],
                        "tcp_z_mm": pick["tcp_z_mm"],
                        "actual_drop_mm": pick["actual_drop_mm"],
                        "is_rebound": int(pick["is_rebound"]),
                        "vis_obj_err_mm": pick["vis_obj_err_mm"],
                        "vis_obj_z_mm": pick["vis_obj_z_mm"],
                        "vis_zone": pick["vis_zone"],
                        "vis_age_ms": pick["vis_age_ms"],
                        "h_vote_release": int(pick["h_vote_release"]),
                        "p_vote_release": int(pick["p_vote_release"]),
                    }
                )
    return selected


def run_a2_a3_pipeline(exp_root: Path, out_dir: Path) -> dict[str, Any]:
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

    # === PHASE 1: PURE SHADOW REPLAY (ZERO OUTCOME ACCESS) ===
    all_votes: list[dict[str, Any]] = []
    source_meta: list[dict[str, Any]] = []
    lrow_index: dict[str, tuple[Path, dict[str, str]]] = {}

    for split, src_sha, stage, sdir in datasets:
        lrows = [r for r in _read_csv(sdir / "ledger.csv") if r["arm"] == "V"]
        for r in lrows:
            lrow_index[r["run_id"]] = (sdir, r)
            ok, vrows, meta = _replay_one_v_source(split, src_sha, stage, sdir, r)
            all_votes.extend(vrows)
            source_meta.append(meta)

    def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
        if not rows:
            path.write_text("", encoding="utf-8", newline="\n")
            return
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    write_csv(out_dir / "shadow_votes.csv", all_votes)
    shadow_sha = hashlib.sha256((out_dir / "shadow_votes.csv").read_bytes()).hexdigest()

    # === PHASE 2: PRE-OUTCOME DETERMINISTIC CANDIDATE EXPORT ===
    candidates = select_fork_candidates_pre_outcome(all_votes)
    write_csv(out_dir / "fork_candidates.csv", candidates)
    cand_sha = hashlib.sha256((out_dir / "fork_candidates.csv").read_bytes()).hexdigest()

    # === PHASE 3: INDEPENDENT GROUND-TRUTH & OUTCOME SCORING (score_only.csv) ===
    votes_by_rid: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in all_votes:
        votes_by_rid[v["run_id"]].append(v)

    score_rows: list[dict[str, Any]] = []
    # Cross-tab of (vis_zone==4) x (vis_obj_z<=523) vs gt_support==0 across ALL eligible-or-2cmd descend ticks!
    vis_crosstab: dict[str, Counter] = defaultdict(Counter)
    trigger_gt_audit: dict[str, list[dict[str, Any]]] = {"H_first": [], "P_first": []}

    # Cache states.bin per run_id only when needed for score_only
    for meta in source_meta:
        rid = meta["run_id"]
        sdir, lrow = lrow_index[rid]
        cdir = sdir / rid
        vrows = votes_by_rid.get(rid, [])
        first_h = next((v for v in vrows if int(v["is_first_h_divergence"]) == 1), None)
        first_p = next((v for v in vrows if int(v["is_first_p_divergence"]) == 1), None)
        any_2cmd = [v for v in vrows if int(v["n_completed_down"]) >= 2]

        phys = _read_json(cdir / "physical.json") if (cdir / "physical.json").exists() else {}
        origin = int(phys["origin_step"]) if "origin_step" in phys else int(lrow["origin_step"])

        st = None
        if any_2cmd or first_h or first_p:
            st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)

        # Populate vis_zone x vis_obj_z vs gt_support cross-tab on all n_completed_down >= 2 ticks!
        for v in any_2cmd:
            assert st is not None
            gxy, _ = _effective_goal(meta["template"], int(v["tick"]))
            gt = _gt_state_at_tick(st, origin, int(v["tick"]), gxy)
            vz = v["vis_zone"]
            vzh = v["vis_obj_z_mm"]
            if vz == "NA" or vzh == "NA":
                cell_k = "missing_vis"
            else:
                z4 = int(vz) == 4
                h523 = float(vzh) <= 523.0
                cell_k = f"zone4={int(z4)}_z523={int(h523)}"
            vis_crosstab[cell_k][gt["gt_contact_class"]] += 1
            vis_crosstab[cell_k]["total"] += 1
            if gt["gt_support"] != 4:
                vis_crosstab[cell_k]["gt_unsupported"] += 1

        h_gt = None
        if first_h is not None:
            assert st is not None
            gxy, _ = _effective_goal(meta["template"], int(first_h["tick"]))
            h_gt = _gt_state_at_tick(st, origin, int(first_h["tick"]), gxy)
            trigger_gt_audit["H_first"].append(
                {
                    "split": meta["split"],
                    "block_id": meta["block_id"],
                    "run_id": rid,
                    "delay_ms": meta["delay_ms"],
                    "attempt_index": first_h["attempt_index"],
                    "is_first_place": first_h["is_first_place"],
                    "tick": first_h["tick"],
                    "tcp_z_mm": first_h["tcp_z_mm"],
                    "actual_drop_mm": first_h["actual_drop_mm"],
                    "is_rebound": first_h["is_rebound"],
                    "vis_obj_z_mm": first_h["vis_obj_z_mm"],
                    "vis_obj_err_mm": first_h["vis_obj_err_mm"],
                    "vis_zone": first_h["vis_zone"],
                    "vis_age_ms": first_h["vis_age_ms"],
                    "p_same_tick": first_h["p_vote_release"],
                    "at42": int(lrow["at42"]),
                    "J": int(lrow["J"]),
                    "final_phase": lrow["final_phase"],
                    "abort_reason": lrow.get("abort_reason", ""),
                    **h_gt,
                }
            )

        p_gt = None
        if first_p is not None:
            assert st is not None
            gxy, _ = _effective_goal(meta["template"], int(first_p["tick"]))
            p_gt = _gt_state_at_tick(st, origin, int(first_p["tick"]), gxy)
            trigger_gt_audit["P_first"].append(
                {
                    "split": meta["split"],
                    "block_id": meta["block_id"],
                    "run_id": rid,
                    "delay_ms": meta["delay_ms"],
                    "attempt_index": first_p["attempt_index"],
                    "is_first_place": first_p["is_first_place"],
                    "tick": first_p["tick"],
                    "tcp_z_mm": first_p["tcp_z_mm"],
                    "actual_drop_mm": first_p["actual_drop_mm"],
                    "vis_obj_z_mm": first_p["vis_obj_z_mm"],
                    "vis_obj_err_mm": first_p["vis_obj_err_mm"],
                    "vis_zone": first_p["vis_zone"],
                    "vis_age_ms": first_p["vis_age_ms"],
                    "at42": int(lrow["at42"]),
                    "J": int(lrow["J"]),
                    "final_phase": lrow["final_phase"],
                    "abort_reason": lrow.get("abort_reason", ""),
                    **p_gt,
                }
            )

        score_rows.append(
            {
                "split": meta["split"],
                "source_sha": meta["source_sha"],
                "stage": meta["stage"],
                "block_id": meta["block_id"],
                "run_id": rid,
                "arm": "V",
                "template": meta["template"],
                "delay_ms": meta["delay_ms"],
                "v_exact_parity": int(meta["exact_parity"]),
                "v_at42": int(lrow["at42"]),
                "v_measured_exit42": int(lrow["measured_exit42"]),
                "v_delivered_exit42": int(lrow["delivered_exit42"]),
                "v_full_acceptance": int(lrow["full_acceptance"]),
                "v_J": int(lrow["J"]),
                "v_final_phase": lrow["final_phase"],
                "v_abort_reason": lrow.get("abort_reason", ""),
                "h_has_divergence": int(first_h is not None),
                "h_first_tick": "NA" if first_h is None else first_h["tick"],
                "h_first_attempt": "NA" if first_h is None else first_h["attempt_index"],
                "h_first_is_first_place": "NA" if first_h is None else first_h["is_first_place"],
                "h_first_p_same_tick": "NA" if first_h is None else first_h["p_vote_release"],
                "h_first_drop_mm": "NA" if first_h is None else first_h["actual_drop_mm"],
                "h_first_is_rebound": "NA" if first_h is None else first_h["is_rebound"],
                "h_first_tcp_z_mm": "NA" if first_h is None else first_h["tcp_z_mm"],
                "h_first_vis_obj_z_mm": "NA" if first_h is None else first_h["vis_obj_z_mm"],
                "h_first_gt_support": "NA" if h_gt is None else h_gt["gt_support"],
                "h_first_gt_contact_class": "NA" if h_gt is None else h_gt["gt_contact_class"],
                "h_first_gt_obj_z_mm": "NA" if h_gt is None else h_gt["gt_obj_z_mm"],
                "h_first_gt_obj_err_mm": "NA" if h_gt is None else h_gt["gt_obj_err_mm"],
                "h_first_gt_tilt_deg": "NA" if h_gt is None else h_gt["gt_tilt_deg"],
                "h_first_gt_speed_mm_s": "NA" if h_gt is None else h_gt["gt_speed_mm_s"],
                "p_has_divergence": int(first_p is not None),
                "p_first_tick": "NA" if first_p is None else first_p["tick"],
                "p_first_attempt": "NA" if first_p is None else first_p["attempt_index"],
                "p_first_is_first_place": "NA" if first_p is None else first_p["is_first_place"],
                "p_first_drop_mm": "NA" if first_p is None else first_p["actual_drop_mm"],
                "p_first_gt_support": "NA" if p_gt is None else p_gt["gt_support"],
                "p_first_gt_contact_class": "NA" if p_gt is None else p_gt["gt_contact_class"],
                "p_first_gt_obj_z_mm": "NA" if p_gt is None else p_gt["gt_obj_z_mm"],
                "p_first_gt_obj_err_mm": "NA" if p_gt is None else p_gt["gt_obj_err_mm"],
                "h_potential_rescue_at42": int(first_h is not None and int(lrow["at42"]) == 0),
                "h_exposed_success_at42": int(first_h is not None and int(lrow["at42"]) == 1),
                "h_potential_rescue_J": int(first_h is not None and int(lrow["J"]) == 0),
                "h_exposed_success_J": int(first_h is not None and int(lrow["J"]) == 1),
                "p_potential_rescue_at42": int(first_p is not None and int(lrow["at42"]) == 0),
                "p_exposed_success_at42": int(first_p is not None and int(lrow["at42"]) == 1),
                "p_potential_rescue_J": int(first_p is not None and int(lrow["J"]) == 0),
                "p_exposed_success_J": int(first_p is not None and int(lrow["J"]) == 1),
            }
        )

    write_csv(out_dir / "score_only.csv", score_rows)
    score_sha = hashlib.sha256((out_dir / "score_only.csv").read_bytes()).hexdigest()

    # Summarize upper bounds per split and overall
    def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        n_unknown = sum(1 for r in rows if r["v_exact_parity"] != 1)
        h_div = sum(r["h_has_divergence"] for r in rows)
        p_div = sum(r["p_has_divergence"] for r in rows)
        h_resc = sum(r["h_potential_rescue_at42"] for r in rows)
        h_exp = sum(r["h_exposed_success_at42"] for r in rows)
        h_resc_j = sum(r["h_potential_rescue_J"] for r in rows)
        h_exp_j = sum(r["h_exposed_success_J"] for r in rows)
        p_resc = sum(r["p_potential_rescue_at42"] for r in rows)
        p_exp = sum(r["p_exposed_success_at42"] for r in rows)
        p_resc_j = sum(r["p_potential_rescue_J"] for r in rows)
        p_exp_j = sum(r["p_exposed_success_J"] for r in rows)
        h_same_p = sum(
            1 for r in rows if r["h_has_divergence"] == 1 and r["h_first_p_same_tick"] == 1
        )
        h_p_diff_same_tick = sum(
            1 for r in rows if r["h_has_divergence"] == 1 and r["h_first_p_same_tick"] == 0
        )
        h_unsup = sum(
            1 for r in rows if r["h_has_divergence"] == 1 and r["h_first_gt_support"] != 4
        )
        p_unsup = sum(
            1 for r in rows if r["p_has_divergence"] == 1 and r["p_first_gt_support"] != 4
        )
        h_reb = sum(1 for r in rows if r["h_has_divergence"] == 1 and r["h_first_is_rebound"] == 1)
        return {
            "n_sources": n,
            "v_exact_parity_count": n - n_unknown,
            "unknown_count": n_unknown,
            "v_at42_pass": sum(r["v_at42"] for r in rows),
            "v_at42_fail": sum(1 - r["v_at42"] for r in rows),
            "v_J_pass": sum(r["v_J"] for r in rows),
            "H": {
                "executable_divergence_sources": h_div,
                "first_place_div": sum(
                    1
                    for r in rows
                    if r["h_has_divergence"] == 1 and r["h_first_is_first_place"] == 1
                ),
                "re_place_div": sum(
                    1
                    for r in rows
                    if r["h_has_divergence"] == 1 and r["h_first_is_first_place"] == 0
                ),
                "potential_rescue_at42": h_resc,
                "at42_ceiling_pp": round(100.0 * h_resc / n, 2) if n else 0.0,
                "at42_ceiling_best_pp": round(100.0 * (h_resc + n_unknown) / n, 2) if n else 0.0,
                "at42_ceiling_worst_pp": round(100.0 * h_resc / n, 2) if n else 0.0,
                "exposed_success_at42": h_exp,
                "potential_rescue_J": h_resc_j,
                "J_ceiling_pp": round(100.0 * h_resc_j / n, 2) if n else 0.0,
                "exposed_success_J": h_exp_j,
                "gt_unsupported_at_first_trigger": h_unsup,
                "rebound_at_first_trigger": h_reb,
                "gt_contact_dist": dict(
                    Counter(
                        r["h_first_gt_contact_class"] for r in rows if r["h_has_divergence"] == 1
                    )
                ),
            },
            "P": {
                "executable_divergence_sources": p_div,
                "first_place_div": sum(
                    1
                    for r in rows
                    if r["p_has_divergence"] == 1 and r["p_first_is_first_place"] == 1
                ),
                "re_place_div": sum(
                    1
                    for r in rows
                    if r["p_has_divergence"] == 1 and r["p_first_is_first_place"] == 0
                ),
                "potential_rescue_at42": p_resc,
                "at42_ceiling_pp": round(100.0 * p_resc / n, 2) if n else 0.0,
                "exposed_success_at42": p_exp,
                "potential_rescue_J": p_resc_j,
                "J_ceiling_pp": round(100.0 * p_resc_j / n, 2) if n else 0.0,
                "exposed_success_J": p_exp_j,
                "gt_unsupported_at_first_trigger": p_unsup,
                "gt_contact_dist": dict(
                    Counter(
                        r["p_first_gt_contact_class"] for r in rows if r["p_has_divergence"] == 1
                    )
                ),
            },
            "H_vs_P_at_first_H_tick": {
                "both_release_same_tick": h_same_p,
                "H_releases_P_continues": h_p_diff_same_tick,
                "P_later_triggers_on_H_only": sum(
                    1
                    for r in rows
                    if r["h_has_divergence"] == 1
                    and r["h_first_p_same_tick"] == 0
                    and r["p_has_divergence"] == 1
                ),
            },
        }

    # Special case checks requested in Charter A2: M_016, M_059, T_03, T_08, R44 parents of D_01/03/09/11/15!
    special_ids = {
        "R45_M_016",
        "R45_M_059",
        "R45_T_03",
        "R45_T_08",
        "R45_M_011",
        "R45_M_026",
        "R45_M_029",
        "R45_M_086",
        "R44_G2_018",
        "R44_G2_057",
        "R44_G2_030",
        "R44_G2_110",
        "R44_G2_047",
    }
    special_cases = {}
    for r in score_rows:
        if r["block_id"] in special_ids:
            vrows = votes_by_rid.get(r["run_id"], [])
            # Include all n_completed_down>=2 ticks with both vis_obj_z and gt_obj_z!
            sdir, lrow = lrow_index[r["run_id"]]
            phys = _read_json(sdir / r["run_id"] / "physical.json")
            origin = int(phys["origin_step"])
            st = np.fromfile(sdir / r["run_id"] / "states.bin", dtype="<f8").reshape(-1, 64)
            ticks_detail = []
            for v in vrows:
                if int(v["n_completed_down"]) >= 2:
                    gxy, _ = _effective_goal(r["template"], int(v["tick"]))
                    gt = _gt_state_at_tick(st, origin, int(v["tick"]), gxy)
                    ticks_detail.append(
                        {
                            "tick": v["tick"],
                            "att": v["attempt_index"],
                            "n_down": v["n_completed_down"],
                            "tcp_z": v["tcp_z_mm"],
                            "drop": v["actual_drop_mm"],
                            "vis_obj_z": v["vis_obj_z_mm"],
                            "gt_obj_z": gt["gt_obj_z_mm"],
                            "vis_err": v["vis_obj_err_mm"],
                            "vis_zone": v["vis_zone"],
                            "gt_sup": gt["gt_support"],
                            "gt_cls": gt["gt_contact_class"],
                            "h_vote": v["h_vote_release"],
                            "p_vote": v["p_vote_release"],
                            "reason": v["skip_reason"],
                        }
                    )
            special_cases[r["block_id"]] = {
                "split": r["split"],
                "v_at42": r["v_at42"],
                "v_J": r["v_J"],
                "v_phase": r["v_final_phase"],
                "v_abort": r["v_abort_reason"],
                "h_div": r["h_has_divergence"],
                "p_div": r["p_has_divergence"],
                "ticks_ge2_down": ticks_detail,
            }

    summary = {
        "schema": "rua.r46a.a2_a3_summary.v1",
        "artifacts_sha256": {
            "policy_py": hashlib.sha256(
                (Path(__file__).resolve().parent / "policy.py").read_bytes()
            ).hexdigest(),
            "shadow_votes_csv": shadow_sha,
            "fork_candidates_csv": cand_sha,
            "score_only_csv": score_sha,
        },
        "total_shadow_vote_rows": len(all_votes),
        "splits": {
            "dev_r44_g2": _summarize([r for r in score_rows if r["split"] == "dev_r44_g2"]),
            "retro_r45_m": _summarize([r for r in score_rows if r["split"] == "retro_r45_m"]),
            "retro_r45_t": _summarize([r for r in score_rows if r["split"] == "retro_r45_t"]),
            "all_260_v": _summarize(score_rows),
        },
        "vis_zone_x_height_vs_gt_crosstab": {k: dict(v) for k, v in sorted(vis_crosstab.items())},
        "fork_candidates_summary": {
            "total_selected": len(candidates),
            "by_stratum": dict(Counter(c["stratum"] for c in candidates)),
            "by_stratum_and_delay": dict(
                Counter(f"{c['stratum']}|d{c['delay_ms']}" for c in candidates)
            ),
            "by_split": dict(Counter(c["split"] for c in candidates)),
        },
        "trigger_gt_audit": trigger_gt_audit,
        "special_cases": special_cases,
    }
    (out_dir / "a2_a3_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    out = Path(__file__).resolve().parents[2] / "reports/r46a"
    res = run_a2_a3_pipeline(exp, out)
    print("Artifacts SHA:", json.dumps(res["artifacts_sha256"], indent=2))
    print("\n=== UPPER BOUNDS & DIVERGENCE BY SPLIT ===")
    print(json.dumps(res["splits"], indent=2))
    print("\n=== VIS_ZONE x VIS_OBJ_Z vs GT CROSS-TAB (all >=2 down ticks) ===")
    print(json.dumps(res["vis_zone_x_height_vs_gt_crosstab"], indent=2))
    print("\n=== FORK CANDIDATES (PRE-OUTCOME) ===")
    print(json.dumps(res["fork_candidates_summary"], indent=2))
    print("\n=== SPECIAL CASES (M_016/059, T_03/08, D parents, M_011/026/029/086) ===")
    for k, v in sorted(res["special_cases"].items()):
        print(
            f"  {k} ({v['split']}) at42={v['v_at42']} J={v['v_J']} ph={v['v_phase']} ab={v['v_abort']} h={v['h_div']} p={v['p_div']} ticks_ge2={len(v['ticks_ge2_down'])}"
        )
        for td in v["ticks_ge2_down"]:
            print(
                f"    tk={td['tick']} att={td['att']} nd={td['n_down']} tcpZ={td['tcp_z']} dr={td['drop']} visZ={td['vis_obj_z']} gtZ={td['gt_obj_z']} err={td['vis_err']} z={td['vis_zone']} gtS={td['gt_sup']}({td['gt_cls']}) H={td['h_vote']} P={td['p_vote']} {td['reason']}"
            )
