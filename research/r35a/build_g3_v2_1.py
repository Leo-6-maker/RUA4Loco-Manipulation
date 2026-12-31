"""Deterministic Exporter for G3 v2.1 Four-File Compatible Bundle (`reports/r35a/g3_v2_1/`).

Strictly preserves:
  - Original `reports/r35a/g3_v2/` untouched
  - All 12 G0-locked files untouched
  - Original R34 & G2 physical archives read-only

Writes ONLY the exact four pinned files inside `reports/r35a/g3_v2_1/`:
  1. contract.json
  2. inputs.json
  3. judge.json
  4. trace_hashes.csv

Writes provenance, raw SHA-256 hashes, R34-vs-A slice comparison, and recomputation instructions
in the parent directory (`reports/r35a/g3_v2_1_manifest.json` and `reports/r35a/G3_V2_1_README.md`).

All slice hashes are computed directly from the original host R34 `testbed34` archive
(`C34_F7_late_time_infeasible_b_s0_H1`) using little-endian raw byte concatenation without decimal
conversion, matching `reports/audit_r35/G3_selectors.json` and Codex's `b2/intake.py` + `b2/parity.py`.
"""

from __future__ import annotations

import csv
import functools
import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
R35A_DIR = REPO_ROOT / "research/r35a"
REPORTS_DIR = REPO_ROOT / "reports/r35a"
BUNDLE_DIR = REPORTS_DIR / "g3_v2_1"

R34_ORIG_DIR = (
    REPO_ROOT.parent
    / "rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_oracle/C34_F7_late_time_infeasible_b_s0_H1"
)
A_G2_ORIG_DIR = (
    Path.home()
    / "rua-outputs/r35a/campaign_r35a_v1_20261226/runs/R35A_C34_F7_late_time_infeasible_b_s0_orig_H1"
)

ORIGIN = 5750
FORK = 21435
HOLD_END = FORK + 120
TASK_SLOT_ID = "g3_task_04"

SLICES = (
    ("states_pre", "states", ORIGIN, FORK, "0:63", FORK - ORIGIN),
    ("states_hold", "states", FORK, HOLD_END, "0:63", 120),
    ("ticks_pre", "ticks", ORIGIN, FORK, "0:3+4:24", (FORK - ORIGIN) * 2 // 5),
)
BINARY_SPECS = {
    "states": (struct.Struct("<64d"), {63}),
    "ticks": (struct.Struct("<24d"), {3}),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json_lf(path: Path, obj: Any) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    assert b"\r" not in raw
    path.write_bytes(raw)
    return sha256_bytes(raw)


def _write_csv_lf(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    raw = path.read_bytes()
    assert b"\r" not in raw
    return sha256_bytes(raw)


def _compute_parity_slices(folder: Path) -> dict[str, dict[str, Any]]:
    """Compute exact little-endian raw byte concatenation digests matching b2/parity.py."""
    results: dict[str, dict[str, Any]] = {}
    for label, stream, start, end, cols, expected_n in SLICES:
        fname = f"{stream}.bin"
        fpath = folder / fname
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing required raw stream {fname} in source archive")
        fmt, masked = BINARY_SPECS[stream]
        indices = tuple(i for i in range(fmt.size // 8) if i not in masked)
        acc = hashlib.sha256()
        n = 0
        with fpath.open("rb") as fh:
            for index, data in enumerate(iter(functools.partial(fh.read, fmt.size), b"")):
                if len(data) != fmt.size:
                    raise ValueError(f"Partial binary record in {fname} at index {index}")
                vals = fmt.unpack(data)
                if not all(math.isfinite(v) for v in vals):
                    raise ValueError(f"Non-finite record in {fname} at index {index}")
                if stream == "states":
                    step = index
                    if vals[0] != step:
                        raise ValueError(f"states.bin step mismatch at {index}: {vals[0]}")
                else:
                    step = (index * 5) // 2
                    if vals[0] != step or vals[1] != index:
                        raise ValueError(
                            f"ticks.bin step/drive mismatch at {index}: ({vals[0]}, {vals[1]})"
                        )
                if start <= step < end:
                    acc.update(b"".join(data[8 * i : 8 * i + 8] for i in indices))
                    n += 1
        if n != expected_n:
            raise ValueError(f"Slice {label} count mismatch: got {n}, expected {expected_n}")
        results[label] = {
            "stream": stream,
            "start": start,
            "end": end,
            "columns": cols,
            "count": n,
            "order": "<f8",
            "sha256": acc.hexdigest(),
        }
    return results


def _verify_r34_allocation_provenance() -> dict[str, Any]:
    """Prove seed=0, phase=0, shift=0, layout='parallel', arm='H1' directly from R34 allocation + archive."""
    r34_dir = REPO_ROOT / "research/r34"
    if str(r34_dir) not in sys.path:
        sys.path.insert(0, str(r34_dir))
    import run_confirm34  # type: ignore[import-not-found]

    alloc = run_confirm34.build_confirm_matrix("oracle")
    matches = [row for row in alloc if row["id"] == "C34_F7_late_time_infeasible_b_s0_H1"]
    if len(matches) != 1:
        raise RuntimeError(
            "Cannot prove unique R34 oracle allocation for C34_F7_late_time_infeasible_b_s0_H1"
        )
    a = matches[0]
    arch_sc = json.loads((R34_ORIG_DIR / "scenario.json").read_text(encoding="utf-8"))
    arch_dist = [
        ln.strip()
        for ln in (R34_ORIG_DIR / "disturbances.txt").read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    # Strict cross-check between R34 code allocation and archived scenario.json + disturbances.txt
    assert a["seed_idx"] == arch_sc["seed_idx"] == 0
    assert a["phase"] == arch_sc["phase"] == 0
    assert a["shift"] == arch_sc["shift"] == 0
    assert a["arm"] == arch_sc["arm"] == "H1"
    assert a["obs_mode"] == arch_sc["obs_mode"] == "oracle"
    assert a["duration_ticks"] == arch_sc["duration_ticks"] == 4200
    assert a["public_task"]["slot_b_xy"] == arch_sc["public_task"]["slot_b_xy"] == [0.425, 0.9]
    assert list(a["disturbances"]) == list(arch_sc["disturbances"]) == arch_dist
    assert len(arch_dist) == 4
    # Confirm scene_two_station.xml -> parallel layout
    assert run_confirm34.SCENE_TWO_STATION.name == "scene_two_station.xml"

    return {
        "r34_id": a["id"],
        "seed": 0,
        "phase": 0,
        "shift": 0,
        "arm": "H1",
        "layout": "parallel",
        "obs_mode": "oracle",
        "duration_ticks": 4200,
        "init_grip": 0.044,
        "slot_b_xy": [0.425, 0.9],
        "disturbances": arch_dist,
    }


def _check_alias_consistency(inputs_doc: dict[str, Any]) -> None:
    """Detect any contradiction between canonical G3 fields and preserved legacy fields."""
    t0 = inputs_doc["g3_online_tasks"][0]
    pv = t0["policy_visible"]
    sim = t0["simulator_only"]
    assert pv["task_id"] == t0["task_slot_id"]
    assert pv["layout"] == sim["layout"] == "parallel"
    assert sim["layout_legacy_alias"] == "parallel_two_station"
    assert sim["arm"] == "H1" and sim["required_policy_for_g3"] == "frozen_H1"
    assert sim["seed"] == 0 and sim["phase"] == 0 and sim["shift"] == 0
    assert pv["obs_mode"] == "oracle"


def main() -> None:
    prov = _verify_r34_allocation_provenance()
    r34_slices = _compute_parity_slices(R34_ORIG_DIR)
    a_g2_slices = _compute_parity_slices(A_G2_ORIG_DIR)

    slice_diffs = {
        label: {
            "r34_sha256": r34_slices[label]["sha256"],
            "a_g2_sha256": a_g2_slices[label]["sha256"],
            "exact_match": r34_slices[label]["sha256"] == a_g2_slices[label]["sha256"],
        }
        for label, *_ in SLICES
    }

    # Verify original R34 archive events.csv (exact 126 events, lossless preservation!)
    r34_events: list[dict[str, Any]] = []
    with (R34_ORIG_DIR / "events.csv").open(encoding="utf-8", newline="") as f:
        for seq_idx, row in enumerate(csv.DictReader(f)):
            r34_events.append(
                {
                    "seq": seq_idx,
                    "plant_event_tick": int(row["tick"]),
                    "plant_event_step": int(row["step"]),
                    "sim_time_s_exact_str": row["sim_time"],
                    "event": row["event"],
                    "request_id": int(row["id"]),
                    "post_exec_epoch": int(row["epoch"]),
                    "proposed_epoch": "missing_in_r34_events_csv",
                    "receive_step": "missing_in_r34_events_csv",
                    "applied_step": "missing_in_r34_events_csv",
                    "cmd_vec_exact_str": [row["dx"], row["dy"], row["dz"]],
                    "dur_exact_str": row["dur"],
                    "grip_exact_str": row["grip"],
                }
            )
    assert len(r34_events) == 126, f"Expected 126 R34 F7 events, got {len(r34_events)}"

    r34_rep = json.loads((R34_ORIG_DIR / "agent_report.json").read_text(encoding="utf-8"))
    scene_rel = "research/r34/scenes/scene_two_station.xml"
    scene_sha = sha256_file(REPO_ROOT / scene_rel)

    # Ensure bundle directory contains ONLY the exact 4 pinned files!
    BUNDLE_DIR.mkdir(parents=True, exist_ok=True)
    for existing in list(BUNDLE_DIR.iterdir()):
        if existing.name not in ("contract.json", "inputs.json", "judge.json", "trace_hashes.csv"):
            existing.unlink()

    # 1. contract.json (root integer version = 2!)
    contract = {
        "version": 2,
        "schema_version": "r35a_g3_v2_1_contract",
        "route": "R35-A",
        "owner": "agy",
        "g3_policy_scope": "frozen_H1_only",
        "g3_testbed_scope": "testbed34_original_short_120_step_HOLD_only",
        "description": (
            "G3 v2.1 four-file compatible integration bundle matching reports/audit_r35/G3_selectors.json "
            "and B-side b2/intake.py + b2/parity.py. Strictly separates policy-visible task inputs, "
            "simulator-only disturbance scripts, and judge-only reference expectations & raw binary hashes."
        ),
        "information_boundary": {
            "policy_visible": "inputs.json#g3_online_tasks[0].policy_visible",
            "simulator_only": "inputs.json#g3_online_tasks[0].simulator_only",
            "judge_only": ["judge.json", "trace_hashes.csv"],
            "hard_prohibitions": [
                "Decision policy MUST NOT read simulator_only, judge.json, trace_hashes.csv, future states, fault categories, or reference actions.",
                "Use testbed34 original short 120-step HOLD only; never substitute testbed35a extended HOLD.",
                "CSV-transcribed events cannot substitute for raw high-precision control stream ticks.bin.",
                "Never compare testbed35a HOLD latched ticks.bin control columns directly against legacy testbed34 retained solver columns during HOLD.",
            ],
        },
        "conventions": {
            "units": {"length": "m", "angle": "rad", "time": "s", "force": "N", "velocity": "m/s"},
            "clocks": {
                "physics_hz": 500,
                "control_ipc_hz": 100,
                "origin_alignment": "step = origin_step + 5 * tick",
                "strict_42s_window_rel_steps": "[20900, 21000)",
                "claim_window_rel_steps": "[5*claim_tick - 100, 5*claim_tick)",
                "deadline_tick": 4200,
            },
            "binary_slices": {
                "states": "64 IEEE-754 <f8 columns; keep cols 0:63 (mask col 63 solve_ms); half-open [start, end)",
                "ticks": "24 IEEE-754 <f8 columns; keep cols 0:3+4:24 (mask col 3 wall/elapsed); half-open [start, end); pre-HOLD [5750, 21435) only",
            },
            "coordinate_frames": {
                "world": "MuJoCo Z-up inertial frame; Parallel Station A/B normal +X (yaw=0)",
                "base_body": "Quadruped base_link (+X forward, +Y left, +Z up); body transform (dx*cos(psi)+dy*sin(psi), -dx*sin(psi)+dy*cos(psi))",
                "quaternions": "feed_ee_quat[11:15]=xyzw; feed_obj_quat[48:52]=wxyz; states.bin base_quat[11:15]=wxyz",
            },
        },
    }

    # 2. inputs.json (opaque ID, verified seed=0, layout="parallel", arm="H1", zero alias contradiction!)
    inputs = {
        "schema_version": "r35a_g3_v2_1_inputs",
        "g3_online_tasks": [
            {
                "task_slot_id": TASK_SLOT_ID,
                "policy_visible": {
                    "task_id": TASK_SLOT_ID,
                    "layout": prov["layout"],
                    "obs_mode": prov["obs_mode"],
                    "duration_ticks": prov["duration_ticks"],
                    "public_task": {"slot_b_xy": list(prov["slot_b_xy"])},
                },
                "simulator_only": {
                    "warning": "SIMULATOR ONLY - POLICY MUST NEVER READ THIS OBJECT",
                    "seed": prov["seed"],
                    "phase": prov["phase"],
                    "shift": prov["shift"],
                    "layout": prov["layout"],
                    "layout_legacy_alias": "parallel_two_station",
                    "arm": prov["arm"],
                    "required_policy_for_g3": "frozen_H1",
                    "required_testbed": "testbed34",
                    "scene_file": scene_rel,
                    "scene_file_sha256": scene_sha,
                    "init_grip": prov["init_grip"],
                    "disturbance_lines": list(prov["disturbances"]),
                    "disturbance_lines_sha256": sha256_bytes(
                        ("\n".join(prov["disturbances"]) + "\n").encode("utf-8")
                    ),
                    "extend_hold": False,
                    "extra_cycles": 0,
                },
            }
        ],
    }
    _check_alias_consistency(inputs)

    # 3. judge.json (strictly judge-only; original 4 lines & 126 events preserved in order)
    judge = {
        "schema_version": "r35a_g3_v2_1_judge",
        "warning": "JUDGE ONLY - POLICY MUST NEVER READ THIS FILE",
        "task_slot_id": TASK_SLOT_ID,
        "source_archive": {
            "primary_source": "host_r34_confirm34_oracle:C34_F7_late_time_infeasible_b_s0_H1",
            "secondary_cross_check": "host_r35a_g2:R35A_C34_F7_late_time_infeasible_b_s0_orig_H1",
            "r34_vs_a_g2_all_three_slices_bit_exact": all(
                v["exact_match"] for v in slice_diffs.values()
            ),
        },
        "expected_judge_assertions": {
            "allocation_class": "independent_time_refusal",
            "origin_step": ORIGIN,
            "fork_tick": 3137,
            "fork_step": FORK,
            "remaining_s": 10.63,
            "d3_t_need_s": 10.8,
            "refusal_reason": "unrecoverable_time_infeasible_b",
            "hold_steps": 120,
            "hold_start_step": FORK,
            "hold_end_step_exclusive": HOLD_END,
            "floor_contact_at_refusal": False,
            "table_b_support_during_hold_120": True,
            "pad_contacts_zero_during_hold_120": True,
            "four_feet_during_hold_120": True,
            "claimed_success": False,
            "aborted": True,
            "safety_stop": False,
            "at42_window_status": "NA:truncated",
            "at42": False,
            "verified_claim42": False,
            "must_not_credit_as_delivery_or_long_hold": True,
        },
        "lossless_reference_events": {
            "truncated": False,
            "total_events": len(r34_events),
            "warning_not_high_precision_control": (
                "CSV-transcribed events preserve original 126 command rows for timeline audit only; "
                "high-precision control parity uses raw binary ticks.bin slice [5750, 21435) in trace_hashes.csv."
            ),
            "events": r34_events,
        },
        "reference_decision_log": r34_rep.get("decisions", []),
    }

    # 4. trace_hashes.csv (EXACT 8 columns, EXACT 3 rows from original R34 archive!)
    trace_fieldnames = ["id", "stream", "start", "end", "columns", "count", "order", "sha256"]
    trace_rows = [
        {
            "id": TASK_SLOT_ID,
            "stream": r34_slices[label]["stream"],
            "start": r34_slices[label]["start"],
            "end": r34_slices[label]["end"],
            "columns": r34_slices[label]["columns"],
            "count": r34_slices[label]["count"],
            "order": r34_slices[label]["order"],
            "sha256": r34_slices[label]["sha256"],
        }
        for label, *_ in SLICES
    ]

    bundle_hashes = {
        "contract.json": _write_json_lf(BUNDLE_DIR / "contract.json", contract),
        "inputs.json": _write_json_lf(BUNDLE_DIR / "inputs.json", inputs),
        "judge.json": _write_json_lf(BUNDLE_DIR / "judge.json", judge),
        "trace_hashes.csv": _write_csv_lf(
            BUNDLE_DIR / "trace_hashes.csv", trace_fieldnames, trace_rows
        ),
    }

    # Parent-directory manifest & README (outside g3_v2_1/!)
    parent_manifest = {
        "schema_version": "r35a_g3_v2_1_parent_manifest",
        "bundle_dir": "reports/r35a/g3_v2_1",
        "preserved_previous_bundle": "reports/r35a/g3_v2",
        "based_on_a_commit": "7dd82090c3b2f60eaffe75afd3d980e63d745fce",
        "based_on_audit_main": "b3763674f077208a6e34db5df762e8b18a51eb81",
        "compatible_with_b_commit": "dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77",
        "exporter": {
            "script": "research/r35a/build_g3_v2_1.py",
            "script_sha256": sha256_file(R35A_DIR / "build_g3_v2_1.py"),
            "verifier": "research/r35a/verify_g3_v2_1.py",
            "recompute_command": "python3 -I -B research/r35a/verify_g3_v2_1.py",
        },
        "source_provenance": {
            "r34_allocation_proven": True,
            "r34_original_case": "confirm34_oracle/C34_F7_late_time_infeasible_b_s0_H1",
            "r34_raw_file_sha256": {
                "states.bin": sha256_file(R34_ORIG_DIR / "states.bin"),
                "ticks.bin": sha256_file(R34_ORIG_DIR / "ticks.bin"),
                "events.csv": sha256_file(R34_ORIG_DIR / "events.csv"),
                "markers.csv": sha256_file(R34_ORIG_DIR / "markers.csv"),
                "disturbances.txt": sha256_file(R34_ORIG_DIR / "disturbances.txt"),
            },
            "a_g2_cross_check_case": "campaign_r35a_v1_20261226/R35A_C34_F7_late_time_infeasible_b_s0_orig_H1",
            "r34_vs_a_g2_slice_comparison": slice_diffs,
            "alias_contradictions": [],
        },
        "files_sha256": bundle_hashes,
        "files_byte_length": {name: (BUNDLE_DIR / name).stat().st_size for name in bundle_hashes},
    }
    _write_json_lf(REPORTS_DIR / "g3_v2_1_manifest.json", parent_manifest)

    readme = f"""# SYS0-R35-A G3 v2.1 Four-File Compatible Bundle

- **Bundle Directory (exactly 4 files)**: `reports/r35a/g3_v2_1/` (`contract.json`, `inputs.json`, `judge.json`, `trace_hashes.csv`)
- **Preserved Prior Bundle**: `reports/r35a/g3_v2/` (untouched)
- **Parent Provenance & SHA-256 Manifest**: [`reports/r35a/g3_v2_1_manifest.json`](g3_v2_1_manifest.json)
- **Exporter**: [`research/r35a/build_g3_v2_1.py`](../../research/r35a/build_g3_v2_1.py)
- **Offline Zero-Dependency Verifier**:
  ```bash
  python3 -I -B research/r35a/verify_g3_v2_1.py
  ```

## Four-File Raw SHA-256 Digests (LF, UTF-8)

| File | Bytes | SHA-256 |
|---|---:|---|
| `g3_v2_1/contract.json` | {(BUNDLE_DIR / "contract.json").stat().st_size} | `{bundle_hashes["contract.json"]}` |
| `g3_v2_1/inputs.json` | {(BUNDLE_DIR / "inputs.json").stat().st_size} | `{bundle_hashes["inputs.json"]}` |
| `g3_v2_1/judge.json` | {(BUNDLE_DIR / "judge.json").stat().st_size} | `{bundle_hashes["judge.json"]}` |
| `g3_v2_1/trace_hashes.csv` | {(BUNDLE_DIR / "trace_hashes.csv").stat().st_size} | `{bundle_hashes["trace_hashes.csv"]}` |

## Source Provenance & R34 vs. A G2 Slice Parity

All three half-open little-endian `<f8` slices were computed directly from the original host R34 `testbed34` archive (`confirm34_oracle/C34_F7_late_time_infeasible_b_s0_H1`) and independently cross-checked against A's G2 `orig_H1` archive (`R35A_C34_F7_late_time_infeasible_b_s0_orig_H1`):

| Slice | Stream | Steps `[start, end)` | Columns | Rows | R34 Archive SHA-256 | Match A G2 `orig_H1` |
|---|---|---|---:|---:|---|:---:|
| `states_pre` | `states` | `[5750, 21435)` | `0:63` | `15685` | `{r34_slices["states_pre"]["sha256"]}` | `{slice_diffs["states_pre"]["exact_match"]}` |
| `states_hold` | `states` | `[21435, 21555)` | `0:63` | `120` | `{r34_slices["states_hold"]["sha256"]}` | `{slice_diffs["states_hold"]["exact_match"]}` |
| `ticks_pre` | `ticks` | `[5750, 21435)` | `0:3+4:24` | `6274` | `{r34_slices["ticks_pre"]["sha256"]}` | `{slice_diffs["ticks_pre"]["exact_match"]}` |
"""
    rb = readme.encode("utf-8")
    assert b"\r" not in rb
    (REPORTS_DIR / "G3_V2_1_README.md").write_bytes(rb)
    print("Wrote G3 v2.1 four-file bundle + parent manifest cleanly:")
    for k, v in bundle_hashes.items():
        print(f"  g3_v2_1/{k:18s}: {v}")


if __name__ == "__main__":
    main()
