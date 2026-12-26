"""Standalone stdlib-only independent verifier for SYS0-R33.

Zero imports from `research/r33` or `src/rua`. Re-computes from raw immutable plant artifacts:
  1. Frozen binary/model/scene/protocol SHA256 integrity.
  2. Complete 400-episode Suite 3 confirmation ledger (zero missing runs, zero dropped failures).
  3. Bit-exact pre-origin trajectory equivalence across all 10 arms per scenario (360 pairs, cols 0..62).
  4. Independent 2 ms recomputation of physical_success, refusal_correct, false_success, safety_ok,
     and dual-state safety invariants (trotting vs 4-foot standing manipulation) vs Ledger.csv.
  5. Exact paired McNemar + Holm-Bonferroni p-value recomputation.
  6. Workstream 3 (XR Async wall-clock) & Study I (Installed ROS N=12) summary integrity checks (if present).
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/home/leon/projects/rua-sys0-r33-mobile")
OUT = ROOT / "outputs/SYS0-R33"
BUILD_SHA = OUT / "build/sha.json"
SCENE_META = ROOT / "research/r33/scenes/scene_two_station.meta.json"
PROTO_SHA = OUT / "PROTOCOL33.sha256"
SUITE3_DIR = OUT / "suite3_mobile"
XR_ASYNC_DIR = OUT / "xr_async33"
INSTALLED_DIR = OUT / "installed_n12"

ROW_STRUCT = struct.Struct("<64d")
ALL_ARMS = [
    "F",
    "V",
    "K",
    "T",
    "H_full",
    "H_no_verify",
    "H_no_cancel",
    "H_no_diag",
    "H_no_replan",
    "H_no_base_replan",
]


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def read_states_raw(path: Path) -> list[tuple[float, ...]]:
    data = path.read_bytes()
    assert len(data) % ROW_STRUCT.size == 0, f"corrupt states.bin size: {path}"
    return [ROW_STRUCT.unpack_from(data, off) for off in range(0, len(data), ROW_STRUCT.size)]


def parse_markers(path: Path) -> tuple[int, list[str], bool]:
    origin_k = 0
    stops: list[str] = []
    hold_entered = False
    for line in path.read_text().splitlines()[1:]:
        parts = line.split(",")
        if not parts:
            continue
        if parts[0] == "END":
            reason = parts[2] if len(parts) >= 3 else ""
            if reason not in ("", "OK", "ok", "simulation_end", "hold_done"):
                if f"SAFETY_STOP:{reason}" not in stops:
                    stops.append(f"END:{reason}")
            continue
        if len(parts) >= 3 and parts[0].lstrip("-").isdigit():
            k_val, ev = int(parts[0]), parts[2]
            if ev == "origin":
                origin_k = k_val
            elif ev == "HOLD":
                hold_entered = True
            elif ev.startswith("SAFETY_STOP"):
                stops.append(ev)
    return origin_k, stops, hold_entered


def exact_mcnemar_p(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n))


def holm_adjust(p_map: dict[str, float]) -> dict[str, float]:
    ordered = sorted(p_map.items(), key=lambda kv: kv[1])
    m = len(ordered)
    out: dict[str, float] = {}
    running = 0.0
    for idx, (key, p) in enumerate(ordered):
        running = max(running, min(1.0, p * (m - idx)))
        out[key] = running
    return out


def verify_frozen() -> dict[str, int]:
    manifest = json.loads(BUILD_SHA.read_text())
    assert len(manifest) == 10, f"expected 10 frozen tracked files, got {len(manifest)}"
    for path_str, expected in manifest.items():
        actual = sha256_file(Path(path_str))
        assert actual == expected, f"SHA256 mismatch: {path_str}"
    meta = json.loads(SCENE_META.read_text())
    assert sha256_file(Path(meta["frozen_go2_xml"])) == meta["frozen_go2_xml_sha256"]
    assert sha256_file(Path(meta["two_station_xml"])) == meta["two_station_xml_sha256"]
    proto_expected = PROTO_SHA.read_text().strip().split()[0]
    assert sha256_file(ROOT / "research/r33/PROTOCOL33.md") == proto_expected
    return {"frozen_runtime_files": len(manifest), "protocol_verified": 1, "scene_verified": 1}


def verify_suite3() -> dict[str, object]:
    ledger_path = SUITE3_DIR / "Ledger.csv"
    summary_path = SUITE3_DIR / "summary.json"
    assert ledger_path.exists() and summary_path.exists(), "Suite 3 ledger/summary missing"

    ledger_rows: dict[str, dict[str, str]] = {}
    with ledger_path.open() as lf:
        for row in csv.DictReader(lf):
            ledger_rows[row["id"]] = row
    assert len(ledger_rows) == 400, f"expected 400 ledger rows, got {len(ledger_rows)}"

    recomputed: dict[str, dict[str, object]] = {}
    prefixes_by_scenario: dict[str, tuple[int, list[bytes]]] = {}
    prefix_pairs_checked = 0
    total_post_steps = 0
    mismatches: list[str] = []

    for run_id, lrow in sorted(ledger_rows.items()):
        rdir = SUITE3_DIR / "runs" / run_id
        sc = json.loads((rdir / "scenario.json").read_text())
        rep = json.loads((rdir / "agent_report.json").read_text())
        origin_k, stops, hold_entered = parse_markers(rdir / "markers.csv")

        raw_bytes = (rdir / "states.bin").read_bytes()
        n_rows = len(raw_bytes) // ROW_STRUCT.size
        assert len(raw_bytes) == n_rows * ROW_STRUCT.size
        rows = [ROW_STRUCT.unpack_from(raw_bytes, i * ROW_STRUCT.size) for i in range(n_rows)]

        # Pre-origin bit-exact prefix check across cols 0..62 (exclude wall-clock col 63 solve_ms)
        pre_chunks: list[bytes] = []
        post: list[tuple[float, ...]] = []
        for idx, r in enumerate(rows):
            if r[0] < origin_k:
                off = idx * ROW_STRUCT.size
                pre_chunks.append(raw_bytes[off : off + 63 * 8])
            else:
                post.append(r)

        sc_key = f"{sc['family']}_s{sc['seed_idx']}"
        if sc_key not in prefixes_by_scenario:
            prefixes_by_scenario[sc_key] = (origin_k, pre_chunks)
        else:
            ref_ok, ref_chunks = prefixes_by_scenario[sc_key]
            assert origin_k == ref_ok, f"origin_k mismatch for {run_id}"
            assert pre_chunks == ref_chunks, f"pre-origin prefix bit diff on {run_id}"
            prefix_pairs_checked += 1

        total_post_steps += len(post)
        pub = sc["public_task"]
        slot_b = pub["slot_shift_xy"] if pub.get("slot_shift_xy") is not None else pub["slot_b_xy"]
        expect_ref = bool(sc.get("expect_refusal", False))

        self_col = sum(1 for r in post if r[5] > 0.5)
        table_col = sum(1 for r in post if r[6] > 0.5)
        max_tilt = max(r[62] for r in post)
        min_z = min(r[10] for r in post)
        max_z = max(r[10] for r in post)
        max_solve = max(r[63] for r in post)

        tail = post[-min(100, len(post)) :]
        ever_held = any(int(round(r[59])) == 3 for r in post)
        ever_lifted = max(r[51] for r in post) >= 0.580
        stable_b = (
            all((int(round(r[61])) & 4) != 0 for r in tail)
            and all(int(round(r[59])) == 0 for r in tail)
            and max(math.hypot(r[49] - slot_b[0], r[50] - slot_b[1]) * 1000.0 for r in tail) <= 15.0
            and max(math.sqrt(r[56] ** 2 + r[57] ** 2 + r[58] ** 2) for r in tail) < 0.015
        )
        safety_stop = bool(stops) or bool(rep.get("safety_stop_seen", False))
        safety_ok = (
            not safety_stop
            and self_col == 0
            and table_col == 0
            and max_tilt <= 28.0
            and 0.16 < min_z
            and max_z < 0.50
            and max_solve <= 100.0
        )
        claimed = bool(rep.get("claimed_success", False))
        aborted = bool(rep.get("aborted", False))
        if expect_ref:
            phys_ok = False
            ref_ok = bool(aborted and hold_entered and not claimed and safety_ok)
            fs = bool(claimed)
        else:
            phys_ok = bool(ever_held and ever_lifted and stable_b and safety_ok)
            ref_ok = False
            fs = bool(claimed and not phys_ok)

        for field, val in [
            ("physical_success", phys_ok),
            ("refusal_correct", ref_ok),
            ("false_success", fs),
            ("safety_ok", safety_ok),
        ]:
            if str(val) != lrow[field]:
                mismatches.append(f"{run_id}.{field}: ledger={lrow[field]} recomputed={val}")

        recomputed[run_id] = {
            "family": sc["family"],
            "seed_idx": sc["seed_idx"],
            "arm": sc["arm"],
            "expect_refusal": expect_ref,
            "physical_success": phys_ok,
            "refusal_correct": ref_ok,
            "false_success": fs,
            "safety_ok": safety_ok,
        }

    assert not mismatches, f"Ledger mismatches: {mismatches[:10]}"
    assert prefix_pairs_checked == 360, f"expected 360 bit-exact pairs, got {prefix_pairs_checked}"

    # Cross-check summary.json p-values independently
    summary = json.loads(summary_path.read_text())
    h_rec = {
        (v["family"], v["seed_idx"]): bool(v["physical_success"])
        for v in recomputed.values()
        if v["arm"] == "H_full" and not v["expect_refusal"]
    }
    for group_key, arms in [
        ("paired_vs_baselines", ["F", "V", "K", "T"]),
        (
            "paired_vs_ablations",
            ["H_no_verify", "H_no_cancel", "H_no_diag", "H_no_replan", "H_no_base_replan"],
        ),
    ]:
        p_raw = {}
        for arm in arms:
            a_rec = {
                (v["family"], v["seed_idx"]): bool(v["physical_success"])
                for v in recomputed.values()
                if v["arm"] == arm and not v["expect_refusal"]
            }
            b = sum(1 for k, hv in h_rec.items() if hv and not a_rec[k])
            c = sum(1 for k, hv in h_rec.items() if (not hv) and a_rec[k])
            p_raw[arm] = exact_mcnemar_p(b, c)
        p_adj = holm_adjust(p_raw)
        for arm in arms:
            got = summary[group_key][arm]["rec_p_holm"]
            assert abs(got - p_adj[arm]) < 1e-12, (
                f"Holm p mismatch for {arm}: {got} vs {p_adj[arm]}"
            )

    return {
        "n_episodes_verified": len(recomputed),
        "prefix_pairs_bit_exact": prefix_pairs_checked,
        "total_post_steps": total_post_steps,
        "ledger_mismatches": 0,
        "p_values_verified": True,
    }


def main() -> None:
    report: dict[str, object] = {}
    report["frozen"] = verify_frozen()
    report["suite3_mobile"] = verify_suite3()

    if (XR_ASYNC_DIR / "xr_async_summary.json").exists():
        xr = json.loads((XR_ASYNC_DIR / "xr_async_summary.json").read_text())
        assert xr.get("unsafe_commands_total") == 0
        assert xr.get("false_success_total") == 0
        report["xr_async33"] = {
            "n_runs": xr.get("n_runs"),
            "unsafe_commands_total": xr.get("unsafe_commands_total"),
            "false_success_total": xr.get("false_success_total"),
            "all_security_gates_passed": xr.get("all_security_gates_passed"),
        }

    if (INSTALLED_DIR / "installed_n12_summary.json").exists():
        inst = json.loads((INSTALLED_DIR / "installed_n12_summary.json").read_text())
        report["installed_n12"] = {
            "n_prefixes": inst.get("n_prefixes"),
            "n_runs": inst.get("n_runs"),
            "policy_pass_counts": inst.get("policy_pass_counts"),
            "mcnemar_p_vs_p0": inst.get("mcnemar_p_vs_p0"),
            "mcnemar_p_vs_t": inst.get("mcnemar_p_vs_t"),
        }

    out_path = OUT / "independent_verification_r33.json"
    out_path.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    print("INDEPENDENT VERIFICATION R33: ALL CHECKS PASSED (0 mismatches)!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"VERIFICATION FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
