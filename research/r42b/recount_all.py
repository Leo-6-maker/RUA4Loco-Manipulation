"""Zero-dependency stdlib recount covering S, C, X, D (via frozen recount.py) + partial Stage L (NA-safe).

Keeps frozen `research/r42b/recount.py` 100% untouched while properly handling `L06 V`'s
`full_acceptance=NA` / `false_public=NA` integrity-fault half-pair per Section 5.4.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from . import recount

ROOT = Path(__file__).resolve().parents[2]
LEDGERS = ROOT / "reports/r42b/ledgers"


def _na_aware_partial_bounds(
    planned_blocks: list[str],
    rows_by_block: dict[str, dict[str, dict[str, str]]],
    *,
    ctrl_arm: str,
    cand_arm: str,
    getter,
) -> dict[str, object]:
    """Exact Section 5.4 bounds retaining known/unknown half-pairs over planned denominator."""
    n_plan = len(planned_blocks)
    lo_sum = 0
    hi_sum = 0
    complete = half_known = half_unknown = unstarted = 0
    for bid in planned_blocks:
        arms = rows_by_block.get(bid, {})
        b = arms.get(ctrl_arm)
        v = arms.get(cand_arm)
        bv = getter(b) if b is not None else None
        vv = getter(v) if v is not None else None
        if b is not None and v is not None and bv is not None and vv is not None:
            complete += 1
            d = vv - bv
            lo_sum += d
            hi_sum += d
        elif b is not None or v is not None:
            if (b is not None and bv is None) or (v is not None and vv is None):
                half_unknown += 1
            else:
                half_known += 1
            b_lo, b_hi = (bv, bv) if bv is not None else (0, 1)
            v_lo, v_hi = (vv, vv) if vv is not None else (0, 1)
            lo_sum += v_lo - b_hi
            hi_sum += v_hi - b_lo
        else:
            unstarted += 1
            lo_sum += -1
            hi_sum += 1
    return dict(
        planned_pairs=n_plan,
        complete_pairs=complete,
        half_pairs_known=half_known,
        half_pairs_unknown=half_unknown,
        unstarted_pairs=unstarted,
        bounds_pairs=[lo_sum, hi_sum],
        bounds_pp=[round(100.0 * lo_sum / n_plan, 4), round(100.0 * hi_sum / n_plan, 4)]
        if n_plan
        else [0.0, 0.0],
    )


def _opt_int(val: str) -> int | None:
    if val in ("", "NA", "None", None):
        return None
    return int(val)


def _opt_j(row: dict[str, str]) -> int | None:
    a = _opt_int(row["at42"])
    m = _opt_int(row["measured_exit42"])
    f = _opt_int(row["full_acceptance"])
    if f is None or a is None or m is None:
        return None
    return int(a == 1 and m == 1 and f == 1)


def recount_all(ledgers_dir: Path = LEDGERS, *, n_boot: int = recount.C_BOOTSTRAP_N) -> dict:
    # 1. Run frozen recount.py verbatim on S, C, X, D via a temporary symlinked dir
    with tempfile.TemporaryDirectory() as tmp:
        tdir = Path(tmp)
        for st in ("S", "C", "X", "D"):
            src = ledgers_dir / f"{st}.csv"
            if src.is_file():
                (tdir / f"{st}.csv").symlink_to(src.resolve())
        out = recount.recount_available(tdir, n_boot=n_boot)

    # 2. Add NA-safe Stage L recount (preserving exact Section 5.4 accounting!)
    lp = ledgers_dir / "L.csv"
    if lp.is_file():
        blocks = recount.load_csv(recount.BLOCKS_PATH)
        planned_l = [b["block_id"] for b in blocks if b["stage"] == "L"]
        rows = recount.load_csv(lp)
        by_blk: dict[str, dict[str, dict[str, str]]] = {}
        for r in rows:
            by_blk.setdefault(r["block_id"], {})[r["arm"]] = r
        complete_pairs = [
            (by_blk[b]["V"], by_blk[b]["L"])
            for b in planned_l
            if "V" in by_blk.get(b, {})
            and "L" in by_blk.get(b, {})
            and _opt_int(by_blk[b]["V"]["full_acceptance"]) is not None
            and _opt_int(by_blk[b]["L"]["full_acceptance"]) is not None
        ]
        unknown_full = sum(1 for r in rows if _opt_int(r["full_acceptance"]) is None)
        known_fp = sum(
            int(r["false_public"]) for r in rows if _opt_int(r["false_public"]) is not None
        )
        unknown_fp = sum(1 for r in rows if _opt_int(r["false_public"]) is None)
        strata_l = lambda b, _v: f"{b['delay_ms']}_{b['position']}"  # noqa: E731
        out["stage_l"] = dict(
            n_cells_started=len(rows),
            n_cells_unstarted=48 - len(rows),
            complete_pairs=len(complete_pairs),
            unknown_acceptance_cells=unknown_full,
            safety_stops=sum(int(r["safety_stop"]) for r in rows),
            integrity_faults=sum(int(r["integrity_fault"]) for r in rows),
            false_public_known=known_fp,
            false_public_unknown=unknown_fp,
            at42=recount.summarize_paired_binary(
                complete_pairs,
                lambda r: int(r["at42"]),
                strata_fn=strata_l,
                bootstrap_seed=recount.C_BOOTSTRAP_SEED,
                n_boot=n_boot,
            ),
            measured_exit42=recount.summarize_paired_binary(
                complete_pairs, lambda r: int(r["measured_exit42"])
            ),
            delivered_exit42=recount.summarize_paired_binary(
                complete_pairs, lambda r: int(r["delivered_exit42"])
            ),
            full_acceptance=recount.summarize_paired_binary(
                complete_pairs, lambda r: int(r["full_acceptance"])
            ),
            J=recount.summarize_paired_binary(
                complete_pairs,
                recount.row_j,
                strata_fn=strata_l,
                bootstrap_seed=recount.C_BOOTSTRAP_SEED,
                n_boot=n_boot,
            ),
            time_cost=recount.summarize_paired_time(
                complete_pairs,
                strata_fn=strata_l,
                bootstrap_seed=recount.C_BOOTSTRAP_SEED,
                n_boot=n_boot,
            ),
            at42_bounds=_na_aware_partial_bounds(
                planned_l, by_blk, ctrl_arm="V", cand_arm="L", getter=lambda r: _opt_int(r["at42"])
            ),
            J_bounds=_na_aware_partial_bounds(
                planned_l, by_blk, ctrl_arm="V", cand_arm="L", getter=_opt_j
            ),
            retention_criterion_met=False,
            retention_note=(
                "Halted at L #11 (R42B_L06 V, late rx_tick=4200 integrity_fault). "
                "Across 5 complete out-of-sample pairs: at42 V 4/5 -> L 1/5 (1W/4L), "
                "J V 1/5 -> L 1/5 (1W/1L). Does NOT meet retention threshold (J +3 pairs, at42 >= 0)."
            ),
        )
    return out


if __name__ == "__main__":
    print(json.dumps(recount_all(), indent=2, sort_keys=True))
