"""Locked R44 experimental design, receipt-bound authorization guard, and 4-layer quota control.

IMPORTANT:
- `LAUNCH_AUTHORIZED` remains hard-locked to `False` so bare calls to `assert_authorized()` ALWAYS
  fail.
- Under `docs/plans/R44_AGY_OVERNIGHT.md` + `docs/plans/R44_AGY_OVERNIGHT.json` (commit M),
  runtime authorization evaluates dynamically ONLY when a verified external `LAUNCH_RECEIPT.json`
  binds M, P, E, L, original host assets, clean git tree, UTC window, STOP absence, locked matrix
  SHAs, locked policy SHA, and 4-layer ticket budget (global / stage / block / cell).
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

from research.r35b import b13_terminal as terminal
from research.r35b.b2.intake import unique
from research.r36b.allocation import _templates, active_goal, goal_history
from research.r36b.g1 import grade as g1_grade
from research.r37.records import ROOT, check, digest, sha
from research.r38 import tail
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r44-agy-v1"
BRANCH = "research/r44-agy"
RECEIPT_SCHEMA = "rua.r44.launch_receipt.v1"
MAIN_SNAPSHOT = "c7c431bb9d079955a9359122d8ea334ea92f6b14"
R43_ERRATA_REF_SHA = "dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0"
PRELOCK_SHA = "f08390606af528a6230f57567ba7496b863df7da"
CHARTER_MAIN_SHA = "a7dce962b1294631d78018c90e0f031fa6c47c99"

POLICY_SHA256 = "bb3850de7b82a35e611753c80181846a5d0638dbf755848c0a21fbd8f6a2ced6"
PLANT_SHA256 = "56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7"

# Overnight UTC boundaries from docs/plans/R44_AGY_OVERNIGHT.json
NOT_BEFORE_UTC = "2026-12-31T13:10:00Z"
NO_NEW_START_UTC = "2026-12-31T23:15:00Z"
DEADLINE_UTC = "2027-01-01T00:00:00Z"
RESERVE_SECONDS = 2700.0
WHOLE_BLOCK_MIN_S_PER_CELL = 60.0
WHOLE_BLOCK_EXTRA_S = 30.0

# Hard-locked False: bare assert_authorized() without verified external LAUNCH_RECEIPT MUST refuse!
LAUNCH_AUTHORIZED = False
LAUNCH_UTC: str | None = None
DEADLINE_UTC_LOCK: str | None = None
NO_NEW_BLOCK_CUTOFF_UTC: str | None = None
AUTHORIZATION_REF = "RECEIPT_BOUND_ONLY_DEFAULT_DENY"

MAX_TOTAL_CELLS = 556
STAGE_ORDER = ("G2", "G1", "G3")
STAGE_CELL_COUNTS = {"G1": 64, "G2": 432, "G3": 60}
STAGE_ARMS_PER_BLOCK = {"G1": 4, "G2": 3, "G3": 3}
STAGES = ("G1", "G2", "G3")

# Confirmed adoption thresholds for G2 primary (R2 - V)
PRIMARY_COMPARISON = ("V", "R2")
PRIMARY_ENDPOINT = "J"
NON_INFERIORITY_AT42_MARGIN_PP = -5.0

PKG = Path(__file__).resolve().parent
DEFAULT_RECEIPT_PATH = ROOT / "reports/r44/LAUNCH_RECEIPT.json"
DEFAULT_LOCK_PATH = Path.home() / ".cache/rua/r35-physics.lock"

BLOCKS_FILES = {
    "G1": PKG / "blocks_g1.csv",
    "G2": PKG / "blocks_g2.csv",
    "G3": PKG / "blocks_g3.csv",
}
BLOCKS_SHA256 = {
    "G1": "c4530a96822f10db1e65574b09a279119cbdce22f557108d3a48c48ed0eb1b13",
    "G2": "cb1d258b541ec1f3a61c006f3633777634f9011d758742208a29c694b893ac29",
    "G3": "32ddc4136cf762218bf47efc7a482a32c31bdd60bf7abe9811a644f99e799f0c",
}

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_ALL_CELLS_CACHE: dict[str, dict] | None = None


def _parse_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    check(dt.tzinfo is not None, f"non-UTC timestamp: {ts}")
    return dt.astimezone(UTC)


def experiments_root(base: Path | None = None) -> Path:
    return base if base is not None else Path.home() / "rua-experiments"


def target(stage: str, base: Path | None = None) -> Path:
    check(stage in STAGES, f"unknown R44 stage: {stage}")
    return experiments_root(base) / f"{CAMPAIGN}-{stage}"


def verify_policy_lock() -> str:
    p = PKG / "policy.py"
    check(p.is_file(), "missing research/r44/policy.py")
    actual = hashlib.sha256(p.read_bytes()).hexdigest()
    check(actual == POLICY_SHA256, f"R44 policy.py SHA drift: {actual}")
    return actual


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
    return experiments_root(base) / f"{CAMPAIGN}-STOP.json"


def check_stop_free(base: Path | None = None) -> None:
    p = stop_path(base)
    if p.is_file() or os.path.lexists(p):
        raise RuntimeError(f"R44 global STOP active: {p.name}")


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


def all_cells_index() -> dict[str, dict]:
    """Return unique run_id -> expanded cell mapping across all 556 R44 cells."""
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
    """Four-layer quota & ticket accounting across ALL r44-agy-v1-* dirs (incl. moved/prefault).

    Counts every started-*.json ticket regardless of whether trajectories exist or packets were
    received. Rejects duplicate run_ids, unregistered run_ids, wrong arm/stage/block, or cell hash
    mismatch. Never refunds aborted or empty tickets.
    """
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
            check(
                isinstance(rid, str) and rid == fname_rid,
                f"ticket filename/run_id mismatch: {tp.name}",
            )
            check(rid in idx, f"unregistered R44 ticket run_id: {rid}")
            check(rid not in seen_run_ids, f"duplicate R44 ticket for run_id {rid}")
            cell = idx[rid]
            expected_cell_hash = g1_grade._hash(cell)
            check(
                raw.get("cell") == expected_cell_hash,
                f"ticket cell hash mismatch for {rid}",
            )
            if "campaign" in raw:
                check(raw["campaign"] == CAMPAIGN, f"wrong campaign in ticket {rid}")
            if "stage" in raw:
                check(raw["stage"] == cell["stage"], f"wrong stage in ticket {rid}")
            if "block_id" in raw:
                check(raw["block_id"] == cell["block_id"], f"wrong block_id in ticket {rid}")
            if "arm" in raw:
                check(raw["arm"] == cell["arm"], f"wrong arm in ticket {rid}")
            st = cell["stage"]
            bid = cell["block_id"]
            seen_run_ids[rid] = tp.name
            by_stage[st] = by_stage.get(st, 0) + 1
            by_block[bid] = by_block.get(bid, 0) + 1
            tickets.append(
                dict(
                    run_id=rid,
                    stage=st,
                    block_id=bid,
                    arm=cell["arm"],
                    dir_name=d.name,
                    execution_sha=raw.get("execution_sha") or raw.get("git_sha"),
                )
            )

    total = len(seen_run_ids)
    check(total <= MAX_TOTAL_CELLS, f"R44 global ticket count exceeds cap: {total}")
    for st, cnt in by_stage.items():
        check(cnt <= STAGE_CELL_COUNTS[st], f"R44 {st} ticket count exceeds cap: {cnt}")
    for bid, cnt in by_block.items():
        st = next(t["stage"] for t in tickets if t["block_id"] == bid)
        check(cnt <= STAGE_ARMS_PER_BLOCK[st], f"R44 block {bid} ticket count exceeds cap: {cnt}")

    return dict(
        total=total,
        by_stage=by_stage,
        by_block=by_block,
        run_ids=set(seen_run_ids.keys()),
        tickets=tickets,
    )


def count_started_cells(base: Path | None = None) -> int:
    return int(audit_campaign_tickets(base=base)["total"])


def verify_git_binding(execution_sha: str, *, repo_root: Path = ROOT) -> dict[str, str]:
    """Verify clean tree, P ancestor of E, and HEAD == L (direct receipt-only child of E)."""
    check(bool(_HEX40_RE.match(execution_sha)), f"invalid 40-hex execution_sha: {execution_sha}")

    def _git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=repo_root, text=True).strip()

    status = _git("status", "--porcelain")
    check(status == "", f"dirty git working tree refuses physics launch: {status[:120]}")
    head = _git("rev-parse", "HEAD")
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    check(branch == BRANCH, f"wrong git branch: {branch} != {BRANCH}")

    # P must be an ancestor of E
    rc_anc = subprocess.run(
        ["git", "merge-base", "--is-ancestor", PRELOCK_SHA, execution_sha],
        cwd=repo_root,
        check=False,
    ).returncode
    check(rc_anc == 0, f"prelock P ({PRELOCK_SHA}) is not ancestor of E ({execution_sha})")

    # E must be ancestor of HEAD (L)
    rc_he = subprocess.run(
        ["git", "merge-base", "--is-ancestor", execution_sha, head],
        cwd=repo_root,
        check=False,
    ).returncode
    check(rc_he == 0, f"execution E ({execution_sha}) is not ancestor of HEAD ({head})")

    # HEAD must be L = direct child of E with ONLY reports/r44/LAUNCH_RECEIPT.json added
    parent = _git("rev-parse", "HEAD^")
    check(
        parent == execution_sha,
        f"HEAD ({head}) is not direct child L of E ({execution_sha}); parent={parent}",
    )
    changed = [x for x in _git("diff", "--name-only", f"{execution_sha}..{head}").splitlines() if x]
    check(
        changed == ["reports/r44/LAUNCH_RECEIPT.json"],
        f"L commit diff vs E must be ONLY reports/r44/LAUNCH_RECEIPT.json, got: {changed}",
    )
    return dict(head_sha=head, execution_sha=execution_sha, branch=branch)


def load_and_verify_receipt(
    receipt_path: Path,
    *,
    stage: str | None = None,
    require_git: bool = True,
    require_host_plant: bool = True,
    base: Path | None = None,
    repo_root: Path = ROOT,
) -> dict:
    p = Path(receipt_path)
    if not p.is_file():
        raise RuntimeError(f"R44 physical launch is NOT authorized (missing receipt: {p.name})")
    rec = json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=unique)
    check(rec.get("schema") == RECEIPT_SCHEMA, f"bad receipt schema: {rec.get('schema')}")
    check(rec.get("campaign") == CAMPAIGN, f"bad receipt campaign: {rec.get('campaign')}")
    check(rec.get("branch") == BRANCH, f"bad receipt branch: {rec.get('branch')}")
    check(rec.get("charter_main_sha") == CHARTER_MAIN_SHA, "receipt charter_main_sha M mismatch")
    check(rec.get("source_main_sha") == MAIN_SNAPSHOT, "receipt source_main_sha mismatch")
    check(rec.get("r43_errata_sha") == R43_ERRATA_REF_SHA, "receipt r43_errata_sha mismatch")
    check(rec.get("prelock_sha") == PRELOCK_SHA, "receipt prelock_sha P mismatch")
    exec_sha = rec.get("execution_sha", "")
    check(bool(_HEX40_RE.match(str(exec_sha))), f"invalid receipt execution_sha: {exec_sha}")
    check(rec.get("policy_sha256") == POLICY_SHA256, "receipt policy_sha256 mismatch")
    check(rec.get("plant_sha256") == PLANT_SHA256, "receipt plant_sha256 mismatch")
    check(rec.get("blocks_sha256") == BLOCKS_SHA256, "receipt blocks_sha256 mismatch")
    check(rec.get("max_starts_including_aborts") == MAX_TOTAL_CELLS, "receipt cap mismatch")
    check(rec.get("not_before_utc") == NOT_BEFORE_UTC, "receipt not_before_utc mismatch")
    check(rec.get("no_new_start_utc") == NO_NEW_START_UTC, "receipt no_new_start_utc mismatch")
    check(rec.get("deadline_utc") == DEADLINE_UTC, "receipt deadline_utc mismatch")
    check(rec.get("ci_status") == "success", "receipt requires E GitHub push CI success")
    check(rec.get("ci_head_sha") == exec_sha, "receipt ci_head_sha must match E")
    check(
        isinstance(rec.get("ci_url"), str) and rec["ci_url"].startswith("https://github.com/"),
        "receipt missing valid ci_url",
    )
    enabled = rec.get("enabled_stages")
    check(isinstance(enabled, dict), "receipt missing enabled_stages")
    if stage is not None:
        check(stage in STAGES, f"unknown R44 stage: {stage}")
        check(enabled.get(stage) is True, f"stage {stage} is disabled in LAUNCH_RECEIPT.json")

    verify_policy_lock()
    verify_matrix_locks()

    if require_host_plant:
        check(tail.PLANT.is_file(), f"missing frozen host plant: {tail.PLANT}")
        check(sha(tail.PLANT) == PLANT_SHA256, "frozen host plant SHA drift")
        check(DEFAULT_LOCK_PATH.is_file(), "missing shared host physics lock")
        check(
            experiments_root(base).resolve() == (Path.home() / "rua-experiments").resolve(),
            "R44 physical runs restricted to original host $HOME/rua-experiments",
        )

    git_info: dict[str, str] = {}
    if require_git:
        git_info = verify_git_binding(exec_sha, repo_root=repo_root)

    return dict(receipt=rec, receipt_sha256=sha(p), git=git_info)


def assert_authorized(
    *,
    needed_s: float = 210.0,
    needed_cells: int = 3,
    stage: str | None = None,
    block_id: str | None = None,
    run_id: str | None = None,
    base: Path | None = None,
    receipt_path: Path | None = None,
    require_git: bool = True,
    require_host_plant: bool = True,
    now_utc: datetime | None = None,
    repo_root: Path = ROOT,
) -> dict:
    """Default-deny runtime gate. Refuses bare launch; allows ONLY verified receipt + 4-layer ok."""
    if receipt_path is None:
        raise RuntimeError(
            "R44 physical launch is NOT authorized (LAUNCH_AUTHORIZED=False; "
            "verified external LAUNCH_RECEIPT.json required)."
        )
    bound = load_and_verify_receipt(
        receipt_path,
        stage=stage,
        require_git=require_git,
        require_host_plant=require_host_plant,
        base=base,
        repo_root=repo_root,
    )
    rec = bound["receipt"]
    check_stop_free(base=base)

    now = now_utc.astimezone(UTC) if now_utc is not None else datetime.now(UTC)
    effective_start = max(
        _parse_utc(NOT_BEFORE_UTC),
        _parse_utc(rec["charter_published_utc"]),
        _parse_utc(rec["receipt_utc"]),
    )
    no_new = _parse_utc(NO_NEW_START_UTC)
    deadline = _parse_utc(DEADLINE_UTC)
    check(now >= effective_start, "clock before R44 effective launch time")
    check(now < no_new, "past R44 no-new-start cutoff (08:15 JST / 23:15Z); settlement only")
    rem_to_cutoff = (no_new - now).total_seconds()
    rem_to_deadline = (deadline - now).total_seconds()
    check(
        rem_to_cutoff >= needed_s,
        f"insufficient time before 08:15 JST cutoff ({rem_to_cutoff:.1f}s < {needed_s:.1f}s)",
    )
    check(
        rem_to_deadline >= needed_s + RESERVE_SECONDS,
        f"insufficient reserve before 09:00 JST deadline ({rem_to_deadline:.1f}s)",
    )

    tkt = audit_campaign_tickets(base=base)
    check(
        tkt["total"] + needed_cells <= MAX_TOTAL_CELLS,
        f"R44 global {MAX_TOTAL_CELLS}-cell cap exceeded ({tkt['total']}+{needed_cells})",
    )
    if stage is not None:
        st_used = tkt["by_stage"].get(stage, 0)
        check(
            st_used + needed_cells <= STAGE_CELL_COUNTS[stage],
            f"R44 stage {stage} cap exceeded ({st_used}+{needed_cells})",
        )
    if stage is not None and block_id is not None:
        blk_used = tkt["by_block"].get(block_id, 0)
        check(
            blk_used + needed_cells <= STAGE_ARMS_PER_BLOCK[stage],
            f"R44 block {block_id} cap exceeded ({blk_used}+{needed_cells})",
        )
    if run_id is not None:
        idx = all_cells_index()
        check(run_id in idx, f"unregistered R44 run_id: {run_id}")
        check(run_id not in tkt["run_ids"], f"duplicate R44 start refused for run_id {run_id}")
        c = idx[run_id]
        if stage is not None:
            check(c["stage"] == stage, f"run_id {run_id} belongs to {c['stage']}, not {stage}")
        if block_id is not None:
            check(c["block_id"] == block_id, f"run_id {run_id} block mismatch")

    return dict(
        utc=now.isoformat(),
        remaining_to_cutoff_s=round(rem_to_cutoff, 1),
        remaining_to_deadline_s=round(rem_to_deadline, 1),
        consumed_cells=tkt["total"],
        remaining_cells=MAX_TOTAL_CELLS - tkt["total"],
        by_stage=dict(tkt["by_stage"]),
        execution_sha=rec["execution_sha"],
        receipt_sha256=bound["receipt_sha256"],
        head_sha=bound["git"].get("head_sha"),
    )


def reserve_ticket(
    root: Path,
    cell: dict,
    *,
    receipt_path: Path,
    base: Path | None = None,
    require_git: bool = True,
    require_host_plant: bool = True,
    now_utc: datetime | None = None,
    repo_root: Path = ROOT,
) -> tuple[Path, dict]:
    """Atomically burn 1 unique cell ticket (O_CREAT|O_EXCL + fsync) BEFORE spawning any child."""
    idx = all_cells_index()
    rid = cell.get("run_id")
    check(isinstance(rid, str) and rid in idx, f"unregistered R44 cell run_id: {rid}")
    check(cell == idx[rid], f"mutated R44 cell payload for {rid}")
    auth = assert_authorized(
        needed_s=0.0,
        needed_cells=1,
        stage=cell["stage"],
        block_id=cell["block_id"],
        run_id=rid,
        base=base,
        receipt_path=receipt_path,
        require_git=require_git,
        require_host_plant=require_host_plant,
        now_utc=now_utc,
        repo_root=repo_root,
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
        charter_main_sha=CHARTER_MAIN_SHA,
        prelock_sha=PRELOCK_SHA,
        execution_sha=auth["execution_sha"],
        head_sha=auth["head_sha"],
        receipt_sha256=auth["receipt_sha256"],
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
    if not p.exists():
        terminal._put(p, terminal.encode(payload))
        g1_grade._sync(p.parent)
    return p
