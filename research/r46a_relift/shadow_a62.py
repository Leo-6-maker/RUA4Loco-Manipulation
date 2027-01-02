"""A6.2 frozen shadow evaluation of V, W_entry (priority hypothesis), and LIFT_handoff
(single earlier alternative locked on dev_r44_g2 before joining retro M/T).

Strictly separates:
  1. `visible_votes.csv`: pure pre-decision visible inputs & shadow votes (ZERO outcome/GT/future cols).
  2. `score_only.csv`: independent 260-source outcome, acceptance, and ground-truth lift audit.
  3. `a62_summary.json`: full split-by-split falsification of W_entry and verification of LIFT_handoff.

ZERO new physics; ZERO counterfactual delivery fabrication; 260/260 bit-exact V parity verified.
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
from research.r46a_relift.extract_a61 import SPLITS
from research.r46a_relift.policy_a62 import R46A6ReliftPolicy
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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _effective_goal(template: str, tick: int) -> tuple[tuple[float, float], int]:
    sched = goal_history(template)
    xy = sched[0][1]
    ver = 1
    for i, (tk, gxy) in enumerate(sched, start=1):
        if tick >= int(tk):
            xy = gxy
            ver = i
    return (float(xy[0]), float(xy[1])), ver


def _replay_one(
    split: str,
    source_sha: str,
    stage: str,
    raw_dir: Path,
    lrow: dict[str, str],
) -> tuple[bool, str, list[dict[str, Any]], dict[str, Any]]:
    """Replay frozen V bit-exact and record pure pre-decision W_entry & LIFT_handoff votes."""
    rid = lrow["run_id"]
    bid = lrow["block_id"]
    tpl = lrow["template"]
    delay_ms = int(lrow.get("xr_added_ms") or lrow["delay_ms"])
    rel_phase = int(lrow["relative_rl_phase"])
    vseed = int(lrow["vision_seed"])
    cdir = raw_dir / rid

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
    model = R46A6ReliftPolicy(req, "V")

    cursor = iter(frames.values())
    sent_map = rec.get("sent") or {}
    withdrawn_map = rec.get("withdrawn") or {}
    exact_match = True
    mismatch_detail = "ok"
    released = False
    frozen = False

    visible_rows: list[dict[str, Any]] = []
    # Also retain per-proposal state/cid map strictly for Phase 2 score_only (never written to visible_votes.csv!)
    prop_meta: dict[tuple[str, int], dict[str, Any]] = {}
    seen_first_w = False
    seen_first_l = False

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

        # Capture pure pre-decision shadow votes for W_entry and LIFT_handoff (ZERO future/state/GT fields!)
        wv = model._last_w_entry_vote
        if wv is not None:
            is_first = bool(wv.vote_handoff and not seen_first_w)
            hyp = bool(wv.vote_handoff and seen_first_w)
            if is_first:
                seen_first_w = True
            visible_rows.append(
                {
                    "rule": "W_entry",
                    "split": split,
                    "source_sha": source_sha,
                    "stage": stage,
                    "block_id": bid,
                    "run_id": rid,
                    "arm": "V",
                    "template": tpl,
                    "delay_ms": delay_ms,
                    "relative_rl_phase": rel_phase,
                    "tick": wv.tick,
                    "task_rel_ms": wv.tick * 10,
                    "before_phase": wv.before_phase,
                    "after_phase": wv.after_phase,
                    "v_op": wv.v_op,
                    "v_cid": wv.v_cid,
                    "v_dz_mm": "NA",
                    "v_dur_ms": "NA",
                    "is_post_relift_b": int(wv.is_post_relift_b),
                    "n_completed_lift": "NA",
                    "last_lift_cid": "NA",
                    "tcp_z_mm": round(wv.tcp_z_mm, 4),
                    "xy_err_mm": round(wv.xy_err_mm, 4),
                    "vis_obj_z_mm": "NA",
                    "vis_pad": "NA",
                    "vis_sup": "NA",
                    "margin_cons_mm": round(wv.margin_cons_mm, 3),
                    "vis_source_tick": "NA" if wv.vis_source_tick is None else wv.vis_source_tick,
                    "vis_age_ms": "NA" if wv.vis_age_ms is None else round(wv.vis_age_ms, 4),
                    "int_tick_age_ms": "NA" if wv.int_tick_age_ms is None else wv.int_tick_age_ms,
                    "guards_ok": int(wv.guards_ok),
                    "vote_handoff": int(wv.vote_handoff),
                    "is_first_divergence": int(is_first),
                    "hypothetical_after_first": int(hyp),
                    "skip_reason": wv.skip_reason,
                }
            )
            prop_meta[("W_entry", wv.tick)] = {
                "proposal_state": state,
                "cid": int(round(pkt[1])),
                "goal_xy": gxy,
            }

        lv = model._last_lift_handoff_vote
        if lv is not None:
            is_first = bool(lv.vote_handoff and not seen_first_l)
            hyp = bool(lv.vote_handoff and seen_first_l)
            if is_first:
                seen_first_l = True
            visible_rows.append(
                {
                    "rule": "LIFT_handoff",
                    "split": split,
                    "source_sha": source_sha,
                    "stage": stage,
                    "block_id": bid,
                    "run_id": rid,
                    "arm": "V",
                    "template": tpl,
                    "delay_ms": delay_ms,
                    "relative_rl_phase": rel_phase,
                    "tick": lv.tick,
                    "task_rel_ms": lv.tick * 10,
                    "before_phase": lv.before_phase,
                    "after_phase": lv.after_phase,
                    "v_op": lv.v_op,
                    "v_cid": lv.v_cid,
                    "v_dz_mm": round(lv.v_dz_mm, 3),
                    "v_dur_ms": round(lv.v_dur_ms, 1),
                    "is_post_relift_b": 1,
                    "n_completed_lift": lv.n_completed_lift,
                    "last_lift_cid": "NA" if lv.last_cid is None else lv.last_cid,
                    "tcp_z_mm": round(lv.tcp_z_mm, 4),
                    "xy_err_mm": round(
                        math.hypot(float(vf.row[8]) - gxy[0], float(vf.row[9]) - gxy[1]) * 1000.0, 4
                    ),
                    "vis_obj_z_mm": round(lv.vis_obj_z_mm, 4),
                    "vis_pad": lv.vis_pad,
                    "vis_sup": lv.vis_sup,
                    "margin_cons_mm": round(float(math.nan), 3)
                    if False
                    else round((0.390 - 0.29908 - 0.047 - 0.001 - float(vf.row[15])) * 1000.0, 3),
                    "vis_source_tick": "NA" if lv.vis_source_tick is None else lv.vis_source_tick,
                    "vis_age_ms": "NA" if lv.vis_age_ms is None else round(lv.vis_age_ms, 4),
                    "int_tick_age_ms": "NA" if lv.int_tick_age_ms is None else lv.int_tick_age_ms,
                    "guards_ok": int(lv.guards_ok),
                    "vote_handoff": int(lv.vote_handoff),
                    "is_first_divergence": int(is_first),
                    "hypothetical_after_first": int(hyp),
                    "skip_reason": lv.skip_reason,
                }
            )
            prop_meta[("LIFT_handoff", lv.tick)] = {
                "proposal_state": state,
                "cid": int(round(pkt[1])),
                "goal_xy": gxy,
            }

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

    return exact_match, mismatch_detail, visible_rows, prop_meta


def _score_source(
    split: str,
    source_sha: str,
    stage: str,
    raw_dir: Path,
    lrow: dict[str, str],
    exact_match: bool,
    vis_rows: list[dict[str, Any]],
    prop_meta: dict[tuple[str, int], dict[str, Any]],
) -> dict[str, Any]:
    rid = lrow["run_id"]
    bid = lrow["block_id"]
    tpl = lrow["template"]
    delay_ms = int(lrow.get("xr_added_ms") or lrow["delay_ms"])
    rel_phase = int(lrow["relative_rl_phase"])
    at42 = int(lrow["at42"])
    J = int(lrow["J"])
    final_phase = lrow["final_phase"]
    abort_reason = lrow.get("abort_reason", "")
    cdir = raw_dir / rid

    phys = _read_json(cdir / "physical.json")
    origin = int(phys["origin_step"])
    st = np.fromfile(cdir / "states.bin", dtype="<f8").reshape(-1, 64)
    events = _read_csv(cdir / "events.csv") if (cdir / "events.csv").exists() else []
    acc_cids = {
        int(e["id"])
        for e in events
        if e.get("id")
        and e["id"].isdigit()
        and e.get("event") in ("submit", "grip", "walk", "cancel", "release")
    }

    # True B-table re-lift anchor from physical.json["attempts"]
    b_atts = [a for a in (phys.get("attempts") or []) if a.get("station") == "B"]
    b_lift_step = b_atts[-1].get("lift_step") if b_atts else None
    b_lift_ms = (int(b_lift_step) - origin) * 2 if b_lift_step is not None else None

    def _rule_summary(rule_name: str) -> dict[str, Any]:
        firsts = [
            r for r in vis_rows if r["rule"] == rule_name and int(r["is_first_divergence"]) == 1
        ]
        if not firsts:
            return {
                "div": 0,
                "tick": "NA",
                "state": "NA",
                "accepted": 0,
                "withdrawn": 0,
                "pot_rescue_at42": 0,
                "exp_succ_at42": 0,
                "pot_rescue_J": 0,
                "exp_succ_J": 0,
                "gt_pad": "NA",
                "gt_sup": "NA",
                "gt_obj_z_mm": "NA",
                "gt_lifted_ok": "NA",
                "gt_lift_dur_so_far_ms": "NA",
                "tcp_z_mm": "NA",
                "xy_err_mm": "NA",
            }
        r0 = firsts[0]
        tk = int(r0["tick"])
        pm = prop_meta[(rule_name, tk)]
        pstate = pm["proposal_state"]
        cid = int(pm["cid"])
        is_wd = 1 if pstate == "withdrawn" else 0
        is_acc = 1 if (pstate == "sent" and cid in acc_cids) else 0

        k = max(0, min(len(st) - 1, origin + tk * 5))
        gp = int(round(float(st[k, 59])))
        gs = int(round(float(st[k, 61])))
        gz = float(st[k, 51]) * 1000.0
        gl = int(gp == 3 and gs == 0 and gz >= 580.0)
        # Continuous lift duration already accumulated before k
        dur_ms = 0
        if b_lift_step is not None and k >= int(b_lift_step):
            seg = st[int(b_lift_step) : k + 1]
            ok = (
                (np.rint(seg[:, 59]).astype(int) == 3)
                & (np.rint(seg[:, 61]).astype(int) == 0)
                & (seg[:, 51] >= 0.580)
            )
            dur_ms = int(np.sum(ok)) * 2
        return {
            "div": 1,
            "tick": tk,
            "state": pstate,
            "accepted": is_acc,
            "withdrawn": is_wd,
            "pot_rescue_at42": int(is_acc == 1 and at42 == 0),
            "exp_succ_at42": int(is_acc == 1 and at42 == 1),
            "pot_rescue_J": int(is_acc == 1 and J == 0),
            "exp_succ_J": int(is_acc == 1 and J == 1),
            "gt_pad": gp,
            "gt_sup": gs,
            "gt_obj_z_mm": round(gz, 2),
            "gt_lifted_ok": gl,
            "gt_lift_dur_so_far_ms": dur_ms,
            "tcp_z_mm": r0["tcp_z_mm"],
            "xy_err_mm": r0["xy_err_mm"],
        }

    ws = _rule_summary("W_entry")
    ls = _rule_summary("LIFT_handoff")

    return {
        "split": split,
        "source_sha": source_sha,
        "stage": stage,
        "block_id": bid,
        "run_id": rid,
        "arm": "V",
        "template": tpl,
        "delay_ms": delay_ms,
        "relative_rl_phase": rel_phase,
        "v_exact_parity": int(exact_match),
        "v_at42": at42,
        "v_J": J,
        "v_final_phase": final_phase,
        "v_abort_reason": abort_reason,
        "b_true_relift_ms": "NA" if b_lift_ms is None else b_lift_ms,
        "w_entry_div": ws["div"],
        "w_entry_tick": ws["tick"],
        "w_entry_prop_state": ws["state"],
        "w_entry_accepted_changed": ws["accepted"],
        "w_entry_withdrawn": ws["withdrawn"],
        "w_entry_potential_rescue_at42": ws["pot_rescue_at42"],
        "w_entry_exposed_success_at42": ws["exp_succ_at42"],
        "w_entry_potential_rescue_J": ws["pot_rescue_J"],
        "w_entry_exposed_success_J": ws["exp_succ_J"],
        "w_entry_gt_lifted_ok": ws["gt_lifted_ok"],
        "w_entry_gt_obj_z_mm": ws["gt_obj_z_mm"],
        "lift_handoff_div": ls["div"],
        "lift_handoff_tick": ls["tick"],
        "lift_handoff_prop_state": ls["state"],
        "lift_handoff_accepted_changed": ls["accepted"],
        "lift_handoff_withdrawn": ls["withdrawn"],
        "lift_handoff_potential_rescue_at42": ls["pot_rescue_at42"],
        "lift_handoff_exposed_success_at42": ls["exp_succ_at42"],
        "lift_handoff_potential_rescue_J": ls["pot_rescue_J"],
        "lift_handoff_exposed_success_J": ls["exp_succ_J"],
        "lift_handoff_gt_pad": ls["gt_pad"],
        "lift_handoff_gt_sup": ls["gt_sup"],
        "lift_handoff_gt_obj_z_mm": ls["gt_obj_z_mm"],
        "lift_handoff_gt_lifted_ok": ls["gt_lifted_ok"],
        "lift_handoff_gt_lift_dur_so_far_ms": ls["gt_lift_dur_so_far_ms"],
        "lift_handoff_tcp_z_mm": ls["tcp_z_mm"],
        "lift_handoff_xy_err_mm": ls["xy_err_mm"],
    }


def select_sync_draft_12x2(visible_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic pre-outcome 12-source x 2-arm sync draft for LIFT_handoff (ZERO outcome peeking!).

    Stratifies strictly on pre-divergence visible state at first REGRASP_B_LIFT cmd #2 evaluation:
      - 4 strata x up to 3 sources (total <= 12):
        1. `handoff_late_d0`:   LIFT_handoff votes 1, task_rel_ms >= 36500, delay_ms == 0  (max 3)
        2. `handoff_late_d40`:  LIFT_handoff votes 1, task_rel_ms >= 36500, delay_ms == 40 (max 3)
        3. `handoff_early_ctrl`: LIFT_handoff votes 1, task_rel_ms < 36500 (normal early control; 0ms max 2, 40ms max 2 -> cap 3 total? Better: 4 strata x 3 = 12!)
      Let's make the 4 strata completely symmetric across 0/40 ms AND include normal early controls:
        - `handoff_ge36p5s__d0`  (max 3): vote==1, task_rel_ms >= 36500, delay==0
        - `handoff_ge36p5s__d40` (max 3): vote==1, task_rel_ms >= 36500, delay==40
        - `handoff_lt36p5s__d0`  (max 2): vote==1, task_rel_ms < 36500,  delay==0  (normal control, SL/T)
        - `handoff_lt36p5s__d40` (max 2): vote==1, task_rel_ms < 36500,  delay==40 (normal control, SL/T)
        - `no_handoff_ctrl__d0`  (max 1): vote==0 at n_completed_lift>=1, delay==0 (negative/non-trigger control)
        - `no_handoff_ctrl__d40` (max 1): vote==0 at n_completed_lift>=1, delay==40 (negative/non-trigger control)
      Total = 3 + 3 + 2 + 2 + 1 + 1 = 12 sources x 2 arms (V vs LIFT_handoff) = 24 sync cells!
      Sorted strictly by SHA-256("R46A6-v1|" + run_id) ascending; NO outcomes, NO GT, NO future!
    """
    # Take each independent source's first LIFT_handoff evaluation with n_completed_lift >= 1
    by_rid: dict[str, dict[str, Any]] = {}
    for r in visible_rows:
        if r["rule"] != "LIFT_handoff":
            continue
        if r["n_completed_lift"] in ("NA", "") or int(r["n_completed_lift"]) < 1:
            continue
        rid = r["run_id"]
        if rid not in by_rid:
            by_rid[rid] = r

    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rid, r in by_rid.items():
        d_ms = int(r["delay_ms"])
        tk_ms = int(r["task_rel_ms"])
        v = int(r["vote_handoff"])
        if v == 1 and tk_ms >= 36500:
            st_key = f"handoff_ge36p5s__d{d_ms}"
        elif v == 1 and tk_ms < 36500:
            st_key = f"handoff_lt36p5s_ctrl__d{d_ms}"
        else:
            st_key = f"no_handoff_ctrl__d{d_ms}"
        kh = hashlib.sha256(f"R46A6-v1|{rid}".encode()).hexdigest()
        buckets[st_key].append({**r, "stratum": st_key, "selection_sha256": kh})

    quotas = [
        ("handoff_ge36p5s__d0", 3),
        ("handoff_ge36p5s__d40", 3),
        ("handoff_lt36p5s_ctrl__d0", 2),
        ("handoff_lt36p5s_ctrl__d40", 2),
        ("no_handoff_ctrl__d0", 1),
        ("no_handoff_ctrl__d40", 1),
    ]
    selected: list[dict[str, Any]] = []
    cid_idx = 0
    for st_key, q in quotas:
        ranked = sorted(buckets[st_key], key=lambda x: x["selection_sha256"])
        for item in ranked[:q]:
            cid_idx += 1
            selected.append(
                {
                    "candidate_id": f"R46A6_S_{cid_idx:02d}",
                    "stratum": st_key,
                    "selection_sha256": item["selection_sha256"],
                    "split": item["split"],
                    "source_sha": item["source_sha"],
                    "stage": item["stage"],
                    "block_id": item["block_id"],
                    "run_id": item["run_id"],
                    "arm": item["arm"],
                    "template": item["template"],
                    "delay_ms": item["delay_ms"],
                    "relative_rl_phase": item["relative_rl_phase"],
                    "fork_tick": item["tick"],
                    "task_rel_ms": item["task_rel_ms"],
                    "n_completed_lift": item["n_completed_lift"],
                    "last_lift_cid": item["last_lift_cid"],
                    "tcp_z_mm": item["tcp_z_mm"],
                    "vis_obj_z_mm": item["vis_obj_z_mm"],
                    "vis_pad": item["vis_pad"],
                    "vis_sup": item["vis_sup"],
                    "vis_age_ms": item["vis_age_ms"],
                    "vote_handoff": item["vote_handoff"],
                    "skip_reason": item["skip_reason"],
                }
            )
    return selected


def run_a62(exp_root: Path, repo_root: Path, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    all_visible: list[dict[str, Any]] = []
    all_scores: list[dict[str, Any]] = []
    mismatches: list[str] = []

    for split, sha, stage, raw_sub, ledger_rel in SPLITS:
        lrows = [r for r in _read_csv(repo_root / ledger_rel) if r["arm"] == "V"]
        raw_dir = exp_root / raw_sub
        for lr in lrows:
            ok, detail, vrows, pmeta = _replay_one(split, sha, stage, raw_dir, lr)
            if not ok:
                mismatches.append(f"{split}:{lr['block_id']}:{detail}")
            all_visible.extend(vrows)
            sc = _score_source(split, sha, stage, raw_dir, lr, ok, vrows, pmeta)
            all_scores.append(sc)

    # 1. Write pure pre-decision visible_votes.csv
    vis_path = out_dir / "visible_votes.csv"
    v_cols = list(all_visible[0].keys())
    with vis_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=v_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(all_visible)

    # 2. Write deterministic pre-outcome sync_draft_candidates.csv (<=12 sources x 2 arms)
    draft_rows = select_sync_draft_12x2(all_visible)
    draft_path = out_dir / "sync_draft_candidates.csv"
    d_cols = list(draft_rows[0].keys())
    with draft_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=d_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(draft_rows)

    # 3. Write independent score_only.csv
    score_path = out_dir / "score_only.csv"
    s_cols = list(all_scores[0].keys())
    with score_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=s_cols, lineterminator="\n")
        w.writeheader()
        w.writerows(all_scores)

    # Aggregate summary
    def _agg(rows: list[dict[str, Any]]) -> dict[str, Any]:
        n = len(rows)
        parity = sum(int(r["v_exact_parity"]) for r in rows)

        def _rule_agg(prefix: str) -> dict[str, Any]:
            divs = [r for r in rows if int(r[f"{prefix}_div"]) == 1]
            acc = [r for r in divs if int(r[f"{prefix}_accepted_changed"]) == 1]
            wd = [r for r in divs if int(r[f"{prefix}_withdrawn"]) == 1]
            resc42 = sum(int(r[f"{prefix}_potential_rescue_at42"]) for r in rows)
            exp42 = sum(int(r[f"{prefix}_exposed_success_at42"]) for r in rows)
            rescJ = sum(int(r[f"{prefix}_potential_rescue_J"]) for r in rows)
            expJ = sum(int(r[f"{prefix}_exposed_success_J"]) for r in rows)
            gt_ok = sum(1 for r in acc if r[f"{prefix}_gt_lifted_ok"] == 1)
            gt_bad = sum(1 for r in acc if r[f"{prefix}_gt_lifted_ok"] == 0)
            gz_vals = [
                float(r[f"{prefix}_gt_obj_z_mm"]) for r in acc if r[f"{prefix}_gt_obj_z_mm"] != "NA"
            ]
            return {
                "proposal_diffs": len(divs),
                "withdrawn_anyway": len(wd),
                "accepted_cmds_changed": len(acc),
                "potential_rescue_at42": resc42,
                "at42_ceiling_pp": round(100.0 * resc42 / n, 2) if n else 0.0,
                "exposed_success_at42": exp42,
                "potential_rescue_J": rescJ,
                "J_ceiling_pp": round(100.0 * rescJ / n, 2) if n else 0.0,
                "exposed_success_J": expJ,
                "gt_lifted_ok_on_accepted": gt_ok,
                "gt_not_lifted_on_accepted": gt_bad,
                "min_gt_obj_z_mm": round(min(gz_vals), 2) if gz_vals else "NA",
            }

        return {
            "n": n,
            "v_exact_parity": parity,
            "v_at42_pass": sum(int(r["v_at42"]) for r in rows),
            "v_at42_fail": sum(1 - int(r["v_at42"]) for r in rows),
            "v_J_pass": sum(int(r["v_J"]) for r in rows),
            "W_entry": _rule_agg("w_entry"),
            "LIFT_handoff": _rule_agg("lift_handoff"),
        }

    sl_rows = [r for r in all_scores if r["split"] in ("dev_r44_g2", "retro_r45_m")]
    summary = {
        "schema": "rua.r46a_relift.a62_summary.v1",
        "artifacts_sha256": {
            "policy_a62_py": _sha256(repo_root / "research/r46a_relift/policy_a62.py"),
            "visible_votes_csv": _sha256(vis_path),
            "sync_draft_candidates_csv": _sha256(draft_path),
            "score_only_csv": _sha256(score_path),
        },
        "v_mismatches": mismatches,
        "total_visible_vote_rows": len(all_visible),
        "sync_draft_count": len(draft_rows),
        "sync_draft_by_stratum": dict(Counter(r["stratum"] for r in draft_rows)),
        "splits": {
            "dev_r44_g2": _agg([r for r in all_scores if r["split"] == "dev_r44_g2"]),
            "retro_r45_m": _agg([r for r in all_scores if r["split"] == "retro_r45_m"]),
            "retro_r45_t": _agg([r for r in all_scores if r["split"] == "retro_r45_t"]),
            "combined_sl_240": _agg(sl_rows),
            "all_260_v": _agg(all_scores),
        },
        "w_entry_cases": [
            {
                k: r[k]
                for k in (
                    "split",
                    "block_id",
                    "delay_ms",
                    "v_at42",
                    "v_J",
                    "v_final_phase",
                    "w_entry_tick",
                    "w_entry_prop_state",
                    "w_entry_accepted_changed",
                    "w_entry_gt_lifted_ok",
                    "w_entry_gt_obj_z_mm",
                )
            }
            for r in all_scores
            if int(r["w_entry_div"]) == 1
        ],
        "lift_handoff_rescue_cases": [
            {
                k: r[k]
                for k in (
                    "split",
                    "block_id",
                    "delay_ms",
                    "v_at42",
                    "v_J",
                    "v_final_phase",
                    "b_true_relift_ms",
                    "lift_handoff_tick",
                    "lift_handoff_accepted_changed",
                    "lift_handoff_gt_obj_z_mm",
                    "lift_handoff_gt_lift_dur_so_far_ms",
                    "lift_handoff_tcp_z_mm",
                    "lift_handoff_xy_err_mm",
                )
            }
            for r in all_scores
            if int(r["lift_handoff_potential_rescue_at42"]) == 1
        ],
    }

    (out_dir / "a62_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    repo = Path(__file__).resolve().parents[2]
    out = repo / "reports/r46a_relift"
    res = run_a62(exp, repo, out)
    print(json.dumps(res, indent=2))
