"""Zero-dependency pure-stdlib recount script for R44 (G1, G2, G3).

Runs standalone via `python3 -S -B -m research.r44.recount` directly from committed ledgers.
Computes:
  - G2 primary: R2 - V on J (full 144-block denominator, two-sided exact McNemar, stratified CI,
    unknown best/worst bounds) + at42 non-inferiority one-sided 95% lower bound vs -5.0 pp margin!
  - G2 secondary: V - B and R2 - B on at42, measured_exit42, delivered_exit42, full_acceptance, J,
    stratified by delay (0/40 ms) and relative_rl_phase (0..3).
  - G1 diagnostic: 16 historical states x 4 arms (V, V_RT, V_TV_MF, R2) — NEVER merged into G2!
  - G3 migration screening: 20 nominal-template blocks x 3 arms (B, V, R2) per template F1/F2/F3/F4/F6.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PKG = Path(__file__).resolve().parent
LEDGERS = ROOT / "reports/r44/ledgers"
BOOTSTRAP_SEED = 440044
BOOTSTRAP_N = 20000
NON_INFERIORITY_MARGIN_PP = -5.0


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _opt_int(v: str | None) -> int | None:
    if v in ("", "NA", "None", None):
        return None
    return int(v)


def _row_j(r: dict[str, str]) -> int | None:
    a, e, f = (
        _opt_int(r.get("at42")),
        _opt_int(r.get("measured_exit42")),
        _opt_int(r.get("full_acceptance")),
    )
    if None in (a, e, f):
        return None
    return int(a == 1 and e == 1 and f == 1)


def exact_mcnemar_p(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2**n))


def stratified_block_bootstrap(
    values_by_stratum: dict[str, list[float]],
    *,
    seed: int = BOOTSTRAP_SEED,
    n_boot: int = BOOTSTRAP_N,
) -> dict[str, object]:
    n_tot = sum(len(v) for v in values_by_stratum.values())
    if n_tot == 0:
        return dict(ci95_two_sided=[0.0, 0.0], lower95_one_sided=0.0)
    rng = random.Random(seed)
    keys = sorted(values_by_stratum.keys())
    means: list[float] = []
    for _ in range(n_boot):
        s = 0.0
        for k in keys:
            arr = values_by_stratum[k]
            m = len(arr)
            for _j in range(m):
                s += arr[rng.randrange(m)]
        means.append(s / n_tot)
    means.sort()
    return dict(
        ci95_two_sided=[
            round(means[int(0.025 * n_boot)], 4),
            round(means[min(n_boot - 1, int(0.975 * n_boot))], 4),
        ],
        lower95_one_sided=round(means[int(0.05 * n_boot)], 4),
    )


def compare_arms(
    blocks: list[dict[str, str]],
    by_blk: dict[str, dict[str, dict[str, str]]],
    *,
    ctrl: str,
    cand: str,
    getter,
    with_ci: bool = False,
    n_boot: int = BOOTSTRAP_N,
) -> dict[str, object]:
    both_1 = both_0 = wins = losses = 0
    lo_sum = hi_sum = known_n = 0
    by_st: dict[str, list[float]] = {}
    for b in blocks:
        bid = b["block_id"]
        rb = by_blk.get(bid, {}).get(ctrl)
        rv = by_blk.get(bid, {}).get(cand)
        bv = getter(rb) if rb is not None else None
        vv = getter(rv) if rv is not None else None
        if bv is not None and vv is not None:
            known_n += 1
            if bv == 1 and vv == 1:
                both_1 += 1
            elif bv == 0 and vv == 0:
                both_0 += 1
            elif vv == 1 and bv == 0:
                wins += 1
            else:
                losses += 1
            lo_sum += vv - bv
            hi_sum += vv - bv
            if with_ci:
                sk = f"{b['xr_added_ms']}_{b['relative_rl_phase']}"
                by_st.setdefault(sk, []).append(100.0 * (vv - bv))
        else:
            b_lo, b_hi = (bv, bv) if bv is not None else (0, 1)
            v_lo, v_hi = (vv, vv) if vv is not None else (0, 1)
            lo_sum += v_lo - b_hi
            hi_sum += v_hi - b_lo
    n_plan = len(blocks)
    ctrl_c = both_1 + losses
    cand_c = both_1 + wins
    out: dict[str, object] = dict(
        planned_blocks=n_plan,
        known_pairs=known_n,
        control=ctrl_c,
        candidate=cand_c,
        diff_pp_known=round(100.0 * (cand_c - ctrl_c) / known_n, 4) if known_n else None,
        wins=wins,
        ties=both_1 + both_0,
        losses=losses,
        mcnemar_two_sided_p=round(exact_mcnemar_p(wins, losses), 8) if known_n else None,
        bounds_pairs_all=[lo_sum, hi_sum],
        bounds_pp_all=[
            round(100.0 * lo_sum / n_plan, 4) if n_plan else 0.0,
            round(100.0 * hi_sum / n_plan, 4) if n_plan else 0.0,
        ],
    )
    if with_ci and known_n == n_plan and n_plan > 0:
        bs = stratified_block_bootstrap(by_st, n_boot=n_boot)
        out["bootstrap_95ci_pp"] = bs["ci95_two_sided"]
        out["bootstrap_one_sided_lower95_pp"] = bs["lower95_one_sided"]
    return out


def recount_available(ledgers_dir: Path = LEDGERS, *, n_boot: int = BOOTSTRAP_N) -> dict:
    out: dict[str, object] = dict(
        blocks_sha256={
            st: hashlib.sha256((PKG / f"blocks_{st.lower()}.csv").read_bytes()).hexdigest()
            for st in ("G1", "G2", "G3")
        },
        non_inferiority_at42_margin_pp=NON_INFERIORITY_MARGIN_PP,
    )
    for st in ("G1", "G2", "G3"):
        blocks = _load_csv(PKG / f"blocks_{st.lower()}.csv")
        lp = ledgers_dir / f"{st}.csv"
        rows = _load_csv(lp) if lp.is_file() else []
        by_blk: dict[str, dict[str, dict[str, str]]] = {}
        for r in rows:
            by_blk.setdefault(r["block_id"], {})[r["arm"]] = r

        if st == "G2":
            comps = {}
            for name, ctrl, cand, with_ci in (
                ("R2_vs_V_primary", "V", "R2", True),
                ("V_vs_B_secondary", "B", "V", True),
                ("R2_vs_B_secondary", "B", "R2", True),
            ):
                comps[name] = {
                    m: compare_arms(
                        blocks,
                        by_blk,
                        ctrl=ctrl,
                        cand=cand,
                        getter=fn,
                        with_ci=with_ci,
                        n_boot=n_boot,
                    )
                    for m, fn in (
                        ("at42", lambda r: _opt_int(r.get("at42"))),
                        ("measured_exit42", lambda r: _opt_int(r.get("measured_exit42"))),
                        ("delivered_exit42", lambda r: _opt_int(r.get("delivered_exit42"))),
                        ("full_acceptance", lambda r: _opt_int(r.get("full_acceptance"))),
                        ("J", _row_j),
                    )
                }
            out["stage_g2"] = dict(
                planned_cells=432,
                started_cells=len(rows),
                comparisons=comps,
                by_delay={
                    f"{d}ms": compare_arms(
                        [b for b in blocks if int(b["xr_added_ms"]) == d],
                        by_blk,
                        ctrl="V",
                        cand="R2",
                        getter=_row_j,
                    )
                    for d in (0, 40)
                },
            )
        elif st == "G3":
            out["stage_g3"] = dict(
                planned_cells=60,
                started_cells=len(rows),
                by_template={
                    t: {
                        "R2_vs_V_J": compare_arms(
                            [b for b in blocks if b["template"] == t],
                            by_blk,
                            ctrl="V",
                            cand="R2",
                            getter=_row_j,
                        ),
                        "R2_vs_V_at42": compare_arms(
                            [b for b in blocks if b["template"] == t],
                            by_blk,
                            ctrl="V",
                            cand="R2",
                            getter=lambda r: _opt_int(r.get("at42")),
                        ),
                    }
                    for t in ("F1", "F2", "F3", "F4", "F6")
                },
            )
        else:
            out["stage_g1_diagnostic_only"] = dict(
                planned_cells=64,
                started_cells=len(rows),
                note="Selected from R43 history for mechanism attribution ONLY; never pooled with G2.",
                by_arm_counts={
                    arm: dict(
                        n=sum(1 for r in rows if r["arm"] == arm),
                        at42=sum(
                            1 for r in rows if r["arm"] == arm and _opt_int(r.get("at42")) == 1
                        ),
                        measured_exit42=sum(
                            1
                            for r in rows
                            if r["arm"] == arm and _opt_int(r.get("measured_exit42")) == 1
                        ),
                        J=sum(1 for r in rows if r["arm"] == arm and _row_j(r) == 1),
                    )
                    for arm in ("V", "V_RT", "V_TV_MF", "R2")
                },
            )
    return out


if __name__ == "__main__":
    print(json.dumps(recount_available(), indent=2, sort_keys=True))
