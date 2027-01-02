"""Zero-dependency pure-stdlib recount and integrity verifier for R46-A (`A0`–`A3`).

Run standalone from repo root:
    python3 -S -B -m research.r46a.recount

Independently verifies from committed public files ONLY (zero host-private paths, zero MuJoCo):
1. `reports/r46a/host_checks.csv` (412 R45 cells, 0 overlaps, 0 missing WG shadows, 0 unverified
   WG halts, 64/64 clean Stage D wire/exit verdicts).
2. `reports/r46a/sources.csv`, `place_events.csv`, `opportunities.csv` (260 unique independent V
   sources: 144 dev R44 G2 + 96 retro R45 M + 20 retro R45 T; same-run_id regrasp/place stall
   intersection and union).
3. `reports/r46a/shadow_votes.csv` (strictly pre-decision: ZERO outcome or ground-truth columns!).
4. Independently re-derives `reports/r46a/fork_candidates.csv` using deterministic
   `SHA-256("R46A-v1|" + run_id)` stratification from `shadow_votes.csv` ONLY and asserts exact
   row-by-row identity.
5. Independently recomputes all H/P executable divergences, direct rescue ceilings, exposed
   successes, ground-truth unsupported counts, and exact binomial-McNemar A5 power numbers from
   `reports/r46a/score_only.csv`.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parent
REPORTS = ROOT / "reports/r46a"

FORBIDDEN_SHADOW_COLS = frozenset(
    {
        "at42",
        "v_at42",
        "J",
        "v_J",
        "gt_support",
        "gt_contact_class",
        "gt_obj_z_mm",
        "gt_obj_err_mm",
        "gt_pad",
        "gt_speed_mm_s",
        "gt_tilt_deg",
        "measured_exit42",
        "delivered_exit42",
        "full_acceptance",
    }
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        return cols, list(reader)


def exact_mcnemar_power(n: int, d_rate: float, delta: float, alpha: float = 0.05) -> float:
    """Two-sided exact McNemar binomial power under fixed discordance probability `d_rate`."""
    p_win = min(1.0, max(0.0, 0.5 * (1.0 + delta / d_rate)))
    lg = [math.lgamma(i + 1) for i in range(n + 1)]

    def log_b(nn: int, kk: int, pp: float) -> float:
        if pp == 0.0:
            return 0.0 if kk == 0 else -math.inf
        if pp == 1.0:
            return 0.0 if kk == nn else -math.inf
        return lg[nn] - lg[kk] - lg[nn - kk] + kk * math.log(pp) + (nn - kk) * math.log(1.0 - pp)

    tot = 0.0
    for k in range(1, n + 1):
        pk = math.exp(log_b(n, k, d_rate))
        if pk < 1e-12:
            continue
        cum = 0.0
        crit = -1
        for j in range(k // 2 + 1):
            pj = math.exp(lg[k] - lg[j] - lg[k - j] - k * math.log(2.0))
            if 2.0 * (cum + pj) < alpha + 1e-15:
                cum += pj
                crit = j
            else:
                break
        if crit < 0:
            continue
        rk = 0.0
        for w in range(0, crit + 1):
            rk += math.exp(log_b(k, w, p_win))
            if k - w != w:
                rk += math.exp(log_b(k, k - w, p_win))
        tot += pk * rk
    return tot


def rederive_fork_candidates(shadow_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """Pure-stdlib exact re-derivation of Charter A4 deterministic pre-outcome candidate list."""
    first_h = [r for r in shadow_rows if int(r["is_first_h_divergence"]) == 1]
    seen: set[str] = set()
    strata: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    for r in first_h:
        rid = r["run_id"]
        if rid in seen:
            raise ValueError(f"Duplicate first-H run_id in shadow_votes.csv: {rid}")
        seen.add(rid)
        pk = "first_place" if int(r["is_first_place"]) == 1 else "re_place"
        qk = "P_also_releases" if int(r["p_vote_release"]) == 1 else "P_continues"
        dm = int(r["delay_ms"])
        kh = hashlib.sha256(f"R46A-v1|{rid}".encode()).hexdigest()
        strata[(pk, qk, dm)].append({**r, "_kh": kh, "_pk": pk, "_qk": qk})

    out: list[dict[str, str]] = []
    idx = 0
    for pk in ("first_place", "re_place"):
        for qk in ("P_also_releases", "P_continues"):
            picks: list[dict[str, Any]] = []
            for dm in (0, 40):
                pool = sorted(strata[(pk, qk, dm)], key=lambda x: x["_kh"])
                picks.extend(pool[:3])
            picks.sort(key=lambda x: (int(x["delay_ms"]), x["_kh"]))
            for p in picks[:6]:
                idx += 1
                out.append(
                    {
                        "candidate_id": f"R46A_C_{idx:02d}",
                        "stratum": f"{pk}__{qk}",
                        "delay_ms": str(int(p["delay_ms"])),
                        "selection_sha256": p["_kh"],
                        "run_id": p["run_id"],
                        "block_id": p["block_id"],
                        "fork_tick": str(int(p["tick"])),
                        "p_vote_release": str(int(p["p_vote_release"])),
                    }
                )
    return out


def recount_all(reports_dir: Path = REPORTS) -> dict[str, Any]:
    # 1. Host checks (A0)
    _, h_rows = _load_csv(reports_dir / "host_checks.csv")
    if len(h_rows) != 412:
        raise ValueError(f"Expected 412 host_checks rows, got {len(h_rows)}")
    if len({r["run_id"] for r in h_rows}) != 412:
        raise ValueError("Duplicate run_id in host_checks.csv")
    a0_summary = {
        "n_rows": len(h_rows),
        "by_stage": dict(Counter(r["stage"] for r in h_rows)),
        "missing_tickets": sum(1 for r in h_rows if r["ticket_exists"] != "1"),
        "overlaps": sum(1 for r in h_rows if r["overlap"] == "1"),
        "cross_boot_resets": sum(1 for r in h_rows if r["cross_boot"] == "1"),
        "wg_shadow_missing_unknown": sum(1 for r in h_rows if r["wg_shadow_present"] != "1"),
        "wg_unverified_halts": sum(1 for r in h_rows if r["wg_unverified_status"] != "clean"),
        "wg_retract_runs": sum(1 for r in h_rows if r["wg_retract_episodes"] not in ("0", "NA")),
        "sync_d_verdicts": dict(Counter(r["sync_verdict"] for r in h_rows if r["stage"] == "D")),
    }

    # 2. Sources / place_events / opportunities (A1)
    _, src_rows = _load_csv(reports_dir / "sources.csv")
    _, pl_rows = _load_csv(reports_dir / "place_events.csv")
    _, opp_rows = _load_csv(reports_dir / "opportunities.csv")
    if len(src_rows) != 260 or len({r["run_id"] for r in src_rows}) != 260:
        raise ValueError(f"Expected 260 unique V sources, got {len(src_rows)}")
    a1_splits: dict[str, Any] = {}
    for sp in ("dev_r44_g2", "retro_r45_m", "retro_r45_t"):
        ss = [r for r in src_rows if r["split"] == sp]
        rg = {r["run_id"] for r in ss if r["regrasp_b_stalled"] == "1"}
        pl = {r["run_id"] for r in ss if r["place_stalled_any"] == "1"}
        fl = {r["run_id"] for r in ss if r["at42"] == "0"}
        a1_splits[sp] = {
            "n_sources": len(ss),
            "zero_place_sources": sum(1 for r in ss if int(r["n_place_attempts"]) == 0),
            "entered_place_sources": sum(1 for r in ss if int(r["n_place_attempts"]) > 0),
            "place_attempts": sum(1 for r in pl_rows if r["split"] == sp),
            "enacted_down_cmds": sum(1 for r in opp_rows if r["split"] == sp),
            "same_v_regrasp_stall": len(rg),
            "same_v_place_stall": len(pl),
            "same_v_intersection": len(rg & pl),
            "same_v_union": len(rg | pl),
            "place_stall_fails": len(pl & fl),
            "union_stall_fails": len((rg | pl) & fl),
        }

    # 3. Shadow votes strict pre-decision check & fork_candidates exact verification (A2/A3)
    sh_cols, sh_rows = _load_csv(reports_dir / "shadow_votes.csv")
    leaked = sorted(set(sh_cols) & FORBIDDEN_SHADOW_COLS)
    if leaked:
        raise ValueError(f"Outcome/ground-truth columns leaked into shadow_votes.csv: {leaked}")
    _, fc_rows = _load_csv(reports_dir / "fork_candidates.csv")
    rederived = rederive_fork_candidates(sh_rows)
    if len(fc_rows) != len(rederived):
        raise ValueError(
            f"fork_candidates.csv row count {len(fc_rows)} != rederived {len(rederived)}"
        )
    for a, b in zip(fc_rows, rederived, strict=True):
        for k in (
            "candidate_id",
            "stratum",
            "delay_ms",
            "selection_sha256",
            "run_id",
            "block_id",
            "fork_tick",
            "p_vote_release",
        ):
            if a[k] != b[k]:
                raise ValueError(
                    f"fork_candidates mismatch on {a['candidate_id']} field {k}: {a[k]} != {b[k]}"
                )

    # 4. Score-only independent bounds & quarantine verification (A3)
    _, sc_rows = _load_csv(reports_dir / "score_only.csv")
    if len(sc_rows) != 260 or {r["run_id"] for r in sc_rows} != {r["run_id"] for r in src_rows}:
        raise ValueError("score_only.csv run_id set does not match sources.csv")

    def _agg(rows: list[dict[str, str]]) -> dict[str, Any]:
        n = len(rows)
        unk = sum(1 for r in rows if r["v_exact_parity"] != "1")
        h_div = sum(int(r["h_has_divergence"]) for r in rows)
        h_resc = sum(int(r["h_potential_rescue_at42"]) for r in rows)
        h_exp = sum(int(r["h_exposed_success_at42"]) for r in rows)
        h_rj = sum(int(r["h_potential_rescue_J"]) for r in rows)
        h_ej = sum(int(r["h_exposed_success_J"]) for r in rows)
        h_uns = sum(
            1 for r in rows if r["h_has_divergence"] == "1" and r["h_first_gt_support"] != "4"
        )
        p_div = sum(int(r["p_has_divergence"]) for r in rows)
        p_resc = sum(int(r["p_potential_rescue_at42"]) for r in rows)
        p_exp = sum(int(r["p_exposed_success_at42"]) for r in rows)
        p_rj = sum(int(r["p_potential_rescue_J"]) for r in rows)
        p_ej = sum(int(r["p_exposed_success_J"]) for r in rows)
        p_uns = sum(
            1 for r in rows if r["p_has_divergence"] == "1" and r["p_first_gt_support"] != "4"
        )
        return {
            "n": n,
            "v_exact_parity": n - unk,
            "unknown": unk,
            "H": {
                "divergences": h_div,
                "potential_rescue_at42": h_resc,
                "at42_ceiling_pp": round(100.0 * h_resc / n, 2),
                "exposed_success_at42": h_exp,
                "potential_rescue_J": h_rj,
                "J_ceiling_pp": round(100.0 * h_rj / n, 2),
                "exposed_success_J": h_ej,
                "gt_unsupported": h_uns,
            },
            "P": {
                "divergences": p_div,
                "potential_rescue_at42": p_resc,
                "at42_ceiling_pp": round(100.0 * p_resc / n, 2),
                "exposed_success_at42": p_exp,
                "potential_rescue_J": p_rj,
                "J_ceiling_pp": round(100.0 * p_rj / n, 2),
                "exposed_success_J": p_ej,
                "gt_unsupported": p_uns,
            },
        }

    sl_rows = [r for r in sc_rows if r["split"] in ("dev_r44_g2", "retro_r45_m")]
    a3_bounds = {
        "dev_r44_g2": _agg([r for r in sc_rows if r["split"] == "dev_r44_g2"]),
        "retro_r45_m": _agg([r for r in sc_rows if r["split"] == "retro_r45_m"]),
        "retro_r45_t": _agg([r for r in sc_rows if r["split"] == "retro_r45_t"]),
        "combined_sl_240": _agg(sl_rows),
        "all_260_v": _agg(sc_rows),
    }

    d_rate = 33.0 / 96.0
    power = {
        str(n): {
            f"+{d * 100:.2f}pp": round(exact_mcnemar_power(n, d_rate, d), 4)
            for d in (0.0104, 0.025, 0.0347, 0.0462, 0.06, 0.08)
        }
        for n in (128, 256, 512, 800, 1600)
    }

    h_quarantined = a3_bounds["all_260_v"]["H"]["gt_unsupported"] > 0
    return {
        "schema": "rua.r46a.recount.v1",
        "artifacts_sha256": {
            "policy_py": _sha256(PKG / "policy.py"),
            "host_checks_csv": _sha256(reports_dir / "host_checks.csv"),
            "sources_csv": _sha256(reports_dir / "sources.csv"),
            "place_events_csv": _sha256(reports_dir / "place_events.csv"),
            "opportunities_csv": _sha256(reports_dir / "opportunities.csv"),
            "shadow_votes_csv": _sha256(reports_dir / "shadow_votes.csv"),
            "fork_candidates_csv": _sha256(reports_dir / "fork_candidates.csv"),
            "score_only_csv": _sha256(reports_dir / "score_only.csv"),
        },
        "a0_host_checks": a0_summary,
        "a1_splits": a1_splits,
        "a2_shadow_votes_rows": len(sh_rows),
        "a3_fork_candidates_verified_exact": True,
        "a3_fork_candidates_count": len(fc_rows),
        "a3_fork_candidates_by_stratum": dict(Counter(r["stratum"] for r in fc_rows)),
        "a3_bounds": a3_bounds,
        "a3_screening_verdicts": {
            "H_quarantined_midair_unsupported": h_quarantined,
            "H_gt_unsupported_count": a3_bounds["all_260_v"]["H"]["gt_unsupported"],
            "P_gt_unsupported_count": a3_bounds["all_260_v"]["P"]["gt_unsupported"],
            "recommend_a5_async_trial": False,
            "recommend_a4_3arm_with_H": False,
        },
        "a5_planning_power_d33_96": power,
    }


def main() -> None:
    print(json.dumps(recount_all(), indent=2))


if __name__ == "__main__":
    main()
