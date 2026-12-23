"""Recompute the historical cohort from its pinned individual results only."""

from collections import Counter

from r7_common import rows
from r10_campaign import GLOBAL, HIST, SRC, read, require, save


def history(out):
    final = read(SRC / "FINAL_RESULT.json")
    selected = [r for r in final["records"] if r["role"] == "EXPERT"]
    require(
        len(selected)
        == len({r["id"] for r in selected})
        == len({r["result_sha256"] for r in selected})
        == 8,
        "expert identity",
    )
    episodes = []
    for r in selected:
        c = r["condition"]
        name = r["id"]
        require(
            r["source_sha"] == HIST
            and c["collection_episode"] == name
            and c["method"] == "EXPERT"
            and c["family"] == r["family"]
            and c["mode"] == "M_FREE",
            name,
        )
        require(
            r["actual_native_requests"] == 1
            and r["model_queries_confirmed"] == 0
            and r["completed"]
            and r["trace_status"] == "RECORDED_TRACE_CHECKS_PASS"
            and not any(r[k] for k in ("technical_failure", "hard_STOP", "trace_errors")),
            name,
        )
        ticks = r["task_ticks"]
        require(
            r["native_ticks"] - ticks == 5703 == r["initialization_ticks"]
            and ticks % 250 == 0
            and ticks <= 30000,
            name,
        )
        lift = r["maximum_lift_m"] * 1000
        direction = r["directional_base_motion_m"] * 1000
        given = r["task_success"]
        require(
            r["native_grasp_ever"]
            and lift >= 20
            and given == (r["terminal_reason"] == "TASK_SUCCESS")
            and r["hold_s"] is None,
            name,
        )
        combined = given and direction >= 80
        require(combined == r["task_and_mobile_success"], name)
        episodes.append(
            dict(
                id=name,
                family=r["family"],
                mode=c["mode"],
                axis=c["axis"],
                seed=c["seed"],
                ticks=ticks,
                task_sim_s=ticks * 0.002,
                p10_intervals=ticks // 250,
                init_ticks=5703,
                total_ticks=r["native_ticks"],
                lift_mm=lift,
                directional_mm=direction,
                mobile_margin_mm=direction - 80,
                prior_grasp=r["native_grasp_ever"],
                prior_success=given,
                prior_hold_s="UNKNOWN",
                combined=combined,
                model_queries=r["model_queries_confirmed"],
                source=r["source_sha"],
                scene=r["scene_sha256"],
                result=r["result_sha256"],
                new_physical_runs=0,
            )
        )
    rows(out / "historical.csv", episodes)
    summary = dict(
        roles=dict(Counter(r["role"] for r in final["records"])),
        global_source=GLOBAL,
        old_task=sum(r["prior_success"] for r in episodes),
        mobile=sum(r["combined"] for r in episodes),
        original_ticks=sum(r["total_ticks"] for r in episodes),
        integrated_hold=None,
        raw_task_stream=False,
        missing=[
            "MOBILE_SAMPLES.private.jsonl",
            "native state/contact journal",
            "selected policy ID",
            "sealed parent mapping",
        ],
        origin="Result-level comparison. No task samples inferred from flags or ticks.",
    )
    require(
        summary["old_task"] == final["expert_grasp_lift_hold_success"]
        and summary["mobile"] == final["expert_task_and_mobile_success"],
        "summary",
    )
    save(out / "summary.json", summary)
    return f"EXPERT only. Historical task {summary['old_task']}/8, mobile {summary['mobile']}/8. Hold duration unavailable."
