"""Locked allocation loader and deterministic schedule expansion for R41-A.

Reads strictly from `research/r41a/blocks.csv` (verbatim byte copy of
origin/main:docs/plans/r41a/blocks.csv, SHA-256 verified before expansion).
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from research.r36b.allocation import _templates, active_goal, goal_history
from research.r37.records import ROOT, check, digest, sha
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r41a-agy-v1"
MAIN_SNAPSHOT = "1de93ea9a5d56d63f2a821f0389ea2b9d232efbe"
PARENT_H = "e038d25bbe85c941774b815d5f92ee5de6204d91"
LAUNCH_UTC = "2026-12-30T04:25:48Z"
BLOCKS_PATH = Path(__file__).resolve().parent / "blocks.csv"
BLOCKS_SHA256 = "d253f151f85333140d351b4ef6eb2064f560e76604a1c757f171eb250e945eec"
STAGES = ("A", "F", "C", "Q")
STAGE_CELL_COUNTS = {"A": 8, "F": 64, "C": 128, "Q": 16}
REPORT = ROOT / "reports/r41a"
STATE = Path.home() / ".local/state/rua" / CAMPAIGN


def verify_blocks_file() -> str:
    actual = sha(BLOCKS_PATH)
    check(actual == BLOCKS_SHA256, f"blocks.csv SHA-256 mismatch: {actual} != {BLOCKS_SHA256}")
    return actual


def load_blocks(stage: str | None = None) -> list[dict[str, str]]:
    verify_blocks_file()
    with BLOCKS_PATH.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if stage is not None:
        check(stage in STAGES, f"unknown R41-A stage: {stage}")
        return [r for r in rows if r["stage"] == stage]
    return rows


def expected_seed(block_id: str) -> int:
    h = hashlib.sha256(f"R41A/e038d25b/{block_id}".encode()).digest()
    return 10_000_000 + int.from_bytes(h[:4], "big") % 2_000_000_000


def expand_stage(stage: str) -> list[dict]:
    """Expand one stage strictly row-by-row, arm_1..arm_4 (skipping empty slots)."""
    check(stage in STAGES, f"unknown R41-A stage: {stage}")
    blocks = load_blocks(stage)
    templates = _templates()
    cells: list[dict] = []
    order = 0
    for b in blocks:
        bid = b["block_id"]
        tmpl = b["template"]
        delay_ms = int(b["xr_added_ms"])
        phase = int(b["phase"])
        shift = int(b["shift"])
        rel_rl = int(b["relative_rl_phase"])
        seed = int(b["vision_seed"])
        n_arms = int(b["n_arms"])
        check(seed == expected_seed(bid), f"seed formula mismatch for {bid}")
        check((phase - 2300 - shift) % 4 == rel_rl, f"relative_rl_phase mismatch for {bid}")

        arms = [b[f"arm_{k}"].strip() for k in (1, 2, 3, 4) if b[f"arm_{k}"].strip()]
        check(len(arms) == n_arms, f"arm count mismatch for {bid}")

        script = templates[tmpl]
        origin_step = (2300 + shift) * 5 // 2
        check(origin_step % 5 == 0, f"origin_step alignment for {bid}")
        script_sha = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()

        for pos, arm in enumerate(arms, start=1):
            order += 1
            key = dict(
                campaign=CAMPAIGN,
                stage=stage,
                block_id=bid,
                position=pos,
                arm=arm,
                template=tmpl,
                delay_ms=delay_ms,
                phase=phase,
                shift=shift,
                relative_rl_phase=rel_rl,
                vision_seed=seed,
                origin_step=origin_step,
                script_sha256=script_sha,
            )
            run_id = digest(key)[:24]
            cells.append(
                dict(
                    run_id=run_id,
                    campaign=CAMPAIGN,
                    stage=stage,
                    order=order,
                    block_id=bid,
                    position=pos,
                    stratum=f"r41a_{stage.lower()}_{tmpl.lower()}",
                    arm=arm,
                    slot=arm,
                    policy="H1",
                    rule="stall",
                    scheduler="R1",
                    template=tmpl,
                    vision_seed=seed,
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
                    parent_h=PARENT_H,
                    blocks_sha256=BLOCKS_SHA256,
                )
            )
    check(
        len(cells) == STAGE_CELL_COUNTS[stage],
        f"stage {stage}: expected {STAGE_CELL_COUNTS[stage]} cells, got {len(cells)}",
    )
    return cells


def request_for(cell: dict) -> MobileRequest:
    cells = expand_stage(cell["stage"])
    idx = cell["order"]
    check(
        type(idx) is int and 1 <= idx <= len(cells) and digest(cells[idx - 1]) == digest(cell),
        "unregistered R41-A cell",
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
        "physics mismatch against R41-A cell",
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
        "wrong R41-A target or clock",
    )


def write_expanded_schedule(out_path: Path | None = None) -> Path:
    out = out_path or (REPORT / "expanded_schedule.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "global_order",
        "stage",
        "order",
        "block_id",
        "position",
        "arm",
        "template",
        "delay_ms",
        "phase",
        "shift",
        "relative_rl_phase",
        "vision_seed",
        "origin_step",
        "run_id",
    ]
    rows_out: list[dict] = []
    g = 0
    for st in STAGES:
        for c in expand_stage(st):
            g += 1
            rows_out.append(dict(global_order=g, **{k: c[k] for k in fields[1:]}))
    with out.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows_out)
    return out


if __name__ == "__main__":
    p = write_expanded_schedule()
    print(f"WROTE {p}")
