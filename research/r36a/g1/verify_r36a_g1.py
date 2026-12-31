"""Pure-Stdlib Independent Verifier for R36-A G1 (v2) Deliverables (Zero Native Deps)."""

from __future__ import annotations

import argparse
import csv
import hashlib
import inspect
import json
import sys
from pathlib import Path
from typing import Any

PRIVATE_MARKERS = ("/" + "home/", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_clean(path: Path, label: str) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF detected in {label}")
    for m in PRIVATE_MARKERS:
        if m.encode() in raw:
            raise AssertionError(f"Private path {m!r} leaked in {label}")


def verify_r36a_g1(repo_root: Path) -> dict[str, Any]:
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

    from research.r36a.g1.contract_v2 import (
        CONTRACT_VERSION,
        check_no_forbidden_keys,
    )
    from research.r36a.g1.selector_h2_v2 import (
        select,
        select_h2_d2_only,
        select_h2_d3_only,
        select_h2_full,
    )

    g1_code = repo_root / "research/r36a/g1"
    g1_rep = repo_root / "reports/r36a/g1"
    manifest_p = g1_rep / "manifest.json"
    if not manifest_p.is_file():
        raise AssertionError(f"Missing {manifest_p}")
    _check_lf_and_clean(manifest_p, "reports/r36a/g1/manifest.json")
    manifest = json.loads(manifest_p.read_text(encoding="utf-8"))

    # 1. Verify hard offline/zero-physics invariants
    assert manifest["schema_version"] == "r36a_g1_manifest_v2"
    assert manifest["contract_version"] == CONTRACT_VERSION == 2
    assert manifest["new_simulation_starts"] == 0
    assert manifest["physical_authorized"] == 0
    assert manifest["first_failed_case"] is None

    # 2. Verify every pure selector export satisfies H2Plugin.validate() invariants (no closures/defaults)
    for fn in (select, select_h2_full, select_h2_d2_only, select_h2_d3_only):
        assert inspect.isfunction(fn), f"{fn} must be a top-level function"
        assert not fn.__closure__, f"{fn.__name__} must not capture a closure"
        assert not fn.__defaults__, f"{fn.__name__} must not have default arguments"
        assert not fn.__kwdefaults__, f"{fn.__name__} must not have keyword-only defaults"

    # 3. Verify all code & report artifact SHA-256 digests and LF / zero-private-path hygiene
    for rel, expected_sha in manifest["code_sha256"].items():
        p = repo_root / rel
        if not p.is_file():
            raise AssertionError(f"Missing locked code file: {rel}")
        _check_lf_and_clean(p, rel)
        actual = sha256_file(p)
        if actual != expected_sha:
            raise AssertionError(f"Code SHA mismatch for {rel}: {actual} != {expected_sha}")

    for fn, expected_sha in manifest["files_sha256"].items():
        p = g1_rep / fn
        if not p.is_file():
            raise AssertionError(f"Missing locked report file: {fn}")
        _check_lf_and_clean(p, f"reports/r36a/g1/{fn}")
        actual = sha256_file(p)
        if actual != expected_sha:
            raise AssertionError(f"Report SHA mismatch for {fn}: {actual} != {expected_sha}")

    # 4. Verify inputs.json is label-free, uses reachable clocks, and matches audit_labels.json & expected.json
    inputs = json.loads((g1_rep / "inputs.json").read_text(encoding="utf-8"))
    labels = json.loads((g1_rep / "audit_labels.json").read_text(encoding="utf-8"))
    expected = json.loads((g1_rep / "expected.json").read_text(encoding="utf-8"))
    params = json.loads((g1_rep / "params_v2.json").read_text(encoding="utf-8"))

    check_no_forbidden_keys(inputs, context="inputs.json")
    inp_sha = sha256_file(g1_rep / "inputs.json")
    assert inputs["physical_authorized"] == 0 and inputs["label_free"] is True
    assert labels["inputs_sha256"] == inp_sha
    assert expected["inputs_sha256"] == inp_sha
    assert params["selector_dependencies"]["research/r36a/g1/contract_v2.py"] == sha256_file(
        g1_code / "contract_v2.py"
    )
    assert params["selector_dependencies"]["research/r36a/g1/selector_h2_v2.py"] == sha256_file(
        g1_code / "selector_h2_v2.py"
    )
    assert len(inputs["fixtures"]) == 5
    for fx in inputs["fixtures"]:
        prior_cid = int(fx["initial_state"]["cid"])
        for fr in fx["frames"]:
            tk = int(fr["tick"])
            row = fr["row"]
            assert len(row) == 52
            expected_sim_t = round((5750 + 5 * tk) * 0.002, 6)
            assert abs(row[1] - expected_sim_t) < 1e-7, f"Unreachable clock in {fx['fixture_id']}"
            assert abs(row[1] - row[2]) < 1e-9, (
                f"Mixed proprioception/vision clock in {fx['fixture_id']}"
            )
        exp_case = next(c for c in expected["cases"] if c["fixture_id"] == fx["fixture_id"])
        assert set(exp_case["by_policy"].keys()) == {
            "B1",
            "H1",
            "H2_D2_only",
            "H2_D3_only",
            "H2_full",
        }
        for pol, pdata in exp_case["by_policy"].items():
            fn_pkt = pdata["first_nonempty_packet"]
            assert fn_pkt["cid"] > prior_cid, f"Non-monotonic cid in {fx['fixture_id']} {pol}"
    assert len(expected["b1_h1_10_controls_summary"]) == 10

    # 5. Verify first_differences.csv (36 recoverable tasks x 3 alt policies = 108 rows; zero post-div extrapolation)
    fd_rows = list(csv.DictReader((g1_rep / "first_differences.csv").open(encoding="utf-8")))
    assert len(fd_rows) == 108, (
        f"Expected 108 rows (36 recoverable x 3 policies), got {len(fd_rows)}"
    )
    for r in fd_rows:
        if r["diverged"] == "True":
            assert r["alt_closed_loop_outcome"] == "UNKNOWN_STOPPED_AT_FIRST_DIVERGENCE"
    sc = manifest["summary_counts"]
    assert sc["d34_all48_exact_reconstructed"] == sc["d34_all48_post_origin"] == 47
    assert sc["d34_all48_pre_origin"] == 1

    # 6. Verify age_sweep.csv (all 9 geometries across legacy G0, v2 static, and real archived prefixes)
    age_rows = list(csv.DictReader((g1_rep / "age_sweep.csv").open(encoding="utf-8")))
    kinds = {r["table_kind"] for r in age_rows}
    assert kinds == {
        "legacy_g0_static_probe",
        "v2_static_geometry_probe",
        "v2_real_archived_prefix_frame",
    }
    assert len({r["state_id"] for r in age_rows}) == 9
    assert all(r["claim_budget_role"] == "diagnostic_only" for r in age_rows)
    # Check v2 nominal 3+0 preserves A2C_04/13 ARM wins and A2C_01/07/22 HOLD
    v2_nom = {
        r["state_id"]: r["chosen_action"]
        for r in age_rows
        if r["table_kind"] == "v2_static_geometry_probe" and r["lag_spec"] == "3+0"
    }
    assert v2_nom["A2C_04"] == "ARM" and v2_nom["A2C_13"] == "ARM"
    assert v2_nom["A2C_01"] == "HOLD" and v2_nom["A2C_07"] == "HOLD" and v2_nom["A2C_22"] == "HOLD"
    assert v2_nom["T1S2_03"] == "ARM" and v2_nom["T1S2_05"] == "ARM"

    # 7. Verify t1_s2_contact_v2.csv (16 rows with strict proxy & normal-force & NA labels)
    c_rows = list(csv.DictReader((g1_rep / "t1_s2_contact_v2.csv").open(encoding="utf-8")))
    assert len(c_rows) == 16
    assert all(r["surface_clearance_mm"] == "NA:not_archived_in_states_bin" for r in c_rows)
    assert all(r["table_normal_force_n"] == "NA:not_archived_in_states_bin" for r in c_rows)

    # 8. Verify a3_readonly.csv & a3_screen_manifest.json
    a3_rows = list(csv.DictReader((g1_rep / "a3_readonly.csv").open(encoding="utf-8")))
    a3_scr = json.loads((g1_rep / "a3_screen_manifest.json").read_text(encoding="utf-8"))
    assert len(a3_rows) == 8
    assert all(r["strict_raw_status"] == "pass" and r["all_driven_ok"] == "True" for r in a3_rows)
    assert all(r["endpoint_flip_detected"] == "False" for r in a3_rows)
    assert a3_scr["synthetic_probe_checks"] == {
        "normal": "pass",
        "gap": "fail",
        "ref": "fail",
        "ghost": "fail",
    }

    # 9. Verify REPORT.md includes mandatory R35-A3 errata and falsifiable PILOT32 predictions
    rep_txt = (g1_rep / "REPORT.md").read_text(encoding="utf-8")
    assert "Errata" in rep_txt and "Falsifiable Predictions" in rep_txt

    return {
        "fx_cases": len(inputs["fixtures"]),
        "d34_exact": f"{sc['d34_all48_exact_reconstructed']}/{sc['d34_all48_post_origin']}",
        "d34_rows": len(fd_rows),
        "age_rows": len(age_rows),
        "contact_rows": len(c_rows),
        "a3_cells": len(a3_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pure-stdlib verifier for R36-A G1 (v2) artifacts."
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    summary = verify_r36a_g1(args.repo_root.resolve())
    print(
        f"R36-A G1 (v2) VERIFIED (0 physics runs): fx={summary['fx_cases']}, "
        f"d34_exact={summary['d34_exact']}, d34_rows={summary['d34_rows']}, "
        f"age_rows={summary['age_rows']}, contact_rows={summary['contact_rows']}, "
        f"a3_readonly={summary['a3_cells']}/8"
    )


if __name__ == "__main__":
    main()
