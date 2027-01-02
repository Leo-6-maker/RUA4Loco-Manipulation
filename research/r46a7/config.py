"""Pre-locked R46-A7 frozen configuration, asset digests, and default-disabled launch guard.

Strictly preserves frozen A6 policy (`policy_a62.py`) and 24-cell counterbalanced order
(`sync_draft_24cells.csv`). Execution is DISABLED by default (`DEFAULT_LAUNCHABLE = False`)
and cannot start native simulation without an explicit future single-batch authorization ticket.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

from research.r37.records import check, sha
from research.r37.retreat import SCENE, SCENE_DIGEST
from research.r38 import tail

ROOT = Path(__file__).resolve().parents[2]

# Frozen A6 artifacts (MUST remain unchanged)
FROZEN_POLICY_PATH = ROOT / "research" / "r46a_relift" / "policy_a62.py"
FROZEN_POLICY_SHA256 = "5c050963bb7a7af7eecde6c4d8d49c27370f11bdd72ad3d1d644b2f1f3786909"
FROZEN_MATRIX_PATH = ROOT / "reports" / "r46a_relift" / "sync_draft_24cells.csv"
FROZEN_MATRIX_SHA256 = "d15de9b90623b2316028994dda46cd0d569db84dec559b541039a0e05de9a2fb"
FROZEN_CANDIDATES_PATH = ROOT / "reports" / "r46a_relift" / "sync_draft_candidates.csv"
FROZEN_CANDIDATES_SHA256 = "09a41422bdb9fe94220c44c39839fd0e182aa75080ef1ad0eb6b4ac3ea7a063d"
FROZEN_PLANT_SHA256 = tail.BINARY_SHA
FROZEN_SCENE_SHA256 = SCENE_DIGEST

# Single-batch execution caps & sync scheduling constants
DEFAULT_LAUNCHABLE = False
ALLOWED_ARMS = ("V", "LIFT_handoff")
MAX_SOURCES = 12
MAX_CELLS = 24
SMOKE_RUNS_ALLOWED = 0
ALLOWED_DELAY_MS = (0, 40)

# Synchronous deterministic delivery schedule (NEVER uses historical wall clock as control input)
# delay_ms=0 -> 2 ticks (20 ms); delay_ms=40 -> 6 ticks (60 ms)
BASE_SYNC_LAG_TICKS = 2
ACTIVE_CMD_CUTOFF_TICK = 4192
DEADLINE_TICK = 4200
DEADLINE_STEPS = 21000
FORK_CONT_TOL = 1e-7

# Source archive directories (STRICTLY READ-ONLY)
SOURCE_DIR_BY_SPLIT = {
    "dev_r44_g2": "r44-agy-v1-G2",
    "retro_r45_m": "r45-agy-v1-M",
}


def sync_lag_ticks(delay_ms: int) -> int:
    check(
        type(delay_ms) is int and delay_ms in ALLOWED_DELAY_MS,
        f"unsupported delay_ms={delay_ms!r}; must be in {ALLOWED_DELAY_MS}",
    )
    return BASE_SYNC_LAG_TICKS + (delay_ms // 10)


def verify_frozen_artifacts() -> dict[str, str]:
    """Assert frozen policy, 24-cell matrix, candidate list, and scene XML are byte-identical."""
    pol_sha = sha(FROZEN_POLICY_PATH)
    mat_sha = sha(FROZEN_MATRIX_PATH)
    cand_sha = sha(FROZEN_CANDIDATES_PATH)
    scene_sha = sha(SCENE)
    check(pol_sha == FROZEN_POLICY_SHA256, f"frozen policy drift: {pol_sha}")
    check(mat_sha == FROZEN_MATRIX_SHA256, f"frozen 24-cell matrix drift: {mat_sha}")
    check(cand_sha == FROZEN_CANDIDATES_SHA256, f"frozen 12-source list drift: {cand_sha}")
    check(scene_sha == FROZEN_SCENE_SHA256, f"frozen scene drift: {scene_sha}")
    return {
        "policy_a62_py": pol_sha,
        "sync_draft_24cells_csv": mat_sha,
        "sync_draft_candidates_csv": cand_sha,
        "scene_two_station_xml": scene_sha,
        "plant_binary_expected": FROZEN_PLANT_SHA256,
    }


def load_frozen_matrix() -> list[dict[str, str]]:
    """Load the immutable 24-cell counterbalanced order after SHA-256 verification."""
    verify_frozen_artifacts()
    with FROZEN_MATRIX_PATH.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    check(len(rows) == MAX_CELLS, f"expected {MAX_CELLS} cells, got {len(rows)}")
    return rows


def load_frozen_sources() -> list[dict[str, str]]:
    """Load the 12 unique sources in exact pre-registered order."""
    verify_frozen_artifacts()
    with FROZEN_CANDIDATES_PATH.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    check(len(rows) == MAX_SOURCES, f"expected {MAX_SOURCES} sources, got {len(rows)}")
    return rows


def source_folder(exp_root: Path, split: str, run_id: str) -> Path:
    check(split in SOURCE_DIR_BY_SPLIT, f"unknown source split: {split}")
    return exp_root / SOURCE_DIR_BY_SPLIT[split] / run_id


def assert_batch_authorized(ticket_path: Path | None) -> dict[str, Any]:
    """Fail-closed launch guard. Refuses execution by default without a signed single-batch ticket."""
    if not DEFAULT_LAUNCHABLE and ticket_path is None:
        raise PermissionError(
            "R46-A7 execution branch is NOT launchable by default (new physics quota = 0). "
            "Await GPT-Chat single-batch authorization ticket before any A7.3 run."
        )
    if ticket_path is None or not ticket_path.is_file():
        raise PermissionError(f"missing authorization ticket: {ticket_path}")
    tkt = json.loads(ticket_path.read_text(encoding="utf-8"))
    required = {
        "batch_id",
        "execution_sha",
        "ci_run_id",
        "max_cells",
        "policy_sha256",
        "matrix_sha256",
        "authorized_by",
    }
    missing = sorted(required - set(tkt.keys()))
    if missing:
        raise PermissionError(f"incomplete authorization ticket fields: {missing}")
    if int(tkt["max_cells"]) != MAX_CELLS:
        raise PermissionError(f"ticket max_cells mismatch: {tkt['max_cells']} != {MAX_CELLS}")
    if tkt["policy_sha256"] != FROZEN_POLICY_SHA256:
        raise PermissionError("ticket policy_sha256 mismatch")
    if tkt["matrix_sha256"] != FROZEN_MATRIX_SHA256:
        raise PermissionError("ticket matrix_sha256 mismatch")
    return {
        **tkt,
        "ticket_sha256": hashlib.sha256(ticket_path.read_bytes()).hexdigest(),
    }
