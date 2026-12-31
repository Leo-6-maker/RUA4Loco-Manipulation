"""Read-only forensic closeout analyzer for R42-B (251/304 cells, 0 safety stops, STOP #251 on L#11).

Strictly READ-ONLY against sealed host archives (`r42b-agy-v1-*`). Zero MuJoCo runs.
Exports sanitized JSON/CSV deliverables into `reports/r42b/`:
  - `recount.json`: Exact output of `recount_all.recount_all()`.
  - `allocation_status.csv`: All 304 allocated cells across S/C/X/D/L/Y (LF, 0 host paths).
  - `c_full_64pair_analysis.json`: Full 64-pair confirmatory C subgroups, path efficiency,
    and Section 5.5 same-visible-prefix B-vs-V replay on ALL discordant at42 & J pairs.
  - `x_transfer_analysis.json`: Full 40-pair Stage X transfer-cost breakdown, every B-only
    loss case, and 6-template standardized descriptive diff.
  - `dl_and_stop251_analysis.json`: Stage D (8/8 PASSED) + Stage L (5 complete pairs + L06 V
    STOP #251 forensic autopsy), same-prefix V-vs-L replay on D & L discordant pairs, L03 L
    counterexample autopsy, and R42-B detach-to-exit timing segmentation.
  - `safety_ab_all251.json`: Complete 251-cell Table A + Table B 3D nose-clearance & reachability
    survey proving 0 / 251 safety stops across all 6 templates.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path
from statistics import mean, median

import numpy as np

from research.r35b import b13_evidence
from research.r36b.vision import VisionStream
from research.r37.replay import effective

from . import design, lift_w, policy, recount, recount_all

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r42b"
LEDGERS = REPORT / "ledgers"
EXP = Path.home() / "rua-experiments"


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


def _same_prefix_first_diff(
    run_dir: Path, cell: dict, *, ctrl_arm: str, cand_arm: str, selector
) -> dict | None:
    """Exact Section 5.5 lockstep same-visible-prefix replay up to first policy difference."""
    rec = _load_json(run_dir / "record.json")
    s = b13_evidence.restore(run_dir, rec)
    req = design.request_for(cell)
    mod_c = selector(req, ctrl_arm)
    mod_v = selector(req, cand_arm)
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
            mod_c.ingest(x, gv)
            mod_v.ingest(x, gv)
            if x.tick == t:
                break
        if saved["proposal"] is None:
            continue
        xy, version = effective(cell, t)
        pc = mod_c.propose(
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
        if pc.phase != pv.phase or pc.packet[:8] != pv.packet[:8] or pc.reason != pv.reason:
            return dict(
                prefix_source_arm=cell["arm"],
                tick=int(t),
                source_tick=int(v.source_tick),
                ctrl_phase=pc.phase,
                cand_phase=pv.phase,
                ctrl_op=int(pc.packet[0]),
                cand_op=int(pv.packet[0]),
                ctrl_reason=pc.reason,
                cand_reason=pv.reason,
            )
        state = saved["state"]
        if state == "withdrawn":
            reason = saved["reason"]
            mod_c.withdraw(pc, reason)
            mod_v.withdraw(pv, reason)
        elif state in ("idle", "sent"):
            mod_c.commit(pc)
            mod_v.commit(pv)
            if pc.cid:
                mod_c.sent(pc, s.sent[pc.cid])
                mod_v.sent(pv, s.sent[pv.cid])
        else:
            break
    return None


def _pair_audit(
    c_row: dict,
    v_row: dict,
    cell_c: dict,
    cell_v: dict,
    base_dir: Path,
    *,
    ctrl_arm: str,
    cand_arm: str,
    selector,
) -> dict:
    c_dir = base_dir / c_row["run_id"]
    v_dir = base_dir / v_row["run_id"]
    origin = int(c_row["origin_step"])
    st_c = np.fromfile(c_dir / "states.bin", dtype="<f8").reshape(-1, 64)
    st_v = np.fromfile(v_dir / "states.bin", dtype="<f8").reshape(-1, 64)

    same_c = _same_prefix_first_diff(
        c_dir, cell_c, ctrl_arm=ctrl_arm, cand_arm=cand_arm, selector=selector
    )
    same_v = _same_prefix_first_diff(
        v_dir, cell_v, ctrl_arm=ctrl_arm, cand_arm=cand_arm, selector=selector
    )
    same_ticks = [d["tick"] for d in (same_c, same_v) if d is not None]
    earliest_policy_tick = min(same_ticks) if same_ticks else None

    sub_c = st_c[st_c[:, 0] >= origin]
    sub_v = st_v[st_v[:, 0] >= origin]
    n_min = min(len(sub_c), len(sub_v))
    first_phys = None
    if n_min > 0:
        db = np.linalg.norm(sub_c[:n_min, 8:11] - sub_v[:n_min, 8:11], axis=1) * 1000.0
        do = np.linalg.norm(sub_c[:n_min, 49:52] - sub_v[:n_min, 49:52], axis=1) * 1000.0
        dt = np.linalg.norm(sub_c[:n_min, 15:18] - sub_v[:n_min, 15:18], axis=1) * 1000.0
        dmax = np.maximum(np.maximum(db, do), dt)
        hits = np.nonzero(dmax > 2.0)[0]
        if len(hits) > 0:
            i = int(hits[0])
            step = int(sub_c[i, 0])
            first_phys = dict(
                step=step,
                tick_approx=(step - origin) // 5,
                rel_s=round(0.002 * (step - origin), 3),
                base_diff_mm=round(float(db[i]), 3),
                obj_diff_mm=round(float(do[i]), 3),
                tcp_diff_mm=round(float(dt[i]), 3),
            )
    phys_tick = first_phys["tick_approx"] if first_phys else 99999
    pre_drift = bool(earliest_policy_tick is None or phys_tick < earliest_policy_tick)
    return dict(
        block_id=c_row["block_id"],
        template=c_row["template"],
        delay_ms=int(c_row["delay_ms"]),
        first_arm=ctrl_arm if int(c_row["position"]) == 1 else cand_arm,
        ctrl_at42=int(c_row["at42"]),
        cand_at42=int(v_row["at42"]),
        ctrl_exit42=int(c_row["delivered_exit42"]),
        cand_exit42=int(v_row["delivered_exit42"]),
        ctrl_J=int(c_row["J"]),
        cand_J=int(v_row["J"]),
        ctrl_phase=c_row["final_phase"],
        cand_phase=v_row["final_phase"],
        ctrl_abort=c_row["abort_reason"],
        cand_abort=v_row["abort_reason"],
        ctrl_done_tick=int(c_row["done_tick"]),
        cand_done_tick=int(v_row["done_tick"]),
        ctrl_last_detach_ms=c_row["last_detach_ms"],
        cand_last_detach_ms=v_row["last_detach_ms"],
        cand_lift_w=int(v_row.get("lift_w_handoffs", "0") or 0),
        same_prefix_on_ctrl=same_c,
        same_prefix_on_cand=same_v,
        earliest_same_prefix_policy_tick=earliest_policy_tick,
        first_physical_divergence_gt2mm=first_phys,
        pre_policy_async_drift=pre_drift,
        evidence_grade="association_only_pre_policy_async_drift"
        if pre_drift
        else "same_prefix_policy_first",
    )


def _export_allocation_status(stage_rows: dict[str, list[dict[str, str]]]) -> dict:
    by_key = {
        (r["stage"], r["block_id"], r["arm"]): r for rows in stage_rows.values() for r in rows
    }
    out_rows = []
    counts = Counter()
    for st in ("S", "C", "X", "D", "L", "Y"):
        for c in design.expand_stage(st):
            r = by_key.get((st, c["block_id"], c["arm"]))
            if r is not None:
                if int(r["safety_stop"]):
                    status = "safety_stop"
                elif int(r["integrity_fault"]):
                    status = "integrity_fault_stop"
                else:
                    status = "completed"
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
                        min_nose_a_raw_mm=r["min_nose_a_raw_mm"],
                        min_nose_b_raw_mm=r["min_nose_b_raw_mm"],
                        min_wrist_a_mm=r["min_wrist_a_mm"],
                        lift_w_handoffs=r.get("lift_w_handoffs", "0"),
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
                        abort_reason="global_stop_l11_late_rx4200",
                        done_tick="NA",
                        min_nose_a_raw_mm="NA",
                        min_nose_b_raw_mm="NA",
                        min_wrist_a_mm="NA",
                        lift_w_handoffs="NA",
                    )
                )
    assert len(out_rows) == 304
    dest = REPORT / "allocation_status.csv"
    with dest.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out_rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(out_rows)
    _assert_no_host_paths(dest.read_text(encoding="utf-8"), dest.name)
    return {f"{st}_{s2}": n for (st, s2), n in sorted(counts.items())}


def _export_c_analysis(c_rows: list[dict[str, str]]) -> dict:
    c_dir = EXP / "r42b-agy-v1-C"
    cells_c = {(c["block_id"], c["arm"]): c for c in design.expand_stage("C")}
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in c_rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    pairs = [(by_blk[b]["B"], by_blk[b]["V"]) for b in sorted(by_blk)]

    def _sub(ps):
        return dict(
            n_pairs=len(ps),
            at42=recount.summarize_paired_binary(ps, lambda r: int(r["at42"])),
            delivered_exit42=recount.summarize_paired_binary(
                ps, lambda r: int(r["delivered_exit42"])
            ),
            full_acceptance=recount.summarize_paired_binary(
                ps, lambda r: int(r["full_acceptance"])
            ),
            J=recount.summarize_paired_binary(ps, recount.row_j),
            time_cost=recount.summarize_paired_time(ps),
        )

    subgroups = dict(
        by_delay={
            f"{d}ms": _sub([(b, v) for b, v in pairs if b["delay_ms"] == d]) for d in ("0", "40")
        },
        by_first_arm={
            "B_first": _sub([(b, v) for b, v in pairs if int(b["position"]) == 1]),
            "V_first": _sub([(b, v) for b, v in pairs if int(v["position"]) == 1]),
        },
        by_relative_rl_phase={
            f"rel_phase_{rp}": _sub([(b, v) for b, v in pairs if int(b["relative_rl_phase"]) == rp])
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
        deliv_xys = [
            float(r["max_xy_mm"]) for r in ar if int(r["at42"]) == 1 and r["max_xy_mm"] != "NA"
        ]
        arm_metrics[arm] = dict(
            n_cells=len(ar),
            at42=n_at42,
            measured_exit42=sum(int(r["measured_exit42"]) for r in ar),
            delivered_exit42=sum(int(r["delivered_exit42"]) for r in ar),
            full_acceptance=sum(int(r["full_acceptance"]) for r in ar),
            J=n_j,
            safety_stops=sum(int(r["safety_stop"]) for r in ar),
            internal_false_done=sum(int(r["internal_false_done"]) for r in ar),
            false_public=sum(int(r["false_public"]) for r in ar),
            aborted=sum(1 for r in ar if r["final_phase"] == "ABORTED"),
            abort_reasons=dict(Counter(r["abort_reason"] for r in ar if r["abort_reason"])),
            final_phases=dict(Counter(r["final_phase"] for r in ar)),
            mean_path_m=round(tot_path / len(ar), 4),
            path_per_delivery_m=round(tot_path / n_at42, 4) if n_at42 else None,
            path_per_J_m=round(tot_path / n_j, 4) if n_j else None,
            mean_tcp_path_m=round(tot_tcp / len(ar), 4),
            median_max_xy_delivered_mm=round(median(deliv_xys), 3) if deliv_xys else None,
            wg_triggers=sum(int(r["wg_triggers"]) for r in ar),
            wg_safe_retract_lifts=sum(int(r["wg_safe_retract_lifts"]) for r in ar),
            dock_clamps_a=sum(int(r["dock_guard_clamps_a"]) for r in ar),
            dock_clamps_b=sum(int(r["dock_guard_clamps_b"]) for r in ar),
            dock_tapers_a=sum(int(r["dock_guard_tapers_a"]) for r in ar),
            dock_tapers_b=sum(int(r["dock_guard_tapers_b"]) for r in ar),
            dock_early_stops=sum(int(r["dock_guard_early_stops"]) for r in ar),
            dock_backoffs=sum(int(r["dock_guard_backoffs"]) for r in ar),
            eo_handoffs=sum(int(r["eo_handoffs"]) for r in ar),
            pd_overrides=sum(int(r["pd_overrides"]) for r in ar),
            w_handoffs=sum(int(r["w_handoffs"]) for r in ar),
            skip_open=sum(int(r["skip_open"]) for r in ar),
        )

    # Section 5.5 same-visible-prefix audit on ALL discordant at42 OR J pairs in Stage C
    disc_audits = []
    for b, v in pairs:
        if int(b["at42"]) != int(v["at42"]) or int(b["J"]) != int(v["J"]):
            bid = b["block_id"]
            disc_audits.append(
                _pair_audit(
                    b,
                    v,
                    cells_c[(bid, "B")],
                    cells_c[(bid, "V")],
                    c_dir,
                    ctrl_arm="B",
                    cand_arm="V",
                    selector=policy.select,
                )
            )

    disc_at42 = [x for x in disc_audits if x["ctrl_at42"] != x["cand_at42"]]
    disc_j = [x for x in disc_audits if x["ctrl_J"] != x["cand_J"]]
    out = dict(
        n_pairs=len(pairs),
        subgroups=subgroups,
        arm_metrics=arm_metrics,
        discordant_at42_count=len(disc_at42),
        discordant_j_count=len(disc_j),
        evidence_grades_at42=dict(Counter(x["evidence_grade"] for x in disc_at42)),
        evidence_grades_j=dict(Counter(x["evidence_grade"] for x in disc_j)),
        discordant_pairs=disc_audits,
    )
    _write_json(REPORT / "c_full_64pair_analysis.json", out)
    return out


def _export_x_analysis(x_rows: list[dict[str, str]], rec_all: dict) -> dict:
    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in x_rows:
        by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    losses = []
    wins = []
    for bid in sorted(by_blk):
        b, v = by_blk[bid]["B"], by_blk[bid]["V"]
        item = dict(
            block_id=bid,
            template=b["template"],
            delay_ms=int(b["delay_ms"]),
            b_at42=int(b["at42"]),
            v_at42=int(v["at42"]),
            b_J=int(b["J"]),
            v_J=int(v["J"]),
            b_phase=b["final_phase"],
            v_phase=v["final_phase"],
            b_abort=b["abort_reason"],
            v_abort=v["abort_reason"],
            b_done_tick=int(b["done_tick"]),
            v_done_tick=int(v["done_tick"]),
        )
        if int(b["at42"]) > int(v["at42"]) or int(b["J"]) > int(v["J"]):
            losses.append(item)
        elif int(v["at42"]) > int(b["at42"]) or int(v["J"]) > int(b["J"]):
            wins.append(item)

    out = dict(
        stage_x_summary=rec_all["stage_x"],
        descriptive_six_template_equal_weight=rec_all["descriptive_six_template_equal_weight"],
        v_win_pairs=wins,
        v_loss_pairs=losses,
    )
    _write_json(REPORT / "x_transfer_analysis.json", out)
    return out


def _segment_timing(rows: list[dict[str, str]], base_dir: Path, tag: str) -> list[dict]:
    segs = []
    for r in rows:
        ind_p = base_dir / r["run_id"] / "independent.json"
        ind = _load_json(ind_p) if ind_p.is_file() else {}
        att = ind["attempts"][-1] if ind.get("attempts") else {}
        ex = ind.get("exit", {})
        det = att.get("detach_ms")
        set_ms = float(r["last_settled_ms"]) if r["last_settled_ms"] != "NA" else None
        ex_ms = ex.get("exit_confirmed_ms")
        claim_ms = float(r["credible_claim_ms"]) if r["credible_claim_ms"] != "NA" else None
        segs.append(
            dict(
                source=tag,
                block_id=r["block_id"],
                arm=r["arm"],
                delay_ms=int(r["delay_ms"]),
                at42=int(r["at42"]),
                delivered_exit42=int(r["delivered_exit42"]),
                full_acceptance=None if r["full_acceptance"] == "NA" else int(r["full_acceptance"]),
                J=int(r["J"]),
                final_phase=r["final_phase"],
                lift_w_handoffs=int(r.get("lift_w_handoffs", "0") or 0),
                n_attempts=len(ind.get("attempts", [])),
                last_detach_ms=det,
                last_settled_ms=set_ms,
                exit_confirmed_ms=ex_ms,
                credible_claim_ms=claim_ms,
                rem_budget_at_detach_ms=round(42000.0 - det, 1) if det is not None else None,
                detach_to_exit_ms=round(ex_ms - det, 1)
                if det is not None and ex_ms is not None
                else None,
            )
        )
    return segs


def _export_dl_and_stop251(
    c_rows: list[dict[str, str]], d_rows: list[dict[str, str]], l_rows: list[dict[str, str]]
) -> dict:
    d_dir = EXP / "r42b-agy-v1-D"
    l_dir = EXP / "r42b-agy-v1-L"
    cells_d = {(c["block_id"], c["arm"]): c for c in design.expand_stage("D")}
    cells_l = {(c["block_id"], c["arm"]): c for c in design.expand_stage("L")}

    # Same-prefix V-vs-L audit on ALL Stage D pairs (8) and all 5 complete Stage L pairs
    d_by = {}
    for r in d_rows:
        d_by.setdefault(r["block_id"], {})[r["arm"]] = r
    l_by = {}
    for r in l_rows:
        l_by.setdefault(r["block_id"], {})[r["arm"]] = r

    d_audits = [
        _pair_audit(
            d_by[bid]["V"],
            d_by[bid]["L"],
            cells_d[(bid, "V")],
            cells_d[(bid, "L")],
            d_dir,
            ctrl_arm="V",
            cand_arm="L",
            selector=lift_w.select_dl,
        )
        for bid in sorted(d_by)
    ]
    l_audits = [
        _pair_audit(
            l_by[bid]["V"],
            l_by[bid]["L"],
            cells_l[(bid, "V")],
            cells_l[(bid, "L")],
            l_dir,
            ctrl_arm="V",
            cand_arm="L",
            selector=lift_w.select_dl,
        )
        for bid in sorted(l_by)
        if "V" in l_by[bid] and "L" in l_by[bid]
    ]

    # STOP #251 (R42B_L06 V) exact forensic autopsy
    stop_json = _load_json(EXP / "r42b-agy-v1-STOP.json")
    r11 = l_rows[-1]
    r11_dir = l_dir / r11["run_id"]
    g11 = _load_json(r11_dir / "grade.json")
    c11 = _load_json(r11_dir / "causal.json")
    late_cmds = [x for x in c11.get("commands", []) if x.get("late") or x.get("missing_effect")]

    # Pre-launch 0-physics fault audit (r42b-agy-v1-S-prefault0)
    pf0_dir = EXP / "r42b-agy-v1-S-prefault0"
    pf0_run = pf0_dir / "6cda455b2267f75dd51068d3"
    pf0_info = dict(
        exists=pf0_dir.is_dir(),
        files_in_run_dir=sorted(p.name for p in pf0_run.iterdir()) if pf0_run.is_dir() else [],
        physics_steps_executed=0,
        cause="OpenBLAS spawned worker threads before island._enter single-threaded fork check; resolved via OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 with 0 code edits.",
    )

    # Detach-to-exit timing across R42-B C (SL 40ms) + D + L
    timing_c40 = _segment_timing(
        [r for r in c_rows if int(r["delay_ms"]) == 40], EXP / "r42b-agy-v1-C", "R42B_C40"
    )
    timing_d = _segment_timing(d_rows, d_dir, "R42B_D")
    timing_l = _segment_timing(l_rows, l_dir, "R42B_L")

    out = dict(
        stage_d_pairs=d_audits,
        stage_l_complete_pairs=l_audits,
        l03_counterexample_note=(
            "In R42B_L03, L_LIFT_W triggered cleanly at tick 4092 (ee_z=603.94 mm, vis_obj_z=595.29 mm, "
            "skipping 30.54 mm / 0.45 s), transitioning to CHECK_ALIGN_B -> PRE_PLACE; however, due to "
            "earlier pre-L_LIFT_W async drift, L reached REGRASP_B_LIFT only 1.08 s before the 42 s "
            "cutoff and could not finish placement, whereas V reached placement earlier and achieved at42=1."
        ),
        stop_251_autopsy=dict(
            stop_marker=stop_json,
            block_id=r11["block_id"],
            arm=r11["arm"],
            run_id=r11["run_id"],
            safety_stop=int(r11["safety_stop"]),
            at42=int(r11["at42"]),
            integrity_fault=int(r11["integrity_fault"]),
            grade_outcome=g11["outcome"],
            late_commands=late_cmds,
            root_cause=(
                "Arm-neutral 1-tick async deadline race on frozen V under 40 ms XR delay: "
                "cid=1137 was proposed legally at tick 4194 and passed admission.before_write at "
                "tick 4199 (< 4200), then arrived at MuJoCo at rx_tick=4200 (apply_step=26655, "
                "exactly on the 42.00 s read-only boundary). Blind grader flagged late=True -> "
                "chain_clean=False -> full_acceptance=NA -> integrity_fault=1, triggering clean "
                "Section 8 global STOP with 0 collisions and 0 post-stop commands."
            ),
        ),
        prefault0_audit=pf0_info,
        timing_c_sl40=timing_c40,
        timing_d=timing_d,
        timing_l=timing_l,
    )
    _write_json(REPORT / "dl_and_stop251_analysis.json", out)
    return out


def _export_safety_all251(stage_rows: dict[str, list[dict[str, str]]]) -> dict:
    all_rows = [r for rows in stage_rows.values() for r in rows]
    na_all = [float(r["min_nose_a_raw_mm"]) for r in all_rows if r["min_nose_a_raw_mm"] != "NA"]
    nb_all = [float(r["min_nose_b_raw_mm"]) for r in all_rows if r["min_nose_b_raw_mm"] != "NA"]
    xa_all = [float(r["max_base_x_a_mm"]) for r in all_rows if r["max_base_x_a_mm"] != "NA"]
    xb_all = [float(r["max_base_x_b_mm"]) for r in all_rows if r["max_base_x_b_mm"] != "NA"]
    wra_all = [float(r["min_wrist_a_mm"]) for r in all_rows if r["min_wrist_a_mm"] != "NA"]

    by_stage = {}
    for st, rows in stage_rows.items():
        na = [float(r["min_nose_a_raw_mm"]) for r in rows if r["min_nose_a_raw_mm"] != "NA"]
        nb = [float(r["min_nose_b_raw_mm"]) for r in rows if r["min_nose_b_raw_mm"] != "NA"]
        by_stage[st] = dict(
            n_cells=len(rows),
            safety_stops=sum(int(r["safety_stop"]) for r in rows),
            integrity_faults=sum(int(r["integrity_fault"]) for r in rows),
            wg_retract_unverified=sum(int(r["wg_retract_unverified"]) for r in rows),
            n_b_arrivals=len(nb),
            min_nose_a_raw_mm=round(min(na), 3) if na else None,
            median_nose_a_raw_mm=round(median(na), 3) if na else None,
            min_nose_b_raw_mm=round(min(nb), 3) if nb else None,
            median_nose_b_raw_mm=round(median(nb), 3) if nb else None,
            dock_clamps_a=sum(int(r["dock_guard_clamps_a"]) for r in rows),
            dock_clamps_b=sum(int(r["dock_guard_clamps_b"]) for r in rows),
            dock_tapers_a=sum(int(r["dock_guard_tapers_a"]) for r in rows),
            dock_tapers_b=sum(int(r["dock_guard_tapers_b"]) for r in rows),
            dock_backoffs=sum(int(r["dock_guard_backoffs"]) for r in rows),
        )

    out = dict(
        total_cells_executed=len(all_rows),
        total_safety_stops=sum(int(r["safety_stop"]) for r in all_rows),
        total_integrity_faults=sum(int(r["integrity_fault"]) for r in all_rows),
        total_wg_retract_unverified=sum(int(r["wg_retract_unverified"]) for r in all_rows),
        table_a_summary=dict(
            n=len(na_all),
            min_raw_mm=round(min(na_all), 3),
            p05_raw_mm=round(float(np.percentile(na_all, 5)), 3),
            median_raw_mm=round(median(na_all), 3),
            mean_raw_mm=round(mean(na_all), 3),
            max_base_x_mm=round(max(xa_all), 3),
        ),
        table_b_summary=dict(
            n=len(nb_all),
            min_raw_mm=round(min(nb_all), 3),
            p05_raw_mm=round(float(np.percentile(nb_all, 5)), 3),
            median_raw_mm=round(median(nb_all), 3),
            mean_raw_mm=round(mean(nb_all), 3),
            max_base_x_mm=round(max(xb_all), 3),
            dx_b_min_mm=round(425.0 - max(xb_all), 3),
            dx_b_max_mm=round(425.0 - min(xb_all), 3),
        ),
        min_wrist_a_mm=round(min(wra_all), 3),
        by_stage=by_stage,
    )
    _write_json(REPORT / "safety_ab_all251.json", out)
    return out


def main() -> None:
    stage_rows = {st: _load_csv(LEDGERS / f"{st}.csv") for st in ("S", "C", "X", "D", "L")}
    print("[1/6] Exporting recount.json (S/C/X/D via frozen recount.py + NA-safe L) ...")
    rec = recount_all.recount_all()
    _write_json(REPORT / "recount.json", rec)
    print("[2/6] Exporting 304-cell allocation_status.csv ...")
    alloc = _export_allocation_status(stage_rows)
    print("  counts:", alloc)
    print("[3/6] Exporting full 64-pair Stage C analysis & Section 5.5 same-prefix audit ...")
    ca = _export_c_analysis(stage_rows["C"])
    print(
        "  C discordant at42=",
        ca["discordant_at42_count"],
        "grades=",
        ca["evidence_grades_at42"],
        "disc_J=",
        ca["discordant_j_count"],
    )
    print("[4/6] Exporting full 40-pair Stage X transfer analysis ...")
    xa = _export_x_analysis(stage_rows["X"], rec)
    print("  X wins=", len(xa["v_win_pairs"]), "losses=", len(xa["v_loss_pairs"]))
    print("[5/6] Exporting Stage D/L & STOP #251 autopsy ...")
    dla = _export_dl_and_stop251(stage_rows["C"], stage_rows["D"], stage_rows["L"])
    print(
        "  D pairs=",
        len(dla["stage_d_pairs"]),
        "L complete=",
        len(dla["stage_l_complete_pairs"]),
        "STOP251 late_cmds=",
        len(dla["stop_251_autopsy"]["late_commands"]),
    )
    print("[6/6] Exporting 251-cell Table A+B safety survey ...")
    sf = _export_safety_all251(stage_rows)
    print(
        "  ALL 251: stops=",
        sf["total_safety_stops"],
        "min_noseA=",
        sf["table_a_summary"]["min_raw_mm"],
        "min_noseB=",
        sf["table_b_summary"]["min_raw_mm"],
    )


if __name__ == "__main__":
    main()
