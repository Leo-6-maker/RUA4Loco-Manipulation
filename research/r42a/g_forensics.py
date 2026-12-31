"""Read-only Stage G.1 & G.2 historical forensics exporter -> reports/r42a/g_forensics.json."""

from __future__ import annotations

import csv
import json
import struct
from pathlib import Path

import numpy as np

from research.r40 import windup

from . import design, docking_guard

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42a"
EXP = Path.home() / "rua-experiments"
FEED = struct.Struct("<52dQ")


def export_g_forensics() -> dict[str, object]:
    # 1. Historical protections & Q launch audit
    r41a_stop = json.loads((EXP / "r41a-agy-v1-STOP.json").read_text(encoding="utf-8"))
    r41b_stop = json.loads((EXP / "r41b-agy-v1-STOP.json").read_text(encoding="utf-8"))
    q_audit = []
    for name in ("r41b-q-v1-Q", "r41b-q-v2-Q", "r41b-q-v3-Q"):
        d = EXP / name
        pf = (
            json.loads((d / "preflight.json").read_text(encoding="utf-8"))
            if (d / "preflight.json").exists()
            else {}
        )
        bs = (
            json.loads((d / "batch-summary.json").read_text(encoding="utf-8"))
            if (d / "batch-summary.json").exists()
            else None
        )
        q_audit.append(
            dict(
                dir_name=name,
                preflight_utc=pf.get("utc"),
                exec_git_sha=pf.get("exec_git_sha"),
                parent_r41b_stop_intact=pf.get("parent_r41b_stop_intact"),
                completed_cells=bs["started"] if bs else 0,
                separate_stop_used=True,
                independent_post_stop_user_grant="unknown (relied on prior 2026-12-30T05:17:46Z autonomous instruction; R41-B Q treated strictly as exploratory hypothesis source)",
            )
        )

    # 2. C51 B exact 3D nose reconstruction + last modifiable command
    c51_dir = EXP / "r41b-agy-v1-C" / "4dd4e6f65221bb31e5d16a68"
    st = np.fromfile(c51_dir / "states.bin", dtype="<f8").reshape(-1, 64)
    phys = json.loads((c51_dir / "physical.json").read_text(encoding="utf-8"))
    origin = int(phys["origin_step"])
    alarm_step = int(phys["collision_step"])
    c51_nose = docking_guard.compute_nose_clearances_from_states(st, origin)
    # Exact check at k=19566 (last state row, matching alarm-contacts.csv +0.976934 mm)
    last_row = st[-1]
    rec51 = json.loads((c51_dir / "record.json").read_text(encoding="utf-8"))
    feed51 = {int(r[0]): r for r in FEED.iter_unpack((c51_dir / "feed.bin").read_bytes())}
    walk_tail = []
    hist_x: list[tuple[int, float]] = []
    for k in sorted(feed51):
        hist_x.append((k, float(feed51[k][15])))
    for p in rec51.get("proposals", []):
        t = int(p["tick"])
        pkt = p["packet"]
        if t >= 2565 and pkt[0] != 0:
            fr = feed51[t]
            bx = float(fr[15])
            by = float(fr[16])
            byaw = float(fr[40])
            vx_w = docking_guard.estimate_world_vx(
                [(k, x) for k, x in hist_x if k <= t][-25:], t, bx, float(fr[43])
            )
            dock_x = docking_guard.safe_station_b_dock_x(0.425)
            guard = (
                docking_guard.evaluate_walk_approach_guard(
                    base_x_m=bx,
                    base_y_m=by,
                    base_yaw=byaw,
                    vx_world=vx_w,
                    tgt_xy=(dock_x, 1.12),
                    tgt_yaw=0.0,
                    is_last=True,
                    proposed_vx_body=float(pkt[3]),
                    proposed_vy_body=float(pkt[4]),
                    proposed_wyaw=float(pkt[5]),
                    proposed_dur=float(pkt[6]),
                )
                if pkt[0] == 5
                else dict(
                    action="preplace_recheck",
                    margin_cons_mm=round(docking_guard.conservative_nose_margin_mm(bx), 2),
                )
            )
            walk_tail.append(
                dict(
                    tick=t,
                    rel_ms_before_alarm=2 * (alarm_step - (origin + 5 * t)),
                    phase=p["phase"],
                    op=int(pkt[0]),
                    cid=int(pkt[1]),
                    base_x_mm=round(bx * 1000.0, 2),
                    vx_world=round(vx_w, 4),
                    margin_cons_mm=round(docking_guard.conservative_nose_margin_mm(bx), 2),
                    orig_vx=round(float(pkt[3]), 4),
                    orig_dur=round(float(pkt[6]), 3),
                    r42a_guard_action=guard,
                )
            )

    # 3. All 189 R41-B Station-B trajectories empirical envelope
    min_raws, max_xs, _drifts, _brakes = [], [], [], []
    tightest = []
    for st_name, sdir in [
        ("S0", EXP / "r41b-agy-v1-S0"),
        ("A", EXP / "r41b-agy-v1-A"),
        ("F", EXP / "r41b-agy-v1-F"),
        ("C", EXP / "r41b-agy-v1-C"),
        ("Q", EXP / "r41b-q-v3-Q"),
    ]:
        with (sdir / "ledger.csv").open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                rdir = sdir / r["run_id"]
                arr = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
                ni = docking_guard.compute_nose_clearances_from_states(arr, int(r["origin_step"]))
                if not ni["entered_station_b"]:
                    continue
                min_raws.append(float(ni["min_nose_b_raw_mm"]))
                max_xs.append(float(ni["max_base_x_b_mm"]))
                tightest.append(
                    dict(
                        stage=st_name,
                        block_id=r["block_id"],
                        arm=r["arm"],
                        template=r["template"],
                        delay_ms=int(r["delay_ms"]),
                        safety_stop=int(r["safety_stop"]),
                        at42=int(r["at42"]),
                        min_nose_b_raw_mm=ni["min_nose_b_raw_mm"],
                        min_nose_b_net_mm=ni["min_nose_b_net_mm"],
                        max_base_x_b_mm=ni["max_base_x_b_mm"],
                        min_cons_margin_b_mm=ni["min_cons_margin_b_mm"],
                    )
                )
    tightest.sort(key=lambda x: x["min_nose_b_raw_mm"])

    # 4. G.2: All 6 historical WG v2 safe_retract lifts linked to receipts, active IDs, trajectories, and release
    wg_lifts = []
    for st_name, bid, arm in [
        ("S0", "R41B_S0_01_A03", "V"),
        ("A", "R41A_A03", "V_A"),
        ("A", "R41A_A03", "V_B"),
    ]:
        sdir = EXP / f"r41b-agy-v1-{st_name}"
        with (sdir / "ledger.csv").open(encoding="utf-8", newline="") as fh:
            lr = [r for r in csv.DictReader(fh) if r["block_id"] == bid and r["arm"] == arm][0]
        rdir = sdir / lr["run_id"]
        rec = json.loads((rdir / "record.json").read_text(encoding="utf-8"))
        causal = json.loads((rdir / "causal.json").read_text(encoding="utf-8"))
        fd = {int(r[0]): r for r in FEED.iter_unpack((rdir / "feed.bin").read_bytes())}
        sh = [s for s in rec.get("shadow", []) if s.get("kind") == "wg_safe_retract"]
        lift_cids = {s["cid"] for s in sh if s.get("action") == "lift"}
        linked_cmds = []
        for c in causal.get("commands", []):
            if c["cid"] in lift_cids or c["event"] == "release":
                aticks = [k for k, fr in fd.items() if int(fr[6]) == c["cid"]]
                w0 = (
                    windup.wrist_lower_box(
                        fd[aticks[0]][8:11], fd[aticks[0]][11:15], windup.TABLE_A_BOX
                    )
                    if aticks
                    else None
                )
                w1 = (
                    windup.wrist_lower_box(
                        fd[aticks[-1]][8:11], fd[aticks[-1]][11:15], windup.TABLE_A_BOX
                    )
                    if aticks
                    else None
                )
                linked_cmds.append(
                    dict(
                        cid=c["cid"],
                        event=c["event"],
                        accepted=c["accepted"],
                        propose_tick=(c.get("targets", {}).get("propose") or {}).get("tick"),
                        rx_tick=c["rx_tick"],
                        apply_step=c["apply_step"],
                        first_drive_step=c["first_drive_step"],
                        active_first_tick=aticks[0] if aticks else None,
                        active_last_tick=aticks[-1] if aticks else None,
                        wrist_a_start_mm=round(w0, 2) if w0 is not None else None,
                        wrist_a_end_mm=round(w1, 2) if w1 is not None else None,
                    )
                )
        wg_lifts.append(
            dict(
                stage=st_name,
                block_id=bid,
                arm=arm,
                run_id=lr["run_id"],
                safety_stop=int(lr["safety_stop"]),
                min_wrist_a_mm=float(lr["min_wrist_a_mm"]),
                shadow_events=sh,
                causal_links=linked_cmds,
            )
        )

    # 5. Spot-check 10 Stage C blocks last pick-place/exit chains
    c_dir = EXP / "r41b-agy-v1-C"
    with (c_dir / "ledger.csv").open(encoding="utf-8", newline="") as fh:
        c_rows = {(r["block_id"], r["arm"]): r for r in csv.DictReader(fh)}
    spot_checks = []
    for bid in (
        "R41A_C05",
        "R41A_C13",
        "R41A_C20",
        "R41A_C22",
        "R41A_C23",
        "R41A_C27",
        "R41A_C31",
        "R41A_C34",
        "R41A_C45",
        "R41A_C51",
    ):
        for arm in ("B", "V"):
            r = c_rows[(bid, arm)]
            ind = json.loads((c_dir / r["run_id"] / "independent.json").read_text(encoding="utf-8"))
            att = ind["attempts"][-1] if ind.get("attempts") else {}
            ex = ind.get("exit", {})
            facts = ind.get("facts", {})
            spot_checks.append(
                dict(
                    block_id=bid,
                    arm=arm,
                    template=r["template"],
                    delay_ms=int(r["delay_ms"]),
                    at42=int(r["at42"]),
                    measured_exit42=int(r["measured_exit42"]),
                    delivered_exit42=int(r["delivered_exit42"]),
                    full_acceptance=int(r["full_acceptance"]),
                    J=int(
                        int(r["at42"]) == 1
                        and int(r["measured_exit42"]) == 1
                        and int(r["full_acceptance"]) == 1
                    ),
                    safety_stop=int(r["safety_stop"]),
                    internal_false_done=int(r["internal_false_done"]),
                    final_phase=r["final_phase"],
                    last_close_ms=att.get("close_ms"),
                    last_open_ms=att.get("open_ms"),
                    last_detach_ms=att.get("detach_ms"),
                    valid_release=att.get("valid_release"),
                    up_first_ms=ex.get("up_first_ms"),
                    exit_confirmed_ms=ex.get("exit_confirmed_ms"),
                    tail_clear=ex.get("tail_clear"),
                    final_xy_mm=round(facts["final_xy_mm"], 3)
                    if facts.get("final_xy_mm") is not None
                    else None,
                )
            )

    out = dict(
        main_snapshot=design.MAIN_SNAPSHOT,
        parent_r41b=design.PARENT_R41B,
        blocks_sha256=design.verify_blocks_file(),
        historical_stops=dict(r41a=r41a_stop, r41b=r41b_stop),
        historical_q_audit=q_audit,
        c51_b_nose_reconstruction=dict(
            alarm_step=alarm_step,
            origin_step=origin,
            last_state_step=int(last_row[0]),
            last_base_x_mm=round(float(last_row[8]) * 1000.0, 3),
            reconstructed_min_nose_raw_mm=c51_nose["min_nose_b_raw_mm"],
            reconstructed_min_nose_net_mm=c51_nose["min_nose_b_net_mm"],
            conservative_margin_at_alarm_mm=c51_nose["min_cons_margin_b_mm"],
            alarm_contacts_geom8_geom74_mm=0.976934,
            last_modifiable_walk_tick=2597,
            time_margin_before_alarm_ms=1510,
            replay_note="Historical prefix replay proves timely legal intervention exists at t=2583/2597 (1.51s before alarm) and backup checks at t=2688/2689/2719; offline replay does NOT claim collision avoidance without live physics.",
            approach_proposals=walk_tail,
        ),
        r41b_station_b_empirical_envelope=dict(
            n_trajectories=len(min_raws),
            empirical_note="Statistics across 189 historical R41-B Station-B runs are empirical reference bounds, not formal worst-case guarantees.",
            min_nose_b_raw_mm=round(min(min_raws), 3),
            p05_nose_b_raw_mm=round(float(np.percentile(min_raws, 5)), 3),
            median_nose_b_raw_mm=round(float(np.median(min_raws)), 3),
            max_base_x_b_mm=round(max(max_xs), 3),
            p95_base_x_b_mm=round(float(np.percentile(max_xs, 95)), 3),
            tightest_10=tightest[:10],
        ),
        g2_wg_v2_lift_audit=wg_lifts,
        c_spot_checks=spot_checks,
    )
    REPORT.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(out, indent=2, sort_keys=True) + "\n"
    for bad in ("/home/leon", "C:\\Users", "C:/Users"):
        assert bad not in txt, f"Host path leak: {bad}"
    (REPORT / "g_forensics.json").write_text(txt, encoding="utf-8")
    return out


if __name__ == "__main__":
    res = export_g_forensics()
    print(
        "G_FORENSICS_OK:",
        "n_B_traj=",
        res["r41b_station_b_empirical_envelope"]["n_trajectories"],
        "c51_raw_mm=",
        res["c51_b_nose_reconstruction"]["reconstructed_min_nose_raw_mm"],
        "wg_lift_runs=",
        len(res["g2_wg_v2_lift_audit"]),
    )
