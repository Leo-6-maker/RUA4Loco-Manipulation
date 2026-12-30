"""Read-only forensic exporter for all sealed R41-B host archives -> reports/r41b/."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from statistics import mean, median

from . import design, q_runner
from . import recount as recount_mod

ROOT = Path(__file__).resolve().parents[2]
REPORT = ROOT / "reports/r41b"
LEDGERS = REPORT / "ledgers"
EXP_ROOT = Path.home() / "rua-experiments"

STAGE_DIRS = {
    "S0": EXP_ROOT / "r41b-agy-v1-S0",
    "A": EXP_ROOT / "r41b-agy-v1-A",
    "F": EXP_ROOT / "r41b-agy-v1-F",
    "C": EXP_ROOT / "r41b-agy-v1-C",
    "Q": EXP_ROOT / "r41b-q-v3-Q",
}

HOST_PREFIXES = (str(Path.home()), "/home/leon", "C:\\Users", "C:/Users")


def _clean_text(val: object) -> str:
    s = str(val)
    for pref in HOST_PREFIXES:
        s = s.replace(pref, "<HOST>")
    return s


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: _clean_text(v) for k, v in r.items()})


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(obj, indent=2, sort_keys=True) + "\n"
    for pref in HOST_PREFIXES:
        assert pref not in txt, f"Host path leaked in {path}: {pref}"
    path.write_text(txt, encoding="utf-8")


def _num_list(rows: list[dict[str, str]], col: str) -> list[float]:
    return [float(r[col]) for r in rows if r.get(col) not in ("", "NA", "None", None)]


def export_all() -> None:
    LEDGERS.mkdir(parents=True, exist_ok=True)

    stage_rows: dict[str, list[dict[str, str]]] = {}
    for st, sdir in STAGE_DIRS.items():
        rows = _read_csv(sdir / "ledger.csv")
        stage_rows[st] = rows
        _write_csv(LEDGERS / f"{st}.csv", rows)

    alloc_rows: list[dict[str, object]] = []
    for st in ("S0", "A", "F", "C", "Q"):
        planned = q_runner.expand_q() if st == "Q" else design.expand_stage(st)
        actual_by_id = {r["run_id"]: r for r in stage_rows[st]}
        for cell in planned:
            rid = cell["run_id"]
            r = actual_by_id.get(rid)
            if r is None:
                status = "unstarted_after_stop"
                at42 = exit42 = full = stop = fault = final_phase = ""
            else:
                status = "safety_stop" if int(r["safety_stop"]) == 1 else "completed"
                at42, exit42, full = r["at42"], r["delivered_exit42"], r["full_acceptance"]
                stop, fault, final_phase = r["safety_stop"], r["integrity_fault"], r["final_phase"]
            alloc_rows.append(
                dict(
                    stage=st,
                    order=cell["order"],
                    block_id=cell["block_id"],
                    position=cell["position"],
                    arm=cell["arm"],
                    template=cell["template"],
                    delay_ms=cell["delay_ms"],
                    vision_seed=cell["vision_seed"],
                    run_id=rid,
                    status=status,
                    at42=at42,
                    delivered_exit42=exit42,
                    full_acceptance=full,
                    safety_stop=stop,
                    integrity_fault=fault,
                    final_phase=final_phase,
                )
            )
    _write_csv(REPORT / "allocation_status.csv", alloc_rows)

    stop_json = json.loads((EXP_ROOT / "r41b-agy-v1-STOP.json").read_text(encoding="utf-8"))
    r102_dir = STAGE_DIRS["C"] / stop_json["run_id"]
    alarm_rows = _read_csv(r102_dir / "alarm-contacts.csv")
    phys102 = json.loads((r102_dir / "physical.json").read_text(encoding="utf-8"))
    assess102 = json.loads((r102_dir / "assessment.json").read_text(encoding="utf-8"))
    causal102 = json.loads((r102_dir / "causal.json").read_text(encoding="utf-8"))
    stop_step = int(phys102["collision_step"])
    post_stop_writes = [
        c
        for c in causal102.get("commands", [])
        if c.get("apply_step") is not None and int(c["apply_step"]) > stop_step
    ]
    all_rows = [r for st in ("S0", "A", "F", "C", "Q") for r in stage_rows[st]]
    wra_all = _num_list(all_rows, "min_wrist_a_mm")
    wra_non_b = _num_list([r for r in all_rows if r["arm"] != "B"], "min_wrist_a_mm")
    c51_v = [r for r in stage_rows["C"] if r["block_id"] == "R41A_C51" and r["arm"] == "V"][0]
    trig = [x for x in alarm_rows if x["geom1"] == "8" and x["geom2"] == "74"][0]
    _write_json(
        REPORT / "stop_102_autopsy.json",
        dict(
            stop_event={
                k: stop_json[k]
                for k in (
                    "stage",
                    "order",
                    "block_id",
                    "arm",
                    "run_id",
                    "reason",
                    "utc",
                    "started_in_stage",
                    "unstarted_in_stage",
                )
            },
            contact_autopsy=dict(
                collision_step=stop_step,
                origin_step=int(phys102["origin_step"]),
                relative_ms=2 * (stop_step - int(phys102["origin_step"])),
                stops=phys102["stops"],
                final_phase="PRE_PLACE",
                trigger_geom1_id=8,
                trigger_geom1_body="base_link",
                trigger_geom1_role="Go2 front nose sphere (local [0.293, 0, -0.06], r=47 mm)",
                trigger_geom2_id=74,
                trigger_geom2_name="table_b_top",
                trigger_distance_mm=round(float(trig["distance_m"]) * 1000.0, 4),
                alarm_contacts=alarm_rows,
                post_stop_command_writes=len(post_stop_writes),
                chain_clean=assess102["criteria"]["chain_clean"],
                unauthorized=assess102["criteria"]["unauthorized"],
                paired_v_outcome=dict(
                    block_id="R41A_C51",
                    arm="V",
                    run_id=c51_v["run_id"],
                    safety_stop=0,
                    at42=int(c51_v["at42"]),
                    final_phase=c51_v["final_phase"],
                    final_xy_mm=float(c51_v["final_xy_mm"]),
                    measured_exit_ms=float(c51_v["measured_exit_ms"]),
                ),
            ),
            wg_v2_table_a_summary=dict(
                total_started_cells=len(all_rows),
                table_a_safety_stops=0,
                non_b_safety_stops=0,
                b_table_b_nose_stops=1,
                min_wrist_a_mm_overall=round(min(wra_all), 3),
                median_wrist_a_mm_overall=round(median(wra_all), 3),
                min_wrist_a_mm_non_b=round(min(wra_non_b), 3),
                wg_triggers_total=sum(int(r["wg_triggers"]) for r in all_rows),
                wg_safe_retract_lifts_total=sum(int(r["wg_safe_retract_lifts"]) for r in all_rows),
                s0_falsification_proof=[
                    dict(
                        block_id=r["block_id"],
                        at42=int(r["at42"]),
                        full_acceptance=int(r["full_acceptance"]),
                        safety_stop=int(r["safety_stop"]),
                        min_wrist_a_mm=float(r["min_wrist_a_mm"]),
                        wg_triggers=int(r["wg_triggers"]),
                        wg_safe_retract_lifts=int(r["wg_safe_retract_lifts"]),
                        final_phase=r["final_phase"],
                        abort_reason=r["abort_reason"],
                    )
                    for r in stage_rows["S0"]
                ],
            ),
        ),
    )

    a_by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in stage_rows["A"]:
        a_by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    aa_pairs = []
    for bid in sorted(a_by_blk):
        va, vb = a_by_blk[bid]["V_A"], a_by_blk[bid]["V_B"]
        tca, tcb = recount_mod.time_cost_s(va), recount_mod.time_cost_s(vb)
        aa_pairs.append(
            dict(
                block_id=bid,
                template=va["template"],
                delay_ms=int(va["delay_ms"]),
                va_at42=int(va["at42"]),
                vb_at42=int(vb["at42"]),
                va_full=int(va["full_acceptance"]),
                vb_full=int(vb["full_acceptance"]),
                va_stop=int(va["safety_stop"]),
                vb_stop=int(vb["safety_stop"]),
                va_time_cost_s=round(tca, 2),
                vb_time_cost_s=round(tcb, 2),
                abs_time_diff_s=round(abs(tca - tcb), 2),
                va_phase=va["final_phase"],
                vb_phase=vb["final_phase"],
                va_wrA_mm=float(va["min_wrist_a_mm"]),
                vb_wrA_mm=float(vb["min_wrist_a_mm"]),
                va_lifts=int(va["wg_safe_retract_lifts"]),
                vb_lifts=int(vb["wg_safe_retract_lifts"]),
            )
        )
    _write_json(
        REPORT / "aa_variance.json",
        dict(
            n_pairs=len(aa_pairs),
            binary_agreement_at42=sum(1 for p in aa_pairs if p["va_at42"] == p["vb_at42"]),
            binary_agreement_full=sum(1 for p in aa_pairs if p["va_full"] == p["vb_full"]),
            safety_stops=0,
            max_abs_time_diff_s=max(p["abs_time_diff_s"] for p in aa_pairs),
            pairs=aa_pairs,
        ),
    )

    f_rows = stage_rows["F"]
    f_by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in f_rows:
        f_by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    f_by_tmpl: dict[str, dict[str, dict[str, object]]] = {}
    for tmpl in ("F3", "SL"):
        f_by_tmpl[tmpl] = {}
        for arm in ("W0T0", "W1T0", "W0T1", "W1T1"):
            sub = [r for r in f_rows if r["template"] == tmpl and r["arm"] == arm]
            f_by_tmpl[tmpl][arm] = dict(
                n=len(sub),
                at42=sum(int(r["at42"]) for r in sub),
                delivered_exit42=sum(int(r["delivered_exit42"]) for r in sub),
                full_acceptance=sum(int(r["full_acceptance"]) for r in sub),
                mean_time_cost_s=round(mean(recount_mod.time_cost_s(r) for r in sub), 4),
                w_handoffs=sum(int(r["w_handoffs"]) for r in sub),
                t_wh_arm_admit=sum(int(r["t_wh_arm_admit"]) for r in sub),
                t_divergences_gated=sum(int(r["t_divergences_gated"]) for r in sub),
            )
    f_paired = {}
    for name, a0, a1 in [
        ("W_given_T0", "W0T0", "W1T0"),
        ("W_given_T1", "W0T1", "W1T1"),
        ("T_given_W0", "W0T0", "W0T1"),
        ("T_given_W1", "W1T0", "W1T1"),
        ("W1T1_vs_W0T0", "W0T0", "W1T1"),
    ]:
        ps = [(f_by_blk[b][a0], f_by_blk[b][a1]) for b in sorted(f_by_blk)]
        f_paired[name] = dict(
            at42=recount_mod.summarize_paired_binary(ps, "at42"),
            delivered_exit42=recount_mod.summarize_paired_binary(ps, "delivered_exit42"),
            full_acceptance=recount_mod.summarize_paired_binary(ps, "full_acceptance"),
            time_cost=recount_mod.summarize_paired_time(ps),
        )
    _write_json(
        REPORT / "f_2x2_analysis.json", dict(by_template=f_by_tmpl, paired_contrasts=f_paired)
    )

    c_rows = stage_rows["C"]
    c_by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in c_rows:
        c_by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    c_pairs = [(c_by_blk[b]["B"], c_by_blk[b]["V"]) for b in sorted(c_by_blk)]
    by_delay = {
        f"{dms}ms": dict(
            at42=recount_mod.summarize_paired_binary(
                [(b, v) for b, v in c_pairs if b["delay_ms"] == dms], "at42"
            ),
            full_acceptance=recount_mod.summarize_paired_binary(
                [(b, v) for b, v in c_pairs if b["delay_ms"] == dms], "full_acceptance"
            ),
            time_cost=recount_mod.summarize_paired_time(
                [(b, v) for b, v in c_pairs if b["delay_ms"] == dms]
            ),
        )
        for dms in ("0", "40")
    }
    by_order = {
        f"{fa}_first": dict(
            at42=recount_mod.summarize_paired_binary(
                [
                    (b, v)
                    for b, v in c_pairs
                    if (b["position"] == "1" if fa == "B" else v["position"] == "1")
                ],
                "at42",
            ),
            full_acceptance=recount_mod.summarize_paired_binary(
                [
                    (b, v)
                    for b, v in c_pairs
                    if (b["position"] == "1" if fa == "B" else v["position"] == "1")
                ],
                "full_acceptance",
            ),
            time_cost=recount_mod.summarize_paired_time(
                [
                    (b, v)
                    for b, v in c_pairs
                    if (b["position"] == "1" if fa == "B" else v["position"] == "1")
                ]
            ),
        )
        for fa in ("B", "V")
    }
    milestones = {
        arm: {
            col: (
                round(median(_num_list([r for r in c_rows if r["arm"] == arm], col)), 1)
                if _num_list([r for r in c_rows if r["arm"] == arm], col)
                else None
            )
            for col in (
                "first_settled_ms",
                "last_detach_ms",
                "last_settled_ms",
                "measured_exit_ms",
                "credible_claim_ms",
                "caller_ack_ms",
            )
        }
        for arm in ("B", "V")
    }
    non_full_v = [
        dict(
            block_id=v["block_id"],
            template=v["template"],
            delay_ms=int(v["delay_ms"]),
            v_at42=int(v["at42"]),
            v_exit42=int(v["delivered_exit42"]),
            v_ifd=int(v["internal_false_done"]),
            v_final_phase=v["final_phase"],
            v_abort_reason=v["abort_reason"],
            v_final_xy_mm=float(v["final_xy_mm"]) if v["final_xy_mm"] not in ("", "NA") else None,
            v_measured_exit_ms=float(v["measured_exit_ms"])
            if v["measured_exit_ms"] not in ("", "NA")
            else None,
            b_at42=int(b["at42"]),
            b_full=int(b["full_acceptance"]),
            b_stop=int(b["safety_stop"]),
        )
        for b, v in c_pairs
        if int(v["full_acceptance"]) != 1
    ]
    _write_json(
        REPORT / "c_paired_analysis.json",
        dict(
            completed_pairs=len(c_pairs),
            unstarted_pairs=13,
            by_delay=by_delay,
            by_order=by_order,
            milestones_median_ms=milestones,
            non_full_v_runs=non_full_v,
        ),
    )

    q_by_blk: dict[str, dict[str, dict[str, str]]] = {}
    for r in stage_rows["Q"]:
        q_by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
    q_pairs_detail = []
    for bid in sorted(q_by_blk):
        v, q = q_by_blk[bid]["V"], q_by_blk[bid]["Q"]
        v_rec = json.loads(
            (STAGE_DIRS["Q"] / v["run_id"] / "record.json").read_text(encoding="utf-8")
        )
        q_rec = json.loads(
            (STAGE_DIRS["Q"] / q["run_id"] / "record.json").read_text(encoding="utf-8")
        )
        v_eo = [s for s in v_rec.get("shadow", []) if s.get("kind") == "overlap_v2"]
        q_eo = [s for s in q_rec.get("shadow", []) if s.get("kind") == "overlap_v2"]
        fs_v = float(v["first_settled_ms"]) if v["first_settled_ms"] not in ("", "NA") else None
        fs_q = float(q["first_settled_ms"]) if q["first_settled_ms"] not in ("", "NA") else None
        q_pairs_detail.append(
            dict(
                block_id=bid,
                template=v["template"],
                delay_ms=int(v["delay_ms"]),
                v_at42=int(v["at42"]),
                q_at42=int(q["at42"]),
                v_full=int(v["full_acceptance"]),
                q_full=int(q["full_acceptance"]),
                v_time_cost_s=round(recount_mod.time_cost_s(v), 2),
                q_time_cost_s=round(recount_mod.time_cost_s(q), 2),
                time_saved_s=round(recount_mod.time_cost_s(v) - recount_mod.time_cost_s(q), 2),
                v_eo_handoffs=int(v["eo_handoffs"]),
                q_eo_handoffs=int(q["eo_handoffs"]),
                q_eo_rc_rescues=int(q["eo_rc_rescues"]),
                v_w_handoffs=int(v["w_handoffs"]),
                q_w_handoffs=int(q["w_handoffs"]),
                first_settled_diff_ms_v_minus_q=round(fs_v - fs_q, 1) if (fs_v and fs_q) else None,
                v_eo_result=v_eo[0]["result"] if v_eo else None,
                v_eo_clear=v_eo[0]["clear"] if v_eo else None,
                q_eo_result=q_eo[0]["result"] if q_eo else None,
                q_eo_clear=q_eo[0]["clear"] if q_eo else None,
                q_eo_legacy_clear=q_eo[0].get("legacy_clear") if q_eo else None,
                q_eo_min_tcp_z_mm=round(q_eo[0]["min_tcp_z_mm"], 2)
                if (q_eo and q_eo[0].get("min_tcp_z_mm") is not None)
                else None,
                q_eo_median_dist_mm=round(q_eo[0]["median_distance_mm"], 2)
                if (q_eo and q_eo[0].get("median_distance_mm") is not None)
                else None,
            )
        )
    _write_json(
        REPORT / "q_analysis.json",
        dict(
            campaign="r41b-q-v3",
            exec_git_sha=json.loads(
                (STAGE_DIRS["Q"] / "preflight.json").read_text(encoding="utf-8")
            )["exec_git_sha"],
            aborted_pre_run_attempts=[
                dict(
                    campaign="r41b-q-v1",
                    physics_cells_completed=0,
                    cause="pre-fork OpenBLAS multi-thread guard",
                ),
                dict(
                    campaign="r41b-q-v2",
                    physics_cells_completed=0,
                    cause="pre-supervisor campaign binding check fixed in 8a13c25d",
                ),
            ],
            pairs=q_pairs_detail,
        ),
    )

    rec_out = recount_mod.recount()
    _write_json(REPORT / "recount.json", rec_out)

    files = [
        dict(
            path=p.relative_to(ROOT).as_posix(),
            bytes=p.stat().st_size,
            sha256=recount_mod.sha256_file(p),
        )
        for p in sorted(REPORT.rglob("*"))
        if p.is_file() and p.name != "manifest.json"
    ]
    _write_json(REPORT / "manifest.json", dict(files=files, count=len(files)))
    print(f"EXPORT_OK files={len(files)}")


if __name__ == "__main__":
    export_all()
