"""Locked R44 experimental design, pre-authorization guard, and matrix expansion.

IMPORTANT: `LAUNCH_AUTHORIZED` is hard-locked to `False` until formal R44 launch authorization
explicitly specifies time window, total cap (<= 556), execution SHA, matrix SHAs, and STOP path.
"""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from research.r36b.allocation import _templates, active_goal, goal_history
from research.r37.records import check, digest, sha
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r44-agy-v1"
MAIN_SNAPSHOT = "c7c431bb9d079955a9359122d8ea334ea92f6b14"
R43_ERRATA_REF_SHA = "dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0"

# Hard-locked False until formal authorization commit supplies window, cap, exec SHA, and STOP!
LAUNCH_AUTHORIZED = False
LAUNCH_UTC: str | None = None
DEADLINE_UTC: str | None = None
NO_NEW_BLOCK_CUTOFF_UTC: str | None = None
AUTHORIZATION_REF = "PENDING_FORMAL_R44_AUTHORIZATION"

MAX_TOTAL_CELLS = 556
STAGE_CELL_COUNTS = {"G1": 64, "G2": 432, "G3": 60}
STAGES = ("G1", "G2", "G3")

# Pre-launch proposed adoption thresholds for G2 primary (R2 - V)
PRIMARY_COMPARISON = ("V", "R2")
PRIMARY_ENDPOINT = "J"
NON_INFERIORITY_AT42_MARGIN_PP = -5.0  # Proposed 5.0 pp tolerance; confirm & lock pre-launch

BLOCKS_FILES = {
    "G1": Path(__file__).resolve().parent / "blocks_g1.csv",
    "G2": Path(__file__).resolve().parent / "blocks_g2.csv",
    "G3": Path(__file__).resolve().parent / "blocks_g3.csv",
}
BLOCKS_SHA256 = {
    "G1": "c4530a96822f10db1e65574b09a279119cbdce22f557108d3a48c48ed0eb1b13",
    "G2": "cb1d258b541ec1f3a61c006f3633777634f9011d758742208a29c694b893ac29",
    "G3": "32ddc4136cf762218bf47efc7a482a32c31bdd60bf7abe9811a644f99e799f0c",
}


def verify_matrix_locks(stage: str | None = None) -> dict[str, str]:
    targets = [stage] if stage else list(STAGES)
    verified: dict[str, str] = {}
    for st in targets:
        p = BLOCKS_FILES[st]
        check(p.is_file(), f"missing R44 matrix file: {p.name}")
        actual = hashlib.sha256(p.read_bytes()).hexdigest()
        check(actual == BLOCKS_SHA256[st], f"R44 {st} matrix SHA drift: {actual}")
        verified[st] = actual
    return verified


def load_blocks(stage: str) -> list[dict[str, str]]:
    check(stage in STAGES, f"unknown R44 stage: {stage}")
    verify_matrix_locks(stage)
    with BLOCKS_FILES[stage].open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def stop_path(base: Path | None = None) -> Path:
    root = base if base is not None else Path.home() / "rua-experiments"
    return root / f"{CAMPAIGN}-STOP.json"


def check_stop_free(base: Path | None = None) -> None:
    p = stop_path(base)
    if p.is_file():
        raise RuntimeError(f"R44 global STOP active: {p.name}")


def count_started_cells(base: Path | None = None) -> int:
    root = base if base is not None else Path.home() / "rua-experiments"
    total = 0
    if not root.is_dir():
        return 0
    for d in sorted(root.glob(f"{CAMPAIGN}-*")):
        if d.is_dir():
            total += len(list(d.glob("started-*.json")))
    return total


def assert_authorized(
    *, needed_s: float = 180.0, needed_cells: int = 3, base: Path | None = None
) -> dict:
    """Hard gate refusing any physical launch until formal R44 authorization is locked."""
    if not LAUNCH_AUTHORIZED or not LAUNCH_UTC or not DEADLINE_UTC or not NO_NEW_BLOCK_CUTOFF_UTC:
        raise RuntimeError(
            "R44 physical launch is NOT authorized (LAUNCH_AUTHORIZED=False; pre-lock only)."
        )
    check_stop_free(base=base)
    verify_matrix_locks()
    now = datetime.now(UTC)
    launch = datetime.fromisoformat(LAUNCH_UTC.replace("Z", "+00:00"))
    deadline = datetime.fromisoformat(DEADLINE_UTC.replace("Z", "+00:00"))
    cutoff = datetime.fromisoformat(NO_NEW_BLOCK_CUTOFF_UTC.replace("Z", "+00:00"))
    check(now >= launch, "clock before R44 launch authorization")
    check(now < cutoff, "past R44 no-new-block cutoff; settlement only")
    rem_s = (deadline - now).total_seconds()
    check(rem_s >= needed_s + 2700.0, f"insufficient window for full block ({rem_s:.0f}s)")
    consumed = count_started_cells(base=base)
    check(
        consumed + needed_cells <= MAX_TOTAL_CELLS,
        f"R44 {MAX_TOTAL_CELLS}-cell cap would be exceeded ({consumed}+{needed_cells})",
    )
    return dict(
        utc=now.isoformat(),
        remaining_window_s=round(rem_s, 1),
        consumed_cells=consumed,
        remaining_cells=MAX_TOTAL_CELLS - consumed,
    )


def expand_stage(stage: str) -> list[dict]:
    check(stage in STAGES, f"unknown R44 stage: {stage}")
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
        origin_step = (2300 + shift) * 5 // 2
        check((phase - 2300 - shift) % 4 == rel_rl, f"rel_rl mismatch for {bid}")
        check(origin_step % 5 == 0, f"origin_step alignment for {bid}")
        if stage == "G1":
            check(origin_step == int(b["origin_step"]), f"G1 origin_step mismatch for {bid}")
        script = list(templates[tmpl])
        script_sha = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        n_arms = int(b["n_arms"])
        arms = [b[f"arm_{i}"].strip() for i in range(1, n_arms + 1)]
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
            cell = dict(
                run_id=run_id,
                campaign=CAMPAIGN,
                stage=stage,
                order=order,
                block_id=bid,
                position=pos,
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
                async_rt=(stage != "G1"),
                transport="sync_replay" if stage == "G1" else "xr",
                layout="parallel",
                obs_mode="deployable",
                max_recoveries=3,
                skills="G1",
                disturbances=script,
                script_sha256=script_sha,
                main_snapshot=MAIN_SNAPSHOT,
                blocks_sha256=BLOCKS_SHA256[stage],
            )
            if stage == "G1":
                cell.update(
                    selected_from_r43_history=1,
                    is_anchor=int(b["is_anchor"]),
                    source_stage=b["source_stage"],
                    source_block_id=b["source_block_id"],
                    source_arm=b["source_arm"],
                    source_run_id=b["source_run_id"],
                    fork_tick=int(b["fork_tick"]),
                    detach_bucket=b["detach_bucket"],
                )
            cells.append(cell)
    check(len(cells) == STAGE_CELL_COUNTS[stage], f"cell count mismatch for {stage}")
    return cells


def request_for(cell: dict) -> MobileRequest:
    st = cell.get("stage")
    check(
        cell.get("campaign") == CAMPAIGN
        and st in STAGES
        and cell.get("blocks_sha256") == BLOCKS_SHA256[st],
        "unregistered R44 cell",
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
        "physics mismatch against R44 cell",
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
        "wrong R44 target or clock",
    )


def write_stop_marker(base: Path | None, payload: dict) -> Path:
    p = stop_path(base)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return p
