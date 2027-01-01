"""Locked R45 experimental design, default-deny authorization guard, and 4-layer quota control.

IMPORTANT GOVERNANCE LOCK:
- `LAUNCH_AUTHORIZED = False` is hard-locked. No physics simulation batch may start until a formal
  R45 physical authorization is explicitly granted and bound.
- R44 remains permanently stopped (`r44-agy-v1-STOP.json` preserved untouched).
- Frozen `tail.PLANT` (`PLANT_SHA256`), `research/r45/policy.py` (`POLICY_SHA256`), and all three
  pre-registered matrices (`blocks_m.csv`, `blocks_t.csv`, `states_d.csv`) are SHA-256 locked.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from research.r35b import b13_terminal as terminal
from research.r35b.b2.intake import unique
from research.r36b.allocation import _templates, active_goal, goal_history
from research.r36b.g1 import grade as g1_grade
from research.r37.records import check, digest, sha
from research.r38 import tail
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r45-agy-v1"
BRANCH = "research/r45-agy"
PARENT_R44_SHA = "3dfd2ff71423ec03203de43df089755569ca2c13"

POLICY_SHA256 = "e6fffa874dcc75730806712edc831f592f791770ae074a8e58c8b501bba322e1"
PLANT_SHA256 = "56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7"

# Hard default-deny physical launch lock (DO NOT flip without explicit formal R45 authorization!)
LAUNCH_AUTHORIZED = False
AUTHORIZATION_REF = "PENDING_R45_PHYSICAL_AUTHORIZATION"

MAX_TOTAL_CELLS = 412
STAGES = ("M", "T", "D")
STAGE_ORDER = ("M", "D", "T")
STAGE_CELL_COUNTS = {"M": 288, "T": 60, "D": 64}
STAGE_ARMS_PER_BLOCK = {"M": 3, "T": 3, "D": 4}

PRIMARY_COMPARISON = ("V", "V_DS")
PRIMARY_ENDPOINT = "at42"

PKG = Path(__file__).resolve().parent
DEFAULT_LOCK_PATH = Path.home() / ".cache/rua/r35-physics.lock"

BLOCKS_FILES = {
    "M": PKG / "blocks_m.csv",
    "T": PKG / "blocks_t.csv",
    "D": PKG / "states_d.csv",
}
BLOCKS_SHA256 = {
    "M": "fedce9d85ccd0db14d4382232b003e2ad5e3815bc9c49e95d1c068a9ba18943f",
    "T": "a4c49996b2e33c60415296c6deeb29202034db451c235494a1000fd42aab7077",
    "D": "ead005a5b9c1c86cb2e13dccb709033b2490e81e1533c13eb42aa63dba68f5c0",
}

_ALL_CELLS_CACHE: dict[str, dict] | None = None


def experiments_root(base: Path | None = None) -> Path:
    return base if base is not None else Path.home() / "rua-experiments"


def target(stage: str, base: Path | None = None) -> Path:
    check(stage in STAGES, f"unknown R45 stage: {stage}")
    return experiments_root(base) / f"{CAMPAIGN}-{stage}"


def verify_policy_lock() -> str:
    p = PKG / "policy.py"
    check(p.is_file(), "missing research/r45/policy.py")
    actual = hashlib.sha256(p.read_bytes()).hexdigest()
    check(actual == POLICY_SHA256, f"R45 policy.py SHA drift: {actual}")
    return actual


def verify_matrix_locks(stage: str | None = None) -> dict[str, str]:
    targets = [stage] if stage else list(STAGES)
    verified: dict[str, str] = {}
    for st in targets:
        p = BLOCKS_FILES[st]
        check(p.is_file(), f"missing R45 matrix file: {p.name}")
        actual = hashlib.sha256(p.read_bytes()).hexdigest()
        check(actual == BLOCKS_SHA256[st], f"R45 {st} matrix SHA drift: {actual}")
        verified[st] = actual
    return verified


def load_blocks(stage: str) -> list[dict[str, str]]:
    check(stage in STAGES, f"unknown R45 stage: {stage}")
    verify_matrix_locks(stage)
    with BLOCKS_FILES[stage].open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def stop_path(base: Path | None = None) -> Path:
    return experiments_root(base) / f"{CAMPAIGN}-STOP.json"


def check_stop_free(base: Path | None = None) -> None:
    p = stop_path(base)
    if p.is_file() or os.path.lexists(p):
        raise RuntimeError(f"R45 global STOP active: {p.name}")


def expand_stage(stage: str) -> list[dict]:
    check(stage in STAGES, f"unknown R45 stage: {stage}")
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
        if stage == "D":
            check(origin_step == int(b["origin_step"]), f"D origin_step mismatch for {bid}")
        script = list(templates[tmpl])
        script_sha = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        n_arms = int(b["n_arms"])
        check(n_arms == STAGE_ARMS_PER_BLOCK[stage], f"unexpected arm count for {bid}")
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
                async_rt=(stage != "D"),
                transport="sync_replay" if stage == "D" else "xr",
                layout="parallel",
                obs_mode="deployable",
                max_recoveries=3,
                skills="G1",
                disturbances=script,
                script_sha256=script_sha,
                parent_r44_sha=PARENT_R44_SHA,
                blocks_sha256=BLOCKS_SHA256[stage],
            )
            if stage == "D":
                cell.update(
                    selected_from_r44_history=1,
                    source_stage=b["source_stage"],
                    source_block_id=b["source_block_id"],
                    source_arm=b["source_arm"],
                    source_run_id=b["source_run_id"],
                    stratum=b["stratum"],
                    role_note=b["role_note"],
                    source_regrasp_cmds=int(b["source_regrasp_cmds"]),
                    source_at42=int(b["source_at42"]),
                    source_J=int(b["source_J"]),
                    fork_tick=int(b["fork_tick"]),
                )
            cells.append(cell)
    check(len(cells) == STAGE_CELL_COUNTS[stage], f"cell count mismatch for {stage}")
    return cells


def all_cells_index() -> dict[str, dict]:
    global _ALL_CELLS_CACHE
    if _ALL_CELLS_CACHE is None:
        idx: dict[str, dict] = {}
        for st in STAGES:
            for c in expand_stage(st):
                rid = c["run_id"]
                check(rid not in idx, f"duplicate expanded run_id: {rid}")
                idx[rid] = c
        check(len(idx) == MAX_TOTAL_CELLS, f"expected {MAX_TOTAL_CELLS} expanded cells")
        _ALL_CELLS_CACHE = idx
    return _ALL_CELLS_CACHE


def audit_campaign_tickets(base: Path | None = None) -> dict:
    """Four-layer ticket accounting (global / stage / block / cell) across all r45-agy-v1-* dirs."""
    root = experiments_root(base)
    idx = all_cells_index()
    by_stage: dict[str, int] = {st: 0 for st in STAGES}
    by_block: dict[str, int] = {}
    seen_run_ids: dict[str, str] = {}
    tickets: list[dict] = []

    if not root.is_dir():
        return dict(total=0, by_stage=by_stage, by_block=by_block, run_ids=set(), tickets=[])

    for d in sorted(root.glob(f"{CAMPAIGN}-*")):
        if not d.is_dir():
            continue
        for tp in sorted(d.rglob("started-*.json")):
            if not tp.is_file():
                continue
            raw = json.loads(tp.read_text(encoding="utf-8"), object_pairs_hook=unique)
            fname_rid = tp.name[len("started-") : -len(".json")]
            rid = raw.get("run_id")
            check(isinstance(rid, str) and rid == fname_rid, f"ticket name mismatch: {tp.name}")
            check(rid in idx, f"unregistered R45 ticket run_id: {rid}")
            check(rid not in seen_run_ids, f"duplicate R45 ticket for run_id {rid}")
            cell = idx[rid]
            check(raw.get("cell") == g1_grade._hash(cell), f"ticket cell hash mismatch for {rid}")
            check(
                raw.get("stage") == cell["stage"]
                and raw.get("block_id") == cell["block_id"]
                and raw.get("arm") == cell["arm"],
                f"ticket identity mismatch for {rid}",
            )
            seen_run_ids[rid] = str(tp)
            by_stage[cell["stage"]] += 1
            by_block[cell["block_id"]] = by_block.get(cell["block_id"], 0) + 1
            tickets.append(raw)

    total = len(seen_run_ids)
    check(total <= MAX_TOTAL_CELLS, f"R45 global budget exceeded: {total}/{MAX_TOTAL_CELLS}")
    for st, cnt in by_stage.items():
        check(cnt <= STAGE_CELL_COUNTS[st], f"R45 {st} cap exceeded: {cnt}")
    for bid, cnt in by_block.items():
        st = next(c["stage"] for c in idx.values() if c["block_id"] == bid)
        check(cnt <= STAGE_ARMS_PER_BLOCK[st], f"R45 block {bid} cap exceeded: {cnt}")
    return dict(
        total=total,
        by_stage=by_stage,
        by_block=by_block,
        run_ids=set(seen_run_ids),
        tickets=tickets,
    )


def assert_authorized(
    *,
    stage: str | None = None,
    block_id: str | None = None,
    run_id: str | None = None,
    needed_cells: int = 0,
    base: Path | None = None,
    require_host_plant: bool = True,
) -> dict:
    """Hard default-deny physical launch guard. Refuses every launch until formal authorization."""
    if not LAUNCH_AUTHORIZED:
        raise RuntimeError(
            "R45 physical launch is NOT authorized (LAUNCH_AUTHORIZED=False; "
            f"status={AUTHORIZATION_REF}). Obtain explicit formal R45 authorization first."
        )
    check_stop_free(base)
    pol_sha = verify_policy_lock()
    mat_shas = verify_matrix_locks(stage)
    if require_host_plant:
        check(tail.PLANT.is_file(), "missing frozen tail.PLANT binary")
        check(sha(tail.PLANT) == tail.BINARY_SHA == PLANT_SHA256, "frozen plant SHA drift")
    audit = audit_campaign_tickets(base)
    check(audit["total"] + needed_cells <= MAX_TOTAL_CELLS, "R45 global cell budget exceeded")
    if stage is not None:
        check(stage in STAGES, f"unknown R45 stage: {stage}")
        check(
            audit["by_stage"][stage] + needed_cells <= STAGE_CELL_COUNTS[stage],
            f"R45 stage {stage} budget exceeded",
        )
    if block_id is not None and stage is not None:
        check(
            audit["by_block"].get(block_id, 0) + needed_cells <= STAGE_ARMS_PER_BLOCK[stage],
            f"R45 block {block_id} budget exceeded",
        )
    if run_id is not None:
        check(run_id not in audit["run_ids"], f"R45 ticket already burned for {run_id}")
    return dict(
        utc=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        policy_sha256=pol_sha,
        blocks_sha256=mat_shas,
        tickets_used=audit["total"],
    )


def reserve_ticket(root: Path, cell: dict, *, base: Path | None = None) -> tuple[Path, dict]:
    """Atomically burn 1 unique cell ticket BEFORE spawning any child."""
    idx = all_cells_index()
    rid = cell.get("run_id")
    check(isinstance(rid, str) and rid in idx, f"unregistered R45 cell run_id: {rid}")
    check(cell == idx[rid], f"mutated R45 cell payload for {rid}")
    auth = assert_authorized(
        stage=cell["stage"],
        block_id=cell["block_id"],
        run_id=rid,
        needed_cells=1,
        base=base,
    )
    tpath = root / f"started-{rid}.json"
    check(not os.path.lexists(tpath), f"ticket already exists for {rid}")
    payload = dict(
        campaign=CAMPAIGN,
        stage=cell["stage"],
        order=cell["order"],
        block_id=cell["block_id"],
        position=cell["position"],
        arm=cell["arm"],
        run_id=rid,
        matrix=sha(root / "assigned.json"),
        cell=g1_grade._hash(cell),
        policy_sha256=auth["policy_sha256"],
        start_ns=time.monotonic_ns(),
        utc=auth["utc"],
    )
    terminal._put(tpath, terminal.encode(payload))
    g1_grade._sync(root)
    return tpath, payload


def request_for(cell: dict) -> MobileRequest:
    st = cell.get("stage")
    check(
        cell.get("campaign") == CAMPAIGN
        and st in STAGES
        and cell.get("blocks_sha256") == BLOCKS_SHA256[st],
        "unregistered R45 cell",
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
        "physics mismatch against R45 cell",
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
        "wrong R45 target or clock",
    )


def write_stop_marker(base: Path | None, payload: dict) -> Path:
    p = stop_path(base)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        terminal._put(p, terminal.encode(payload))
        g1_grade._sync(p.parent)
    return p
