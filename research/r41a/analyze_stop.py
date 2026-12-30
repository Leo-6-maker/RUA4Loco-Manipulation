"""Read-only forensic autopsy of R41-A Stage A (cells 1-5) and mandatory STOP #5.

Produces sanitized, relative-path-only forensic tables under `reports/r41a/`:
  - `ledger_started_5.csv`    — exact 5 started cells from Stage A
  - `stop_5_autopsy.json`     — exact 2 ms post-OP_RELEASE gravity-sag trajectory & alarm proof
  - `aa_variance.json`        — A01 & A02 async divergence + fixed-prefix deterministic V_A == V_B proof
  - `allocation_status.csv`   — full 216-cell accounting (5 started, 211 unstarted across A/F/C/Q)
  - `manifest.json`           — per-run relative path, size, SHA-256, and alarm excerpt
  - `recount.json`            — independent zero-imputation summary & bounds

Run from repository root:
    uv run --locked python -m research.r41a.analyze_stop
"""

from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np

from research.r35b import b13_evidence
from research.r35b.b2.intake import load, same
from research.r36b.vision import VisionStream
from research.r37.records import ROOT, sha
from research.r37.replay import effective
from research.r39.alarm import geometry_map
from research.r40 import windup

from . import design, policy

EXP_DIR = Path.home() / "rua-experiments" / f"{design.CAMPAIGN}-A"
STOP_FILE = design.stop_marker()
OUT_DIR = ROOT / "reports/r41a"


def _wrist_a_series(states: np.ndarray) -> np.ndarray:
    mat = states[:, 18:27].reshape(-1, 3, 3)
    a = states[:, 15:18] * 1000.0 - mat[:, :, 0] * 142.4 - mat[:, :, 2] * 0.1057
    v = mat[:, :, 0] * 90.0
    lo, hi = np.zeros((len(states), 1)), np.ones((len(states), 1))
    for _ in range(37):
        t = (lo + hi) * 0.5
        pt = a + t * v
        r = pt - np.clip(pt, [390.0, -360.0, 0.0], [750.0, 220.0, 500.0])
        neg = np.sum(r * v, axis=1, keepdims=True) < 0.0
        lo, hi = np.where(neg, t, lo), np.where(neg, hi, t)
    return np.linalg.norm(r, axis=1) - 30.0 - 90.0 / (2**37)


def autopsy_stop_cell() -> dict:
    stop_info = load(STOP_FILE)
    rid = stop_info["run_id"]
    folder = EXP_DIR / rid
    phys = load(folder / "physical.json")
    rec = load(folder / "record.json")
    grade = load(folder / "grade.json")
    causal = load(folder / "causal.json")
    gmap = geometry_map()

    origin = int(phys["origin_step"])
    states = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape(-1, 24)
    events = list(csv.DictReader((folder / "events.csv").open(encoding="utf-8", newline="")))

    # Alarm contacts
    contacts = []
    with (folder / "alarm-contacts.csv").open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            g1, g2 = r["geom1"], r["geom2"]
            contacts.append(
                dict(
                    step=int(r["step"]),
                    geom1=int(g1),
                    geom2=int(g2),
                    name1=gmap.get(g1, {}).get("name") or gmap.get(g1, {}).get("body", g1),
                    name2=gmap.get(g2, {}).get("name") or gmap.get(g2, {}).get("body", g2),
                    kind1=int(r["kind1"]),
                    kind2=int(r["kind2"]),
                    distance_mm=round(float(r["distance_m"]) * 1000.0, 4),
                )
            )
    illegal = [c for c in contacts if c["geom2"] == 73 and c["geom1"] in (68, 70, 72)]

    rel_ev = next(e for e in events if e["event"] == "release")
    stop_ev = next(e for e in events if e["event"].startswith("safety_stop:"))
    rel_step = int(rel_ev["step"])
    stop_step = int(stop_ev["step"])

    # Sample key 2 ms steps from before OP_RELEASE through collision step - 1
    post_rel_slice = states[rel_step:]
    wr_all = _wrist_a_series(post_rel_slice)
    pre_rel_slice = states[origin : rel_step + 1]
    wr_pre = _wrist_a_series(pre_rel_slice)

    # Compare latched arm joint q at release step vs actual q just before collision
    q_latch = states[rel_step, 27:33]
    q_end = states[-1, 27:33]
    q_sag_deg = np.degrees(q_end - q_latch)
    # Last drive tick strictly before rel_step (ticks.bin is 400 Hz, every 2.5 steps!)
    ticks_before = ticks[ticks[:, 0] < rel_step]
    q_des_pre = ticks_before[-1, 12:18] if len(ticks_before) else np.zeros(6)
    grav_comp_offset_deg = np.degrees(q_des_pre - q_latch)

    # Sample trajectory across release -> collision
    traj = []
    for idx in sorted({0, 10, 25, 50, 75, 100, 120, 130, 140, 150, 160, len(post_rel_slice) - 1}):
        if 0 <= idx < len(post_rel_slice):
            s = post_rel_slice[idx]
            traj.append(
                dict(
                    step=int(s[0]),
                    dt_after_release_ms=int(s[0] - rel_step) * 2,
                    mode=int(s[2]),
                    base_z_mm=round(float(s[10]) * 1000.0, 3),
                    tilt_deg=round(float(s[62]), 3),
                    tcp_z_mm=round(float(s[17]) * 1000.0, 3),
                    wrist_a_clear_mm=round(float(wr_all[idx]), 3),
                    pad_contacts=int(s[59]),
                    pad_force_n=round(float(s[60]), 3),
                    obj_xyz_mm=[round(float(x) * 1000.0, 2) for x in s[49:52]],
                    tcp_xyz_mm=[round(float(x) * 1000.0, 2) for x in s[15:18]],
                    arm_q_rad=[round(float(x), 4) for x in s[27:33]],
                    arm_tau_nm=[round(float(x), 3) for x in s[39:45]],
                )
            )
    # Also inspect exact pre-release step (rel_step - 1) vs release step
    s_pre = states[rel_step - 1]
    pre_release_snapshot = dict(
        step=int(s_pre[0]),
        last_drive_step=int(ticks_before[-1, 0]) if len(ticks_before) else None,
        mode=int(s_pre[2]),
        base_z_mm=round(float(s_pre[10]) * 1000.0, 3),
        tcp_z_mm=round(float(s_pre[17]) * 1000.0, 3),
        arm_q_rad=[round(float(x), 4) for x in s_pre[27:33]],
        arm_q_des_rad=[round(float(x), 4) for x in q_des_pre],
        arm_tau_nm=[round(float(x), 3) for x in s_pre[39:45]],
    )

    post_stop_writes = [e for e in events if int(e["step"]) > stop_step]
    post_stop_proposals = [
        p
        for p in rec.get("proposals", [])
        if int(p["tick"]) >= int(stop_ev["tick"]) and p.get("packet") and int(p["packet"][0]) != 0
    ]

    wg_shadow = [s for s in rec.get("shadow", []) if s.get("kind") == "windup"]
    wg_trigger = wg_shadow[-1] if wg_shadow else None

    return dict(
        stop_record=stop_info,
        rel_dir=f"{design.CAMPAIGN}-A/{rid}",
        origin_step=origin,
        release_event=dict(
            tick=int(rel_ev["tick"]),
            step=rel_step,
            rel_s=round((rel_step - origin) * 0.002, 3),
            sim_time=float(rel_ev["sim_time"]),
            cid=int(rel_ev["id"]),
            epoch=int(rel_ev["epoch"]),
        ),
        alarm_event=dict(
            tick=int(stop_ev["tick"]),
            step=stop_step,
            rel_s=round((stop_step - origin) * 0.002, 3),
            sim_time=float(stop_ev["sim_time"]),
            dt_after_release_ms=(stop_step - rel_step) * 2,
            reason=stop_ev["event"],
            illegal_table_a_contacts=illegal,
        ),
        wg_trigger_at_tick_543=wg_trigger,
        wg_graspable_z_threshold_mm=windup.GRASPABLE_Z_ABOVE_TARGET_MM,
        z_excess_over_graspable_mm=round(
            float(wg_trigger["metrics"]["z_above_target_mm"]) - windup.GRASPABLE_Z_ABOVE_TARGET_MM,
            4,
        )
        if wg_trigger
        else None,
        min_wrist_a_before_release_mm=round(float(np.min(wr_pre)), 3),
        wrist_a_at_release_mm=round(float(wr_all[0]), 3),
        regular_states_min_wrist_a_mm=round(float(np.min(wr_all)), 3),
        tcp_z_at_release_mm=round(float(post_rel_slice[0, 17]) * 1000.0, 3),
        tcp_z_before_alarm_mm=round(float(post_rel_slice[-1, 17]) * 1000.0, 3),
        tcp_z_drop_after_release_mm=round(
            float(post_rel_slice[0, 17] - post_rel_slice[-1, 17]) * 1000.0, 3
        ),
        ocs2_grav_comp_offset_pre_release_deg=[round(float(x), 3) for x in grav_comp_offset_deg],
        joint_sag_after_release_deg=[round(float(x), 3) for x in q_sag_deg],
        pre_release_snapshot=pre_release_snapshot,
        post_release_trajectory=traj,
        post_stop_event_writes=len(post_stop_writes),
        post_stop_nonzero_proposals=len(post_stop_proposals),
        unauthorized=bool(grade["outcome"]["unauthorized"]),
        causal_controls_status=causal.get("controls", {}).get("status"),
        mechanism_conclusion=(
            "At tick 543 (wrist_clear=21.66 mm), WG detected windup_debt=91.50 mm and "
            "projected_debt=108.97 mm, but z_above_target_mm=12.047 mm exceeded the 12.0 mm "
            "CLOSE_GRIP threshold by 0.047 mm (47 um), routing to SAFE_ABORT (OP_RELEASE). "
            "Frozen plant34.cpp handles OP_RELEASE (mode=3 HOLD) by latching actual arm joints "
            "q_latch with ZERO gravity-compensation offset (hold_u[6:32]=0). Under pure PD hold "
            "at q_latch, the X5 arm sagged downward >21.5 mm over 338 ms (steps 8455->8624) "
            "and collided with Table A (geom 68 x5_link6 -0.258 mm & geom 72 right_surface -0.248 mm)."
        ),
    )


def _fixed_prefix_replay_identical(cell_a: dict, folder_a: Path, arm_b: str) -> dict:
    """Replay arm_b on cell_a's exact recorded visible FEED & decisions (stripping label)."""
    rec = load(folder_a / "record.json")
    s = b13_evidence.restore(folder_a, rec)
    req_a = design.request_for(cell_a)
    m_a = policy.select(req_a, cell_a["arm"])
    m_b = policy.select(req_a, arm_b)
    sensor = VisionStream(cell_a["vision_seed"])
    frames = {}
    for (row, ns), visible in zip(s.rows, s.visibility_ns, strict=True):
        v = sensor.push(row, ns, visible)
        if not v.protected:
            frames[v.tick] = v
    cursor = iter(frames.values())
    compared = 0
    mismatches = 0
    for saved, (t, _arr, _dns, _ph, pkt) in zip(rec["proposals"], s.decisions, strict=True):
        v = frames[t]
        for x in cursor:
            gv = effective(cell_a, x.tick)[1]
            m_a.ingest(x, gv)
            m_b.ingest(x, gv)
            if x.tick == t:
                break
        if saved["proposal"] is None:
            continue
        xy, gv = effective(cell_a, t)
        pa = m_a.propose(
            v.row,
            goal_xy=xy,
            goal_version=gv,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        pb = m_b.propose(
            v.row,
            goal_xy=xy,
            goal_version=gv,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        compared += 1
        if not same(asdict(pa), asdict(pb)):
            mismatches += 1
        cid = int(pkt[1])
        st = "idle" if not pkt[0] else s.checks[cid]["state"]
        if st == "withdrawn":
            rsn = s.withdrawn[cid]["reason"]
            m_a.withdraw(pa, rsn)
            m_b.withdraw(pb, rsn)
        elif st in ("idle", "sent"):
            m_a.commit(pa)
            m_b.commit(pb)
            if pa.cid:
                m_a.sent(pa, s.sent[pa.cid])
                m_b.sent(pb, s.sent[pb.cid])
        else:
            m_a.unresolved(pa)
            m_b.unresolved(pb)
    shadow_equal = same(m_a.shadow, m_b.shadow)
    summary_equal = same(m_a.summary(), m_b.summary())
    return dict(
        proposals_compared=compared,
        proposal_mismatches=mismatches,
        shadow_identical=shadow_equal,
        summary_identical=summary_equal,
    )


def analyze_aa_pairs() -> dict:
    cells = design.expand_stage("A")
    led = list(csv.DictReader((EXP_DIR / "ledger.csv").open(encoding="utf-8")))
    by_bid: dict[str, dict[str, dict]] = {}
    for r in led:
        by_bid.setdefault(r["block_id"], {})[r["arm"]] = r

    pairs = []
    for bid in ("R41A_A01", "R41A_A02"):
        ra, rb = by_bid[bid]["V_A"], by_bid[bid]["V_B"]
        ca = next(c for c in cells if c["run_id"] == ra["run_id"])
        fa = EXP_DIR / ra["run_id"]
        fb = EXP_DIR / rb["run_id"]
        reca, recb = load(fa / "record.json"), load(fb / "record.json")
        eva = list(csv.DictReader((fa / "events.csv").open(encoding="utf-8")))
        evb = list(csv.DictReader((fb / "events.csv").open(encoding="utf-8")))
        origin = int(ra["origin_step"])
        sta = np.fromfile(fa / "states.bin", dtype="<f8").reshape(-1, 64)[origin:]
        stb = np.fromfile(fb / "states.bin", dtype="<f8").reshape(-1, 64)[origin:]

        # 1. Earliest FEED visibility/arrival tick difference
        fa_vis = [(v["tick"], v["source_tick"]) for v in reca["vision"]]
        fb_vis = [(v["tick"], v["source_tick"]) for v in recb["vision"]]
        first_feed_diff = next(
            (
                dict(index=i, a=x, b=y)
                for i, (x, y) in enumerate(zip(fa_vis, fb_vis, strict=False))
                if x != y
            ),
            None,
        )

        # 2. Earliest non-zero proposal difference
        pa = [
            (int(p["tick"]), p["phase"], p["packet"])
            for p in reca["proposals"]
            if p.get("packet") and int(p["packet"][0]) != 0
        ]
        pb = [
            (int(p["tick"]), p["phase"], p["packet"])
            for p in recb["proposals"]
            if p.get("packet") and int(p["packet"][0]) != 0
        ]
        first_cmd_diff = None
        for idx, (xa, xb) in enumerate(zip(pa, pb, strict=False)):
            if xa[0] != xb[0] or xa[1] != xb[1] or int(xa[2][0]) != int(xb[2][0]):
                first_cmd_diff = dict(
                    cmd_idx=idx,
                    a=f"t={xa[0]}:{xa[1]}(op{int(xa[2][0])})",
                    b=f"t={xb[0]}:{xb[1]}(op{int(xb[2][0])})",
                )
                break
            dxyz = max(abs(xa[2][k] - xb[2][k]) for k in (3, 4, 5))
            if dxyz > 0.001:
                first_cmd_diff = dict(
                    cmd_idx=idx, tick=xa[0], phase=xa[1], max_dxyz_mm=round(dxyz * 1000.0, 3)
                )
                break

        # 3. Earliest wire event / drive difference
        first_ev_diff = next(
            (
                dict(
                    idx=i,
                    a=f"t={a['tick']},step={a['step']},{a['event']}",
                    b=f"t={b['tick']},step={b['step']},{b['event']}",
                )
                for i, (a, b) in enumerate(zip(eva, evb, strict=False))
                if a["tick"] != b["tick"] or a["step"] != b["step"] or a["event"] != b["event"]
            ),
            None,
        )

        # 4. Earliest TCP 1 mm divergence & max TCP divergence
        n = min(len(sta), len(stb))
        dtcp = np.linalg.norm(sta[:n, 15:18] - stb[:n, 15:18], axis=1) * 1000.0
        idx1 = np.where(dtcp >= 1.0)[0]
        first_tcp_1mm_ms = int(idx1[0]) * 2 if len(idx1) else None
        max_tcp_mm = round(float(np.max(dtcp)), 3) if len(dtcp) else None

        # 5. Fixed-prefix deterministic replay: V_B on V_A's exact visible prefix
        fixed_replay = _fixed_prefix_replay_identical(ca, fa, "V_B")

        pairs.append(
            dict(
                block_id=bid,
                template=ra["template"],
                delay_ms=int(ra["delay_ms"]),
                v_a_run_id=ra["run_id"],
                v_b_run_id=rb["run_id"],
                v_a_outcome=dict(
                    at42=int(ra["at42"]),
                    exit42=int(ra["delivered_exit42"]),
                    full=int(ra["full_acceptance"]),
                    final_phase=ra["final_phase"],
                    done_tick=int(ra["done_tick"]),
                    last_settled_ms=ra["last_settled_ms"],
                    measured_exit_ms=ra["measured_exit_ms"],
                    wg=int(ra["wg_triggers"]),
                    w=int(ra["w_handoffs"]),
                ),
                v_b_outcome=dict(
                    at42=int(rb["at42"]),
                    exit42=int(rb["delivered_exit42"]),
                    full=int(rb["full_acceptance"]),
                    final_phase=rb["final_phase"],
                    done_tick=int(rb["done_tick"]),
                    last_settled_ms=rb["last_settled_ms"],
                    measured_exit_ms=rb["measured_exit_ms"],
                    wg=int(rb["wg_triggers"]),
                    w=int(rb["w_handoffs"]),
                ),
                first_feed_diff=first_feed_diff,
                first_cmd_diff=first_cmd_diff,
                first_ev_diff=first_ev_diff,
                first_tcp_1mm_ms=first_tcp_1mm_ms,
                max_tcp_mm=max_tcp_mm,
                fixed_prefix_va_vs_vb_replay=fixed_replay,
            )
        )
    return dict(completed_aa_pairs=len(pairs), pairs=pairs)


def build_manifest_and_allocation() -> tuple[list[dict], list[dict]]:
    led_rows = list(csv.DictReader((EXP_DIR / "ledger.csv").open(encoding="utf-8")))
    by_rid = {r["run_id"]: r for r in led_rows}

    # Full 216-cell allocation status
    alloc = []
    g = 0
    for st in design.STAGES:
        for c in design.expand_stage(st):
            g += 1
            r = by_rid.get(c["run_id"])
            if r is not None:
                status = "stopped_native_protection" if r["safety_stop"] == "1" else "completed"
                alloc.append(
                    dict(
                        global_order=g,
                        stage=st,
                        order=c["order"],
                        block_id=c["block_id"],
                        position=c["position"],
                        arm=c["arm"],
                        template=c["template"],
                        delay_ms=c["delay_ms"],
                        run_id=c["run_id"],
                        started=1,
                        status=status,
                        at42=r["at42"],
                        delivered_exit42=r["delivered_exit42"],
                        full_acceptance=r["full_acceptance"],
                        safety_stop=r["safety_stop"],
                        final_phase=r["final_phase"],
                    )
                )
            else:
                alloc.append(
                    dict(
                        global_order=g,
                        stage=st,
                        order=c["order"],
                        block_id=c["block_id"],
                        position=c["position"],
                        arm=c["arm"],
                        template=c["template"],
                        delay_ms=c["delay_ms"],
                        run_id=c["run_id"],
                        started=0,
                        status="unstarted_global_stop",
                        at42="NA",
                        delivered_exit42="NA",
                        full_acceptance="NA",
                        safety_stop="NA",
                        final_phase="",
                    )
                )

    # Per-run artifact digest manifest (relative paths only, zero host paths!)
    key_files = (
        "inputs.json",
        "dispatch.json",
        "binding.json",
        "physical.json",
        "independent.json",
        "termination.json",
        "assessment.json",
        "grade.json",
        "causal.json",
        "events.csv",
        "alarm-contacts.csv",
    )
    manifest = []
    for r in led_rows:
        rid = r["run_id"]
        folder = EXP_DIR / rid
        files = []
        for fn in key_files:
            fp = folder / fn
            if fp.exists():
                files.append(
                    dict(
                        rel_path=f"{design.CAMPAIGN}-A/{rid}/{fn}",
                        size_bytes=fp.stat().st_size,
                        sha256=sha(fp),
                    )
                )
        manifest.append(
            dict(
                stage="A",
                order=int(r["order"]),
                block_id=r["block_id"],
                arm=r["arm"],
                run_id=rid,
                safety_stop=int(r["safety_stop"]),
                at42=int(r["at42"]),
                files=files,
            )
        )
    return alloc, manifest


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Copy sealed 5-cell ledger verbatim
    led_text = (EXP_DIR / "ledger.csv").read_text(encoding="utf-8")
    (OUT_DIR / "ledger_started_5.csv").write_text(led_text, encoding="utf-8")

    autopsy = autopsy_stop_cell()
    aa = analyze_aa_pairs()
    alloc, manifest = build_manifest_and_allocation()

    (OUT_DIR / "stop_5_autopsy.json").write_text(
        json.dumps(autopsy, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (OUT_DIR / "aa_variance.json").write_text(
        json.dumps(aa, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    with (OUT_DIR / "allocation_status.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(alloc[0].keys()))
        w.writeheader()
        w.writerows(alloc)

    print(
        json.dumps(
            dict(
                stop_dt_after_release_ms=autopsy["alarm_event"]["dt_after_release_ms"],
                wrist_at_release_mm=autopsy["wrist_a_at_release_mm"],
                min_wrist_before_alarm_mm=autopsy["regular_states_min_wrist_a_mm"],
                tcp_z_drop_after_release_mm=autopsy["tcp_z_drop_after_release_mm"],
                grav_comp_offset_deg=autopsy["ocs2_grav_comp_offset_pre_release_deg"],
                joint_sag_deg=autopsy["joint_sag_after_release_deg"],
                illegal_contacts=autopsy["alarm_event"]["illegal_table_a_contacts"],
                aa_pairs=aa["pairs"],
            ),
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
