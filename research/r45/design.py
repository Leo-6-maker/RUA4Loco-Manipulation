"""Locked R45 experimental design, receipt-bound authorization guard, and 4-layer quota control.

IMPORTANT GOVERNANCE LOCK:
- `LAUNCH_AUTHORIZED` remains hard-locked to `False` so bare calls to `assert_authorized()` ALWAYS
  refuse.
- Under `docs/plans/R45_AGY_OVERNIGHT.md` + `docs/plans/R45_AGY_OVERNIGHT.json` (commit C),
  runtime authorization evaluates dynamically ONLY when a verified external `LAUNCH_RECEIPT.json`
  binds C, source_main, closed_r44, prelock P, execution E (strict descendant of P with green push
  CI), receipt-only commit L (HEAD^ == E), original host assets, preserved R44 STOP, clean git
  tree, UTC window (2027-01-01T12:00Z .. 23:15Z / 00:00Z), R45 STOP absence, frozen file SHAs,
  and 4-layer ticket budget (global 412 / stage M=288, T=60, D=64 / block / unique cell).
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

CAMPAIGN = "r45-agy-v1"
BRANCH = "research/r45-agy"
RECEIPT_SCHEMA = "rua.r45.launch_receipt.v1"

CHARTER_MAIN_SHA = "1cf4e8577f15adf132212be45ece0cf4a323d055"
SOURCE_MAIN_SHA = "a7dce962b1294631d78018c90e0f031fa6c47c99"
CLOSED_R44_SHA = "3dfd2ff71423ec03203de43df089755569ca2c13"
PRELOCK_SHA = "2cad49d41b984db2bc455fec6043d7d556a48c17"

PROTOCOL_SHA256 = "87f0be1fe94fded7bbea6e80045dbc17344a42600ddff3f544648e7a65ef0d2b"
POLICY_SHA256 = "e6fffa874dcc75730806712edc831f592f791770ae074a8e58c8b501bba322e1"
PLANT_SHA256 = "56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7"

# Overnight UTC boundaries from docs/plans/R45_AGY_OVERNIGHT.json
NOT_BEFORE_UTC = "2027-01-01T12:00:00Z"
NO_NEW_START_UTC = "2027-01-01T23:15:00Z"
DEADLINE_UTC = "2027-01-02T00:00:00Z"
RESERVE_SECONDS = 2700.0
WHOLE_BLOCK_MIN_S_PER_CELL = 60.0
WHOLE_BLOCK_EXTRA_S = 30.0
RECENT_WINDOW_CELLS = 24
RECENT_P90_PADDING_S = 5.0

# Hard default-deny lock: bare assert_authorized() without verified external receipt MUST refuse!
LAUNCH_AUTHORIZED = False
AUTHORIZATION_REF = "RECEIPT_BOUND_ONLY_DEFAULT_DENY"

MAX_TOTAL_CELLS = 412
STAGES = ("M", "T", "D")
STAGE_ORDER = ("M", "T", "D")
STAGE_CELL_COUNTS = {"M": 288, "T": 60, "D": 64}
STAGE_ARMS_PER_BLOCK = {"M": 3, "T": 3, "D": 4}

PRIMARY_COMPARISON = ("V", "V_DS")
PRIMARY_ENDPOINT = "at42"

PKG = Path(__file__).resolve().parent
DEFAULT_RECEIPT_PATH = ROOT / "reports/r45/LAUNCH_RECEIPT.json"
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

_HEX40_RE = re.compile(r"^[0-9a-f]{40}$")
_ALL_CELLS_CACHE: dict[str, dict] | None = None


def _parse_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    check(dt.tzinfo is not None, f"non-UTC timestamp: {ts}")
    return dt.astimezone(UTC)


def experiments_root(base: Path | None = None) -> Path:
    return base if base is not None else Path.home() / "rua-experiments"


def target(stage: str, base: Path | None = None) -> Path:
    check(stage in STAGES, f"unknown R45 stage: {stage}")
    return experiments_root(base) / f"{CAMPAIGN}-{stage}"


def verify_protocol_lock() -> str:
    p = PKG / "PROTOCOL.md"
    check(p.is_file(), "missing research/r45/PROTOCOL.md")
    actual = hashlib.sha256(p.read_bytes()).hexdigest()
    check(actual == PROTOCOL_SHA256, f"R45 PROTOCOL.md SHA drift: {actual}")
    return actual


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
                parent_r44_sha=CLOSED_R44_SHA,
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
    """Four-layer ticket accounting (global / stage / block / cell) + unsettled ticket detection."""
    root = experiments_root(base)
    idx = all_cells_index()
    by_stage: dict[str, int] = {st: 0 for st in STAGES}
    by_block: dict[str, int] = {}
    seen_run_ids: dict[str, str] = {}
    unsettled_run_ids: list[str] = []
    tickets: list[dict] = []

    if not root.is_dir():
        return dict(
            total=0,
            by_stage=by_stage,
            by_block=by_block,
            run_ids=set(),
            unsettled_run_ids=[],
            tickets=[],
        )

    for d in sorted(root.glob(f"{CAMPAIGN}-*")):
        if not d.is_dir():
            continue
        ledger_rids: set[str] = set()
        lpath = d / "ledger.csv"
        if lpath.is_file():
            with lpath.open(encoding="utf-8", newline="") as fh:
                for r in csv.DictReader(fh):
                    if r.get("run_id"):
                        ledger_rids.add(r["run_id"])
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
                raw.get("campaign") == CAMPAIGN
                and raw.get("stage") == cell["stage"]
                and raw.get("block_id") == cell["block_id"]
                and raw.get("arm") == cell["arm"],
                f"ticket identity mismatch for {rid}",
            )
            seen_run_ids[rid] = str(tp.name)
            by_stage[cell["stage"]] += 1
            by_block[cell["block_id"]] = by_block.get(cell["block_id"], 0) + 1
            # A ticket is settled ONLY if its cell terminal record exists AND it appears in ledger.csv
            term_file = d / rid / ("d_summary.json" if cell["stage"] == "D" else "grade.json")
            if not (term_file.is_file() and rid in ledger_rids):
                unsettled_run_ids.append(rid)
            tickets.append(
                dict(
                    run_id=rid,
                    stage=cell["stage"],
                    block_id=cell["block_id"],
                    arm=cell["arm"],
                    dir_name=d.name,
                    execution_sha=raw.get("execution_sha"),
                    head_sha=raw.get("head_sha"),
                )
            )

    total = len(seen_run_ids)
    check(total <= MAX_TOTAL_CELLS, f"R45 global budget exceeded: {total}/{MAX_TOTAL_CELLS}")
    for st, cnt in by_stage.items():
        check(cnt <= STAGE_CELL_COUNTS[st], f"R45 {st} cap exceeded: {cnt}")
    for bid, cnt in by_block.items():
        st = next(t["stage"] for t in tickets if t["block_id"] == bid)
        check(cnt <= STAGE_ARMS_PER_BLOCK[st], f"R45 block {bid} cap exceeded: {cnt}")
    return dict(
        total=total,
        by_stage=by_stage,
        by_block=by_block,
        run_ids=set(seen_run_ids),
        unsettled_run_ids=unsettled_run_ids,
        tickets=tickets,
    )


def count_started_cells(base: Path | None = None) -> int:
    return int(audit_campaign_tickets(base=base)["total"])


def verify_git_binding(execution_sha: str, *, repo_root: Path = ROOT) -> dict[str, str]:
    """Verify clean tree, P strict ancestor of E, and HEAD == L (receipt-only direct child of E)."""
    check(bool(_HEX40_RE.match(execution_sha)), f"invalid 40-hex execution_sha: {execution_sha}")
    check(execution_sha != PRELOCK_SHA, "prelock P is NOT runnable as execution_sha E")

    def _git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=repo_root, text=True).strip()

    status = _git("status", "--porcelain")
    check(status == "", f"dirty git working tree refuses physics launch: {status[:120]}")
    head = _git("rev-parse", "HEAD")
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    check(branch == BRANCH, f"wrong git branch: {branch} != {BRANCH}")

    rc_anc = subprocess.run(
        ["git", "merge-base", "--is-ancestor", PRELOCK_SHA, execution_sha],
        cwd=repo_root,
        check=False,
    ).returncode
    check(rc_anc == 0, f"prelock P ({PRELOCK_SHA}) is not ancestor of E ({execution_sha})")

    parent = _git("rev-parse", "HEAD^")
    check(
        parent == execution_sha,
        f"HEAD ({head}) is not direct child L of E ({execution_sha}); parent={parent}",
    )
    changed = [x for x in _git("diff", "--name-only", f"{execution_sha}..{head}").splitlines() if x]
    check(
        changed == ["reports/r45/LAUNCH_RECEIPT.json"],
        f"L commit diff vs E must be ONLY reports/r45/LAUNCH_RECEIPT.json, got: {changed}",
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
        raise RuntimeError(f"R45 physical launch is NOT authorized (missing receipt: {p.name})")
    rec = json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=unique)
    check(rec.get("schema") == RECEIPT_SCHEMA, f"bad receipt schema: {rec.get('schema')}")
    check(rec.get("campaign") == CAMPAIGN, f"bad receipt campaign: {rec.get('campaign')}")
    check(rec.get("branch") == BRANCH, f"bad receipt branch: {rec.get('branch')}")
    check(rec.get("charter_main_sha") == CHARTER_MAIN_SHA, "receipt charter_main_sha C mismatch")
    check(rec.get("source_main_sha") == SOURCE_MAIN_SHA, "receipt source_main_sha mismatch")
    check(rec.get("closed_r44_sha") == CLOSED_R44_SHA, "receipt closed_r44_sha mismatch")
    check(rec.get("prelock_sha") == PRELOCK_SHA, "receipt prelock_sha P mismatch")
    exec_sha = rec.get("execution_sha", "")
    check(bool(_HEX40_RE.match(str(exec_sha))), f"invalid receipt execution_sha: {exec_sha}")
    check(exec_sha != PRELOCK_SHA, "receipt execution_sha cannot equal prelock P")
    check(rec.get("protocol_sha256") == PROTOCOL_SHA256, "receipt protocol_sha256 mismatch")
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
        check(stage in STAGES, f"unknown R45 stage: {stage}")
        check(enabled.get(stage) is True, f"stage {stage} is disabled in LAUNCH_RECEIPT.json")

    verify_protocol_lock()
    verify_policy_lock()
    verify_matrix_locks()

    if require_host_plant:
        check(tail.PLANT.is_file(), f"missing frozen host plant: {tail.PLANT}")
        check(sha(tail.PLANT) == tail.BINARY_SHA == PLANT_SHA256, "frozen host plant SHA drift")
        check(DEFAULT_LOCK_PATH.is_file(), "missing shared host physics lock")
        check(
            experiments_root(base).resolve() == (Path.home() / "rua-experiments").resolve(),
            "R45 physical runs restricted to original host $HOME/rua-experiments",
        )
        old_stop = experiments_root(base) / "r44-agy-v1-STOP.json"
        check(old_stop.is_file(), "preserved r44-agy-v1-STOP.json is missing")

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
    allow_unsettled: bool = False,
) -> dict:
    """Default-deny runtime gate. Refuses bare launch; allows ONLY verified receipt + 4-layer ok."""
    if receipt_path is None:
        raise RuntimeError(
            "R45 physical launch is NOT authorized (LAUNCH_AUTHORIZED=False; "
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
    check(now >= effective_start, "clock before R45 effective launch time")
    check(now < no_new, "past R45 no-new-start cutoff (08:15 JST / 23:15Z); settlement only")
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
    if not allow_unsettled:
        check(
            not tkt["unsettled_run_ids"],
            f"unsettled R45 ticket blocks restart (STOP required): {tkt['unsettled_run_ids']}",
        )
    # Enforce single execution_sha across all burned tickets in the campaign
    prior_execs = {t["execution_sha"] for t in tkt["tickets"] if t.get("execution_sha")}
    check(
        not prior_execs or prior_execs == {rec["execution_sha"]},
        f"multiple execution SHAs in campaign tickets: {prior_execs}",
    )

    check(
        tkt["total"] + needed_cells <= MAX_TOTAL_CELLS,
        f"R45 global {MAX_TOTAL_CELLS}-cell cap exceeded ({tkt['total']}+{needed_cells})",
    )
    if stage is not None:
        st_used = tkt["by_stage"].get(stage, 0)
        check(
            st_used + needed_cells <= STAGE_CELL_COUNTS[stage],
            f"R45 stage {stage} cap exceeded ({st_used}+{needed_cells})",
        )
    if stage is not None and block_id is not None:
        blk_used = tkt["by_block"].get(block_id, 0)
        check(
            blk_used + needed_cells <= STAGE_ARMS_PER_BLOCK[stage],
            f"R45 block {block_id} cap exceeded ({blk_used}+{needed_cells})",
        )
    if run_id is not None:
        idx = all_cells_index()
        check(run_id in idx, f"unregistered R45 run_id: {run_id}")
        check(run_id not in tkt["run_ids"], f"duplicate R45 start refused for run_id {run_id}")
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
    check(isinstance(rid, str) and rid in idx, f"unregistered R45 cell run_id: {rid}")
    check(cell == idx[rid], f"mutated R45 cell payload for {rid}")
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
