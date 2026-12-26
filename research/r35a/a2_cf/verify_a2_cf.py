"""Pure-stdlib independent verifier for R35-A2-CF pre-launch lock, full 25-cell allocation reconstruction,
and sealed counterfactual results (fixing GPT-Chat Probe 3 tampering edge cases).

Run safely in any clean git checkout (zero third-party packages required):
  python3 -I -B research/r35a/a2_cf/verify_a2_cf.py [--repo-root PATH] [--require-results]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

EXPECTED_MATRIX_SHA256 = "6d3dd17d15e66d0236afb7ed8874b1be16b3a432dc0fa1918609d691cdf4f3ac"
H_ARM_BORDER_DY = 0.165
H_ARM_BORDER_DX = (0.360, 0.460)
H_YAW_MAX_RAD = 0.35
TICK_BINS = (("T1", 3001, 3120), ("T2", 2801, 3000), ("T3", 2651, 2800))
PRIVATE_PATH_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _check_lf_and_clean(path: Path, rel: str) -> None:
    raw = path.read_bytes()
    if b"\r" in raw:
        raise AssertionError(f"CRLF byte found in {rel}")
    txt = raw.decode("utf-8")
    for marker in PRIVATE_PATH_MARKERS:
        if marker in txt:
            raise AssertionError(f"Private host path marker {marker!r} leaked in {rel}")


def _classify_bin(ft: int) -> str | None:
    for name, lo, hi in TICK_BINS:
        if lo <= ft <= hi:
            return name
    return None


def _eff_slot(pub_task: dict, tick: int) -> list[float]:
    st = int(pub_task.get("slot_shift_tick", -1))
    sxy = pub_task.get("slot_shift_xy")
    if st >= 0 and sxy is not None and tick >= st:
        return [float(sxy[0]), float(sxy[1])]
    bxy = pub_task["slot_b_xy"]
    return [float(bxy[0]), float(bxy[1])]


def verify_rebuilt_allocation(repo_root: Path) -> dict:
    """Independently reconstruct all 7 admitted states & 25 cells from raw frozen objects.

    Rejects out-of-domain ARM, domain/dy tampering (Probe 3), wrong ordering, duplicates, or hash conflicts!
    """
    cands = json.loads(
        (repo_root / "research/r35a/a2_candidates.json").read_text(encoding="utf-8")
    )["candidates"]
    screen_p = repo_root / "reports/r35a/a2_screen/a2_prefix_screen.csv"
    adm_p = repo_root / "reports/r35a/a2_screen/a2_admitted_states.json"
    mat_p = repo_root / "research/r35a/a2_cf/a2_cf_matrix.json"

    if sha256_file(mat_p) != EXPECTED_MATRIX_SHA256:
        raise AssertionError(f"a2_cf_matrix.json SHA mismatch: {sha256_file(mat_p)}")
    mat = json.loads(mat_p.read_text(encoding="utf-8"))
    if sha256_file(adm_p) != mat["source_sha256"]:
        raise AssertionError("a2_admitted_states.json SHA mismatch vs frozen matrix")
    if sha256_file(screen_p) != mat["ledger_sha256"]:
        raise AssertionError("a2_prefix_screen.csv SHA mismatch vs frozen matrix")

    with screen_p.open(encoding="utf-8", newline="") as f:
        srows = list(csv.DictReader(f))
    adm_states = json.loads(adm_p.read_text(encoding="utf-8"))["admitted_states"]
    if len(cands) != 36 or len(srows) != 36:
        raise AssertionError("Expected 36 candidates and 36 screen rows")

    quotas = {k: 0 for k in ("T1_in", "T1_out", "T2_in", "T2_out", "T3_in", "T3_out")}
    rebuilt_cells = []
    admitted_ids = []
    idx = 0

    for rank, (u, r) in enumerate(zip(cands, srows, strict=True), 1):
        cid = u["candidate_id"]
        if int(r["rank"]) != rank or r["candidate_id"] != cid:
            raise AssertionError(f"Rank/ID order mismatch at row {rank}")
        origin = (2300 + int(u["shift"])) * 5 // 2
        if int(r["origin_step"]) != origin:
            raise AssertionError(f"Origin step mismatch on {cid}")

        ft_s = r["first_decision_tick"]
        if not ft_s:
            if r["admitted"] != "False":
                raise AssertionError(f"Candidate {cid} without decision tick marked admitted")
            continue
        ft = int(ft_s)
        fk = origin + 5 * ft
        if int(r["first_decision_step"]) != fk:
            raise AssertionError(f"fork_k mismatch on {cid}")
        slot = _eff_slot(u["public_task"], ft)
        if json.loads(r["effective_slot_b_xy"]) != slot:
            raise AssertionError(f"effective_slot_b_xy mismatch on {cid}")

        dx = float(r["dx_b_m"])
        dy = float(r["dy_b_m_signed"])
        dyaw = float(r["dyaw_rad"])
        if abs(abs(dy) - float(r["abs_dy_b_m"])) > 1e-12:
            raise AssertionError(f"abs_dy_b_m inconsistency on {cid}")
        inside = (H_ARM_BORDER_DX[0] <= dx <= H_ARM_BORDER_DX[1]) and (abs(dy) <= H_ARM_BORDER_DY)
        yaw_ok = abs(dyaw) <= H_YAW_MAX_RAD
        expected_dom = (
            "in_domain"
            if (inside and yaw_ok)
            else ("yaw_only_mismatch" if inside else "out_of_domain")
        )
        if r["domain_class"] != expected_dom:
            raise AssertionError(
                f"Domain tampering/mismatch on {cid}: dy={dy}, dx={dx} -> expected {expected_dom}, got {r['domain_class']}"
            )
        t_bin = _classify_bin(ft)
        qual = (
            t_bin is not None
            and yaw_ok
            and (int(r["sup_mask"]) & 4) != 0
            and int(r["pad_contacts"]) == 0
            and int(r["feet_mask"]) == 15
            and 0.49 <= float(r["obj_z_m"]) <= 0.56
            and float(r["xy_err_mm"]) > 15.0
            and int(r["recovery_attempts_before"]) < 2
        )
        keep = False
        if qual:
            stratum = f"{t_bin}_{'in' if inside else 'out'}"
            if r["true_stratum_cell"] != stratum:
                raise AssertionError(
                    f"Stratum mismatch on {cid}: {r['true_stratum_cell']} != {stratum}"
                )
            if quotas[stratum] < 2:
                quotas[stratum] += 1
                keep = True
                admitted_ids.append(cid)
                num = cid.split("_")[1]
                expected_branches = (
                    ["orig_H1", "HOLD", "ARM", "BASE"] if inside else ["orig_H1", "HOLD", "BASE"]
                )
                adm_item = adm_states[len(admitted_ids) - 1]
                if (
                    adm_item["candidate_id"] != cid
                    or adm_item["planned_next_stage_branches"] != expected_branches
                ):
                    raise AssertionError(
                        f"Admitted branches tampering/mismatch on {cid}: {adm_item['planned_next_stage_branches']} != {expected_branches}"
                    )
                for br in expected_branches:
                    idx += 1
                    init_act = ("ARM" if inside else "HOLD") if br == "orig_H1" else br
                    if (not inside) and init_act == "ARM":
                        raise AssertionError(f"FORBIDDEN out_of_domain ARM on {cid}")
                    rebuilt_cells.append(
                        {
                            "index": idx,
                            "cell_id": f"A2CF_{num}_{br}",
                            "candidate_id": cid,
                            "stratum": stratum,
                            "branch": br,
                            "initial_action": init_act,
                            "decision_mode": "natural" if br == "orig_H1" else "one_intervention",
                            "parity_partner": (
                                f"A2CF_{num}_{'ARM' if inside else 'HOLD'}"
                                if br == "orig_H1"
                                else None
                            ),
                            "active_recovery_required": init_act in ("ARM", "BASE"),
                            "short_hold_if_initial_refusal": (br == "orig_H1" and not inside),
                            "origin_step": origin,
                            "fork_tick": ft,
                            "fork_step": fk,
                            "effective_slot_b_xy": slot,
                            "phase": int(u["phase"]),
                            "shift": int(u["shift"]),
                        }
                    )
        if r["admitted"] != str(keep):
            raise AssertionError(f"Admitted flag mismatch on {cid}: {r['admitted']} != {keep}")

    if len(admitted_ids) != 7 or len(rebuilt_cells) != 25:
        raise AssertionError(
            f"Expected 7 states & 25 cells, got {len(admitted_ids)} & {len(rebuilt_cells)}"
        )
    if mat["cells"] != rebuilt_cells:
        raise AssertionError(
            "Frozen a2_cf_matrix.json cells differ from independently rebuilt 25 cells!"
        )
    return mat


def verify_a2_cf_lock(repo_root: Path) -> tuple[dict, dict]:
    mat = verify_rebuilt_allocation(repo_root)
    lm_p = repo_root / "research/r35a/a2_cf/a2_cf_lock_manifest.json"
    if not lm_p.is_file():
        raise AssertionError("Missing research/r35a/a2_cf/a2_cf_lock_manifest.json")
    _check_lf_and_clean(lm_p, "research/r35a/a2_cf/a2_cf_lock_manifest.json")
    lm = json.loads(lm_p.read_text(encoding="utf-8"))
    if lm["matrix_sha256"] != EXPECTED_MATRIX_SHA256:
        raise AssertionError("Lock manifest matrix_sha256 mismatch")
    for rel, expected in lm["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise AssertionError(f"Missing locked A2-CF file: {rel}")
        _check_lf_and_clean(fp, rel)
        actual = sha256_file(fp)
        if actual != expected:
            raise AssertionError(f"Locked A2-CF file SHA mismatch on {rel}: {actual} != {expected}")

    # Verify prelaunch_homologous_audit.json invariants
    pre_audit = json.loads(
        (repo_root / "reports/r35a/a2_cf/prelaunch_homologous_audit.json").read_text(
            encoding="utf-8"
        )
    )
    if not pre_audit["all_7_used_ids_offset_exact_plus_1"]:
        raise AssertionError(
            "Pre-launch audit did not prove exact +1 used_ids offset on all 7 states"
        )
    if not pre_audit["all_7_reverse_reconstruct_exact"]:
        raise AssertionError("Pre-launch audit failed reverse reconstruction on one or more states")
    if (
        len(pre_audit["admitted_states_audit"]) != 7
        or len(pre_audit["v3_five_floor_drops_audit"]) != 5
    ):
        raise AssertionError("Pre-launch audit counts mismatch")
    return lm, mat


def verify_a2_cf_results(repo_root: Path, lm: dict, mat: dict) -> dict:
    rdir = repo_root / "reports/r35a/a2_cf"
    man_p = rdir / "a2_cf_manifest.json"
    if not man_p.is_file():
        raise AssertionError("Missing reports/r35a/a2_cf/a2_cf_manifest.json")
    _check_lf_and_clean(man_p, "reports/r35a/a2_cf/a2_cf_manifest.json")
    man = json.loads(man_p.read_text(encoding="utf-8"))

    if man["matrix_sha256"] != EXPECTED_MATRIX_SHA256:
        raise AssertionError("Results manifest matrix_sha256 mismatch")
    if man["binary_sha256"] != lm["binary_sha256"]:
        raise AssertionError("Results manifest binary_sha256 mismatch vs A2-CF lock")
    if man["reruns"] != 0 or man["additional_screen_starts"] != 0:
        raise AssertionError("Reruns or additional screen starts detected in manifest!")
    if man["allocated_cells"] != 25 or man["executed_cells"] != 25 or man["missing_cells"] != 0:
        raise AssertionError("Cell counts mismatch in results manifest")

    for fname, expected in man["files_sha256"].items():
        fp = rdir / fname
        if not fp.is_file():
            raise AssertionError(f"Missing result file: reports/r35a/a2_cf/{fname}")
        _check_lf_and_clean(fp, f"reports/r35a/a2_cf/{fname}")
        actual = sha256_file(fp)
        if actual != expected:
            raise AssertionError(f"Result file SHA mismatch on {fname}: {actual} != {expected}")

    with (rdir / "episodes_a2_cf.csv").open(encoding="utf-8", newline="") as f:
        ep_rows = list(csv.DictReader(f))
    with (rdir / "paired_7state_summary.csv").open(encoding="utf-8", newline="") as f:
        paired_rows = list(csv.DictReader(f))
    with (rdir / "homology_and_parity_audit.csv").open(encoding="utf-8", newline="") as f:
        hom_rows = list(csv.DictReader(f))

    if len(ep_rows) != 25 or len(hom_rows) != 25 or len(paired_rows) != 7:
        raise AssertionError("Expected 25 episode/homology rows and 7 paired rows")
    if [e["run_id"] for e in ep_rows] != [c["cell_id"] for c in mat["cells"]]:
        raise AssertionError("Episode run_ids/order deviate from frozen A2_CF_MATRIX.json!")
    for e, c in zip(ep_rows, mat["cells"], strict=True):
        if e["branch"] != c["branch"] or e["initial_action"] != c["initial_action"]:
            raise AssertionError(f"Branch/action mismatch on {e['run_id']}")
        if c["stratum"].endswith("_out") and e["branch"] == "ARM":
            raise AssertionError(f"FORBIDDEN out_of_domain ARM in results: {e['run_id']}")
        if e["initial_action"] == "HOLD" and e["final_credible_delivery_42"] == "True":
            raise AssertionError(f"HOLD/refusal awarded delivery success on {e['run_id']}!")

    q1 = [p for p in paired_rows if p["question_group"].startswith("Q1")]
    q2 = [p for p in paired_rows if p["question_group"].startswith("Q2")]
    if len(q1) != 3 or len(q2) != 4:
        raise AssertionError(f"Expected Q1=3 & Q2=4, got {len(q1)} & {len(q2)}")

    return {
        "executed_cells": len(ep_rows),
        "all_7_homology_ok": man["all_7_states_homology_ok"],
        "all_7_parity_exact": man["all_7_parity_pairs_exact"],
        "q1_base_at42": sum(1 for p in q1 if p["BASE_at42"] == "True"),
        "q1_base_credible42": sum(1 for p in q1 if p["BASE_credible42"] == "True"),
        "q2_arm_at42": sum(1 for p in q2 if p["ARM_at42"] == "True"),
        "q2_arm_credible42": sum(1 for p in q2 if p["ARM_credible42"] == "True"),
        "q2_base_at42": sum(1 for p in q2 if p["BASE_at42"] == "True"),
        "q2_base_credible42": sum(1 for p in q2 if p["BASE_credible42"] == "True"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify R35-A2-CF pre-launch lock & 25-cell results"
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[3])
    parser.add_argument("--require-results", action="store_true")
    args = parser.parse_args()

    lm, mat = verify_a2_cf_lock(args.repo_root)
    print(
        f"A2-CF pre-launch lock & 25-cell matrix VERIFIED ({len(lm['locked_files_sha256'])} files, "
        f"7 states / 25 cells, binary={lm['binary_sha256'][:16]}...)"
    )

    if (
        args.repo_root / "reports/r35a/a2_cf/a2_cf_manifest.json"
    ).is_file() or args.require_results:
        res = verify_a2_cf_results(args.repo_root, lm, mat)
        print(
            f"A2-CF 25-cell results VERIFIED: executed={res['executed_cells']}/25 "
            f"homology_7={res['all_7_homology_ok']} parity_7={res['all_7_parity_exact']} "
            f"Q1(BASE at42={res['q1_base_at42']}/3 cred={res['q1_base_credible42']}/3) "
            f"Q2(ARM at42={res['q2_arm_at42']}/4 cred={res['q2_arm_credible42']}/4, "
            f"BASE at42={res['q2_base_at42']}/4 cred={res['q2_base_credible42']}/4)"
        )
    else:
        print("A2-CF 25-cell results not yet present (pre-launch verification passed).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
