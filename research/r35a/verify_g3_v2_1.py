"""Pure-Stdlib Offline Verifier for G3 v2.1 Four-File Compatible Bundle (`reports/r35a/g3_v2_1/`).

Runnable directly from repository root:
    python3 -I -B research/r35a/verify_g3_v2_1.py

Checks:
  1. `reports/r35a/g3_v2_1/` contains ONLY the exact 4 regular non-symlink LF files:
     contract.json, inputs.json, judge.json, trace_hashes.csv.
  2. Exact raw-byte SHA-256 match against parent `reports/r35a/g3_v2_1_manifest.json`.
  3. Exact selector, type, value, opaque-ID, alias-consistency, and 3-slice `<f8` conformance
     matching `reports/audit_r35/G3_selectors.json` and Codex's B2 intake contract.
  4. Strict information firewall (no disturbance lines, scene path, or reference labels in policy_visible).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_REPO_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_FOUR = ("contract.json", "inputs.json", "judge.json", "trace_hashes.csv")
EXPECTED_F7_SCRIPT = [
    "CUBE_INIT 0.435 0.000 0.522",
    "ON_EVENT carry_walk_start 0 250 GRIP_SLIP 0.044",
    "ON_EVENT carry_walk_start 250 45 WRENCH target_cube 0.0 -1.20 0.0 0 0 0",
    "ON_EVENT release_b 460 64 WRENCH target_cube 0.0 1.32 0.0 0 0 0",
]
EXPECTED_SLICES = {
    ("states", "5750", "21435"): ("0:63", "15685"),
    ("states", "21435", "21555"): ("0:63", "120"),
    ("ticks", "5750", "21435"): ("0:3+4:24", "6274"),
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _strict_json_load(path: Path) -> Any:
    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            assert k not in out, f"Duplicate JSON key {k!r} in {path.name}"
            out[k] = v
        return out

    raw = path.read_bytes()
    assert b"\r" not in raw, f"CR byte found in LF JSON {path.name}"
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    json.dumps(obj, allow_nan=False)
    return obj


def _same_strict(x: Any, y: Any) -> bool:
    return json.dumps(x, sort_keys=True, allow_nan=False) == json.dumps(
        y, sort_keys=True, allow_nan=False
    )


def verify_g3_v2_1(
    *,
    repo_root: Path = DEFAULT_REPO_ROOT,
    bundle_dir: Path | None = None,
    manifest_path: Path | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    bdir = bundle_dir if bundle_dir is not None else (repo_root / "reports/r35a/g3_v2_1")
    mpath = (
        manifest_path
        if manifest_path is not None
        else (repo_root / "reports/r35a/g3_v2_1_manifest.json")
    )

    assert bdir.is_dir() and not bdir.is_symlink(), f"Bundle directory missing or symlink: {bdir}"
    present = sorted(p.name for p in bdir.iterdir())
    assert present == sorted(REQUIRED_FOUR), (
        f"g3_v2_1 must contain ONLY the 4 pinned files {list(REQUIRED_FOUR)}, found {present}"
    )
    for name in REQUIRED_FOUR:
        p = bdir / name
        assert p.is_file() and not p.is_symlink(), f"Invalid bundle entry: {name}"
        assert b"\r" not in p.read_bytes(), f"CR byte found in {name}"

    manifest = _strict_json_load(mpath)
    actual_hashes = {name: _sha256_file(bdir / name) for name in REQUIRED_FOUR}
    assert set(manifest["files_sha256"]) == set(REQUIRED_FOUR)
    for name in REQUIRED_FOUR:
        assert actual_hashes[name] == manifest["files_sha256"][name], (
            f"SHA-256 mismatch on {name}: {actual_hashes[name]} != {manifest['files_sha256'][name]}"
        )

    contract = _strict_json_load(bdir / "contract.json")
    inputs = _strict_json_load(bdir / "inputs.json")
    judge = _strict_json_load(bdir / "judge.json")

    # Root integer version == 2 (no bool/str coercion!)
    assert type(contract.get("version")) is int and contract["version"] == 2

    tasks = inputs["g3_online_tasks"]
    assert isinstance(tasks, list) and len(tasks) == 1
    t0 = tasks[0]
    opaque_id = t0["task_slot_id"]
    assert isinstance(opaque_id, str)
    assert re.fullmatch(r"[a-z0-9_-]{8,96}", opaque_id), f"Invalid opaque_id: {opaque_id}"
    assert not re.search(r"f[1278]|c34|refus|hold|arm|base|success|abort|oracle", opaque_id), (
        f"Non-opaque token leaked in task_slot_id: {opaque_id}"
    )
    assert judge["task_slot_id"] == opaque_id

    pv = t0["policy_visible"]
    sim = t0["simulator_only"]
    # Firewall check
    for forbidden in ("disturbance_lines", "scene_file", "seed", "phase", "shift", "arm"):
        assert forbidden not in pv, f"Policy-visible leaks simulator field {forbidden}"

    # Required exact values + alias consistency
    scene_sha = _sha256_file(repo_root / "research/r34/scenes/scene_two_station.xml")
    assert _same_strict(pv["public_task"]["slot_b_xy"], [0.425, 0.9])
    assert _same_strict(pv["obs_mode"], "oracle")
    assert _same_strict(pv["layout"], "parallel")
    assert _same_strict(sim["layout"], "parallel")
    assert _same_strict(sim["seed"], 0)
    assert _same_strict(sim["phase"], 0)
    assert _same_strict(sim["shift"], 0)
    assert _same_strict(sim["arm"], "H1")
    assert _same_strict(sim["required_policy_for_g3"], "frozen_H1")
    assert _same_strict(sim["scene_file_sha256"], scene_sha)
    assert _same_strict(sim["disturbance_lines"], EXPECTED_F7_SCRIPT)

    # Judge assertions
    ea = judge["expected_judge_assertions"]
    for k, exp in (
        ("refusal_reason", "unrecoverable_time_infeasible_b"),
        ("origin_step", 5750),
        ("fork_tick", 3137),
        ("fork_step", 21435),
        ("hold_steps", 120),
        ("remaining_s", 10.63),
        ("d3_t_need_s", 10.8),
    ):
        assert _same_strict(ea[k], exp), f"Judge assertion mismatch on {k}: {ea[k]!r} != {exp!r}"
    assert judge["lossless_reference_events"]["truncated"] is False
    assert judge["lossless_reference_events"]["total_events"] == 126
    assert len(judge["lossless_reference_events"]["events"]) == 126

    # Exact trace_hashes.csv header & 3 half-open <f8 slices
    with (bdir / "trace_hashes.csv").open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        assert reader.fieldnames == [
            "id",
            "stream",
            "start",
            "end",
            "columns",
            "count",
            "order",
            "sha256",
        ], f"Unexpected trace_hashes.csv header: {reader.fieldnames}"
        rows = list(reader)
    assert len(rows) == 3, f"Expected exactly 3 matched slice rows, got {len(rows)}"
    seen: dict[tuple[str, str, str], str] = {}
    for row in rows:
        assert None not in row and None not in row.values()
        assert row["id"] == opaque_id
        key = (row["stream"], row["start"], row["end"])
        assert key in EXPECTED_SLICES and key not in seen, f"Unexpected/duplicate slice {key}"
        exp_cols, exp_cnt = EXPECTED_SLICES[key]
        assert row["columns"] == exp_cols
        assert row["count"] == exp_cnt
        assert row["order"] == "<f8"
        assert re.fullmatch(r"[0-9a-f]{64}", row["sha256"])
        seen[key] = row["sha256"]
    assert set(seen) == set(EXPECTED_SLICES)

    if not quiet:
        print(
            "G3 v2.1 four-file bundle verified: exact 4 LF files, version=2, seed=0, layout=parallel, "
            "arm=H1, 4-line F7 script, 126 lossless events, 3 matched <f8 slices (15685/120/6274)."
        )
    return {"files_sha256": actual_hashes, "slices": seen}


def main() -> int:
    try:
        verify_g3_v2_1()
    except Exception as exc:
        print(f"G3 v2.1 verification FAILED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
