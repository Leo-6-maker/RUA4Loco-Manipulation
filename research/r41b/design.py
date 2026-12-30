"""Locked allocation loader for R41-B (S0 DEV proof + untouched F/C/Q + A).

Uses verbatim `research/r41b/blocks.csv` (SHA-256 identical to R41-A `blocks.csv`).
Stage S0 (2 DEV cells) tests our R41-A falsifiable prediction on R41A_A03 and R40A1_06.
Stages F (64), C (128), and Q (16) have ZERO prior executions from R41-A!
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from research.r36b.allocation import _templates, active_goal, goal_history
from research.r37.records import ROOT, check, digest, sha
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r41b-agy-v1"
PARENT_R41A = "7f14da3e0bc0ec404c254e4b5d702d118ce0406a"
MAIN_SNAPSHOT = "1de93ea9a5d56d63f2a821f0389ea2b9d232efbe"
LAUNCH_UTC = "2026-12-30T05:17:46Z"
BLOCKS_PATH = Path(__file__).resolve().parent / "blocks.csv"
BLOCKS_SHA256 = "d253f151f85333140d351b4ef6eb2064f560e76604a1c757f171eb250e945eec"
STAGES = ("S0", "A", "F", "C", "Q")
STAGE_CELL_COUNTS = {"S0": 2, "A": 8, "F": 64, "C": 128, "Q": 16}
REPORT = ROOT / "reports/r41b"

# Stage S0 (DEV falsification proof only): exact historical failure/near-miss regimes
S0_SPECS = (
    # (block_id, template, delay_ms, phase, shift, vision_seed, arm)
    ("R41B_S0_01_A03", "SL", 40, 2, -16, 1364187625, "V"),
    ("R41B_S0_02_A106", "SL", 40, 0, 40, 1427359486, "V"),
)


def verify_blocks_file() -> str:
    actual = sha(BLOCKS_PATH)
    check(actual == BLOCKS_SHA256, f"blocks.csv SHA-256 mismatch: {actual}")
    return actual


def load_blocks(stage: str | None = None) -> list[dict[str, str]]:
    verify_blocks_file()
    with BLOCKS_PATH.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if stage is not None:
        return [r for r in rows if r["stage"] == stage]
    return rows


def _make_cell(
    *,
    stage: str,
    order: int,
    block_id: str,
    position: int,
    arm: str,
    template: str,
    delay_ms: int,
    phase: int,
    shift: int,
    vision_seed: int,
    script: list[str],
) -> dict:
    origin_step = (2300 + shift) * 5 // 2
    check(origin_step % 5 == 0, f"origin_step alignment for {block_id}")
    rel_rl = (phase - 2300 - shift) % 4
    script_sha = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
    key = dict(
        campaign=CAMPAIGN,
        stage=stage,
        block_id=block_id,
        position=position,
        arm=arm,
        template=template,
        delay_ms=delay_ms,
        phase=phase,
        shift=shift,
        relative_rl_phase=rel_rl,
        vision_seed=vision_seed,
        origin_step=origin_step,
        script_sha256=script_sha,
    )
    run_id = digest(key)[:24]
    return dict(
        run_id=run_id,
        campaign=CAMPAIGN,
        stage=stage,
        order=order,
        block_id=block_id,
        position=position,
        stratum=f"r41b_{stage.lower()}_{template.lower()}",
        arm=arm,
        slot=arm,
        policy="H1",
        rule="stall",
        scheduler="R1",
        template=template,
        vision_seed=vision_seed,
        phase=phase,
        shift=shift,
        origin_step=origin_step,
        relative_rl_phase=rel_rl,
        xr_added_ms=delay_ms,
        delay_ms=delay_ms,
        duration_ticks=4200,
        init_grip=0.044,
        async_rt=True,
        transport="xr",
        layout="parallel",
        obs_mode="deployable",
        max_recoveries=3,
        skills="G1",
        physical_authorized=1,
        disturbances=list(script),
        script_sha256=script_sha,
        main_snapshot=MAIN_SNAPSHOT,
        parent_r41a=PARENT_R41A,
        blocks_sha256=BLOCKS_SHA256,
    )


def expand_stage(stage: str) -> list[dict]:
    check(stage in STAGES, f"unknown R41-B stage: {stage}")
    templates = _templates()
    cells: list[dict] = []
    if stage == "S0":
        for idx, (bid, tmpl, delay_ms, phase, shift, seed, arm) in enumerate(S0_SPECS, start=1):
            cells.append(
                _make_cell(
                    stage="S0",
                    order=idx,
                    block_id=bid,
                    position=1,
                    arm=arm,
                    template=tmpl,
                    delay_ms=delay_ms,
                    phase=phase,
                    shift=shift,
                    vision_seed=seed,
                    script=templates[tmpl],
                )
            )
        return cells

    order = 0
    for b in load_blocks(stage):
        bid = b["block_id"]
        tmpl = b["template"]
        delay_ms = int(b["xr_added_ms"])
        phase = int(b["phase"])
        shift = int(b["shift"])
        rel_rl = int(b["relative_rl_phase"])
        seed = int(b["vision_seed"])
        check((phase - 2300 - shift) % 4 == rel_rl, f"rel_rl mismatch for {bid}")
        arms = [b[f"arm_{k}"].strip() for k in (1, 2, 3, 4) if b[f"arm_{k}"].strip()]
        check(len(arms) == int(b["n_arms"]), f"arm count mismatch for {bid}")
        for pos, arm in enumerate(arms, start=1):
            order += 1
            cells.append(
                _make_cell(
                    stage=stage,
                    order=order,
                    block_id=bid,
                    position=pos,
                    arm=arm,
                    template=tmpl,
                    delay_ms=delay_ms,
                    phase=phase,
                    shift=shift,
                    vision_seed=seed,
                    script=templates[tmpl],
                )
            )
    check(len(cells) == STAGE_CELL_COUNTS[stage], f"stage {stage} count mismatch")
    return cells


def request_for(cell: dict) -> MobileRequest:
    cells = expand_stage(cell["stage"])
    idx = cell["order"]
    check(
        type(idx) is int and 1 <= idx <= len(cells) and digest(cells[idx - 1]) == digest(cell),
        "unregistered R41-B cell",
    )
    return MobileRequest(
        task_id=cell["run_id"],
        goal_xy=active_goal(cell["template"], 0),
        max_retries=3,
    )


def target(stage: str) -> Path:
    return Path.home() / "rua-experiments" / f"{CAMPAIGN}-{stage}"


def stop_marker() -> Path:
    return Path.home() / "rua-experiments" / f"{CAMPAIGN}-STOP.json"


def bind_physics(cell: dict, folder: Path, physical: dict) -> None:
    request_for(cell)
    k = cell["origin_step"]
    check(
        folder.name == cell["run_id"]
        and k == physical["origin_step"]
        and sha(folder / "disturbances.txt") == cell["script_sha256"],
        "physics mismatch against R41-B cell",
    )
    goals = [
        [t, list(xy)]
        for t, xy in goal_history(cell["template"])
        if k + 5 * t < physical["end_step"]
    ]
    check(
        goals
        and goals == physical["goal_history"]
        and [physical["goal_tick"], list(physical["goal_xy"])] == goals[-1],
        "wrong R41-B target or clock",
    )
