"""Locked R43 allocation, 12-hour authorization window, and single-STOP governance."""

from __future__ import annotations

import csv
import hashlib
from datetime import UTC, datetime
from pathlib import Path

from research.r36b.allocation import _templates, active_goal, goal_history
from research.r37.records import ROOT, check, digest, sha
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r43-agy-v1"
MAIN_SNAPSHOT = "eae054e181a7dddbe18301a47ac6d6e751fe6e5d"
PARENT_R42B = "eb25847087f2aab0605122f2fde1594cc2ae4601"
LAUNCH_UTC = "2026-12-31T07:15:00Z"
DEADLINE_UTC = "2026-12-31T19:15:00Z"
NO_NEW_CELL_CUTOFF_UTC = "2026-12-31T18:30:00Z"  # 45 min prior to 12h deadline
USER_GRANT_NOTE = (
    "Explicit user handoff (2026-12-31T07:07Z) to continue Route A Execution Harness development "
    "following GPT-Chat R42-B audit: fix byaw row[40]->row[42] + audit impact, fix 4200-tick "
    "deadline race, execute Stage Y wrist-yaw diagnostic, and validate R43 clean retract & "
    "evidence-gated terminal acceptance on isolated branch research/r43-agy."
)
MAX_TOTAL_CELLS = 280

BLOCKS_PATH = Path(__file__).resolve().parent / "blocks.csv"
BLOCKS_SHA256 = "9cea049483bc509f5dbd16fb9a72a7db44bb5e1d194162f309c88be44c379092"
STAGES = ("Y", "S", "S2", "M", "C", "X")
STAGE_CELL_COUNTS = {"Y": 16, "S": 16, "S2": 16, "M": 64, "C": 128, "X": 40}
REPORT = ROOT / "reports/r43"


def experiments_root() -> Path:
    return Path.home() / "rua-experiments"


def target(stage: str, *, base: Path | None = None) -> Path:
    check(stage in STAGES, f"unknown R43 stage: {stage}")
    return (base or experiments_root()) / f"{CAMPAIGN}-{stage}"


def stop_marker(*, base: Path | None = None) -> Path:
    """Single shared persistent STOP marker covering ALL R43 stages and entry points."""
    return (base or experiments_root()) / f"{CAMPAIGN}-STOP.json"


def verify_blocks_file() -> str:
    actual = sha(BLOCKS_PATH)
    check(actual == BLOCKS_SHA256, f"R43 blocks.csv SHA-256 mismatch: {actual}")
    return actual


def load_blocks(stage: str | None = None) -> list[dict[str, str]]:
    verify_blocks_file()
    with BLOCKS_PATH.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if stage is not None:
        check(stage in STAGES, f"unknown R43 stage: {stage}")
        return [r for r in rows if r["stage"] == stage]
    return rows


def count_started_cells(*, base: Path | None = None) -> int:
    root = base or experiments_root()
    total = 0
    for st in STAGES:
        sdir = target(st, base=root)
        if sdir.is_dir():
            total += sum(1 for _ in sdir.glob("started-*.json"))
    return total


def check_window_and_stop(
    stage: str,
    *,
    now_utc: datetime | None = None,
    needed_s: float = 120.0,
    base: Path | None = None,
) -> dict[str, object]:
    """Enforce single global STOP, 12h authorization window, 45-min cutoff, and 264-cell cap."""
    check(stage in STAGES, f"unknown R43 stage: {stage}")
    sm = stop_marker(base=base)
    check(
        not sm.exists(),
        f"R43 global STOP active ({sm.name}); ALL stages/entries permanently halted",
    )
    now = now_utc or datetime.now(UTC)
    launch = datetime.fromisoformat(LAUNCH_UTC.replace("Z", "+00:00"))
    deadline = datetime.fromisoformat(DEADLINE_UTC.replace("Z", "+00:00"))
    cutoff = datetime.fromisoformat(NO_NEW_CELL_CUTOFF_UTC.replace("Z", "+00:00"))
    check(now >= launch, "clock before R43 launch authorization")
    check(now < cutoff, "within 45-minute R43 cutoff; no new cells permitted")
    rem_s = (deadline - now).total_seconds()
    check(rem_s >= needed_s + 2700.0, f"insufficient window remaining ({rem_s:.0f}s)")
    consumed = count_started_cells(base=base)
    check(consumed < MAX_TOTAL_CELLS, f"R43 {MAX_TOTAL_CELLS}-cell cap reached ({consumed})")
    return dict(
        utc=now.isoformat(),
        remaining_window_s=round(rem_s, 1),
        consumed_cells=consumed,
        remaining_cells=MAX_TOTAL_CELLS - consumed,
    )


def expand_stage(stage: str) -> list[dict]:
    check(stage in STAGES, f"unknown R43 stage: {stage}")
    templates = _templates()
    cells: list[dict] = []
    order = 0
    for b in load_blocks(stage):
        bid = b["block_id"]
        tmpl = b["template"]
        delay_ms = int(b["xr_added_ms"])
        phase = int(b["phase"])
        shift = int(b["shift"])
        rel_rl = int(b["relative_rl_phase"])
        seed = int(b["vision_seed"])
        yaw_sign = int(b["yaw_sign"])
        origin_step = (2300 + shift) * 5 // 2
        check((phase - 2300 - shift) % 4 == rel_rl, f"rel_rl mismatch for {bid}")
        check(origin_step % 5 == 0, f"origin_step alignment for {bid}")
        script = list(templates[tmpl])
        script_sha = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        arms = [b["arm_1"].strip(), b["arm_2"].strip()]
        check(len(arms) == int(b["n_arms"]) == 2, f"arm count mismatch for {bid}")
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
                yaw_sign=yaw_sign,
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
                    stratum=f"r43_{stage.lower()}_{tmpl.lower()}",
                    arm=arm,
                    slot=arm,
                    policy="H1",
                    rule="stall",
                    scheduler="R1",
                    template=tmpl,
                    vision_seed=seed,
                    yaw_sign=yaw_sign,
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
                    disturbances=script,
                    script_sha256=script_sha,
                    main_snapshot=MAIN_SNAPSHOT,
                    parent_r42b=PARENT_R42B,
                    blocks_sha256=BLOCKS_SHA256,
                )
            )
    check(len(cells) == STAGE_CELL_COUNTS[stage], f"cell count mismatch for stage {stage}")
    return cells


def request_for(cell: dict) -> MobileRequest:
    check(
        cell.get("campaign") == CAMPAIGN
        and cell.get("stage") in STAGES
        and cell.get("blocks_sha256") == BLOCKS_SHA256,
        "unregistered R43 cell",
    )
    return MobileRequest(
        task_id=cell["run_id"],
        goal_xy=active_goal(cell["template"], 0),
        max_retries=3,
    )


def bind_physics(cell: dict, folder: Path, physical: dict) -> None:
    request_for(cell)
    k = cell["origin_step"]
    check(
        folder.name == cell["run_id"]
        and k == physical["origin_step"]
        and sha(folder / "disturbances.txt") == cell["script_sha256"],
        "physics mismatch against R43 cell",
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
        "wrong R43 target or clock",
    )
