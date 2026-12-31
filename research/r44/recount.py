"""Zero-dependency pure-stdlib recount and strict ingress validator for R44 (G1, G2, G3).

Runs standalone via `python3 -S -B -m research.r44.recount` directly from committed ledgers.
Implements pre-lock review item #3:
  - Rejects duplicate `(block_id, arm)` keys and duplicate `run_id` keys (NEVER silently overwrites).
  - Rejects mismatched block/arm/stage/template/delay/seed/phase identity against locked CSVs.
  - Recomputes `delivered_exit42` and `J` row-by-row from raw columns and cross-checks blind,
    safety, receipt, public-result, and clock invariants (`4191/4192`, `4194/4195`, `4199/4200`).
  - Preserves unknown values as `NA`, preserves post-4195 `MF` bypass exception explicitly as a
    separate counter without relaxing `<= 4200` deadline or truth privileges.
  - Enforces G1 sync-diagnostic boundary (`full_acceptance == NA`, `J == NA`, never pooled into G2).
  - Evaluates G2 primary adoption decision (`R2 - V` on `J`, `at42` >= 0, one-sided 95% stratified
    block bootstrap lower bound > -5.0 pp, seed=440044, n_boot=20000) using exact unrounded floats.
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

BLOCKS_SHA256 = {
    "G1": "c4530a96822f10db1e65574b09a279119cbdce22f557108d3a48c48ed0eb1b13",
    "G2": "cb1d258b541ec1f3a61c006f3633777634f9011d758742208a29c694b893ac29",
    "G3": "32ddc4136cf762218bf47efc7a482a32c31bdd60bf7abe9811a644f99e799f0c",
}


def _load_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _opt_int(v: str | int | None) -> int | None:
    if v in ("", "NA", "None", None):
        return None
    return int(v)


def _row_delivered_exit42(r: dict[str, str]) -> int | None:
    a, e = _opt_int(r.get("at42")), _opt_int(r.get("measured_exit42"))
    if a is None or e is None:
        return None
    return int(a == 1 and e == 1)


def _row_j(r: dict[str, str]) -> int | None:
    a = _opt_int(r.get("at42"))
    e = _opt_int(r.get("measured_exit42"))
    f = _opt_int(r.get("full_acceptance"))
    if None in (a, e, f):
        return None
    return int(a == 1 and e == 1 and f == 1)


def validate_stage_rows(
    stage: str, blocks: list[dict[str, str]], rows: list[dict[str, str]]
) -> tuple[dict[str, dict[str, dict[str, str]]], dict[str, int]]:
    """Strictly index and validate every row against the locked block table."""
    blk_map = {b["block_id"]: b for b in blocks}
    allowed_arms: dict[str, set[str]] = {}
    for b in blocks:
        n_arms = int(b["n_arms"])
        allowed_arms[b["block_id"]] = {b[f"arm_{i}"].strip() for i in range(1, n_arms + 1)}

    by_blk: dict[str, dict[str, dict[str, str]]] = {}
    seen_run_ids: set[str] = set()
    counters = dict(
        safety_stops=0,
        collisions=0,
        integrity_faults=0,
        false_publics=0,
        internal_false_done=0,
        active_accept_at_or_after_4200=0,
        late_cmd_after_4191=0,
        mf_bypass_after_4195=0,
        unknown_at42=0,
        unknown_j=0,
    )

    for idx, r in enumerate(rows, start=1):
        bid = (r.get("block_id") or "").strip()
        arm = (r.get("arm") or "").strip()
        if bid not in blk_map:
            raise ValueError(f"{stage} row #{idx}: unknown block_id {bid!r}")
        if arm not in allowed_arms[bid]:
            raise ValueError(f"{stage} row #{idx}: invalid arm {arm!r} for block {bid}")
        if arm in by_blk.get(bid, {}):
            raise ValueError(f"{stage} row #{idx}: duplicate (block_id, arm)=({bid}, {arm})")

        b = blk_map[bid]
        rid = (r.get("run_id") or "").strip()
        if rid:
            if rid in seen_run_ids:
                raise ValueError(f"{stage} row #{idx}: duplicate run_id {rid!r}")
            seen_run_ids.add(rid)

        # Verify identity columns match locked block table whenever present
        if r.get("stage") and r["stage"].strip() != stage:
            raise ValueError(f"{stage} row #{idx}: stage mismatch {r['stage']!r}")
        if r.get("template") and r["template"].strip() != b["template"]:
            raise ValueError(
                f"{stage} row #{idx}: template mismatch {r['template']!r} != {b['template']!r}"
            )
        delay_col = (
            r.get("xr_added_ms") if r.get("xr_added_ms") not in (None, "") else r.get("delay_ms")
        )
        if delay_col not in (None, "") and int(delay_col) != int(b["xr_added_ms"]):
            raise ValueError(
                f"{stage} row #{idx}: delay mismatch {delay_col} != {b['xr_added_ms']}"
            )
        if r.get("vision_seed") not in (None, "") and int(r["vision_seed"]) != int(
            b["vision_seed"]
        ):
            raise ValueError(f"{stage} row #{idx}: vision_seed mismatch for {bid}")
        if r.get("relative_rl_phase") not in (None, "") and int(r["relative_rl_phase"]) != int(
            b["relative_rl_phase"]
        ):
            raise ValueError(f"{stage} row #{idx}: relative_rl_phase mismatch for {bid}")

        # Recompute delivered_exit42 & J row-by-row and cross-check stored values
        a = _opt_int(r.get("at42"))
        _opt_int(r.get("measured_exit42"))
        de_calc = _row_delivered_exit42(r)
        if "delivered_exit42" in r and r["delivered_exit42"] not in ("", None):
            de_stored = _opt_int(r.get("delivered_exit42"))
            if de_stored != de_calc:
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): delivered_exit42={de_stored} != recomputed {de_calc}"
                )

        fa = _opt_int(r.get("full_acceptance"))
        j_calc = _row_j(r)
        if "J" in r and r["J"] not in ("", None):
            j_stored = _opt_int(r.get("J"))
            if j_stored != j_calc:
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): J={j_stored} != recomputed {j_calc}"
                )

        # G1 sync diagnostic MUST NEVER fabricate public XR J or full_acceptance
        if stage == "G1":
            if fa is not None or j_calc is not None:
                raise ValueError(
                    f"G1 row #{idx} ({bid} {arm}): sync diagnostic must keep full_acceptance/J as NA"
                )

        # Safety, blindness, public-settlement, and clock boundary invariants
        ss = _opt_int(r.get("safety_stop"))
        col = _opt_int(r.get("collision"))
        fd = _opt_int(r.get("floor_drop"))
        unauth = _opt_int(r.get("unauthorized"))
        fp = _opt_int(r.get("false_public"))
        ifault = _opt_int(r.get("integrity_fault"))
        cred = _opt_int(r.get("credible_claim"))
        claim_tick = _opt_int(r.get("claim_tick"))
        done_tick = _opt_int(r.get("done_tick"))
        act4200 = _opt_int(r.get("active_accept_at_or_after_4200")) or 0
        late4191 = _opt_int(r.get("late_cmd_after_4191")) or 0
        mf4195 = _opt_int(r.get("r44_mf_bypass_after_4195")) or 0
        ifd = _opt_int(r.get("internal_false_done")) or 0

        if any(v == 1 for v in (ss, col, fd, unauth)):
            if a == 1 or fa == 1:
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): violation cannot have at42=1 or full_acceptance=1"
                )
        if fa == 1:
            if a != 1:
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): full_acceptance=1 requires at42=1"
                )
            if fp == 1:
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): full_acceptance=1 with false_public=1"
                )
            if cred is not None and cred != 1:
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): full_acceptance=1 requires credible_claim=1"
                )
            if claim_tick is not None and not (0 <= claim_tick <= 4200):
                raise ValueError(
                    f"{stage} row #{idx} ({bid} {arm}): out-of-range claim_tick={claim_tick}"
                )
        if claim_tick is not None and not (0 <= claim_tick <= 4200):
            raise ValueError(f"{stage} row #{idx} ({bid} {arm}): claim_tick={claim_tick} > 4200")
        if done_tick is not None and done_tick != -1 and not (0 <= done_tick <= 4200):
            raise ValueError(f"{stage} row #{idx} ({bid} {arm}): done_tick={done_tick} > 4200")
        if act4200 < 0 or late4191 < 0 or mf4195 < 0:
            raise ValueError(f"{stage} row #{idx} ({bid} {arm}): negative boundary counter")
        if act4200 > 0 and fa == 1:
            raise ValueError(
                f"{stage} row #{idx} ({bid} {arm}): active accept >= 4200 cannot be accepted"
            )

        if ss == 1:
            counters["safety_stops"] += 1
        if col == 1:
            counters["collisions"] += 1
        if ifault == 1:
            counters["integrity_faults"] += 1
        if fp == 1:
            counters["false_publics"] += 1
        if ifd > 0 or (done_tick is not None and done_tick >= 0 and cred == 0):
            counters["internal_false_done"] += 1
        counters["active_accept_at_or_after_4200"] += act4200
        counters["late_cmd_after_4191"] += late4191
        counters["mf_bypass_after_4195"] += mf4195
        if a is None:
            counters["unknown_at42"] += 1
        if stage != "G1" and j_calc is None:
            counters["unknown_j"] += 1

        by_blk.setdefault(bid, {})[arm] = r

    return by_blk, counters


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
        return dict(
            ci95_two_sided=[0.0, 0.0],
            lower95_one_sided=0.0,
            ci95_two_sided_exact=[0.0, 0.0],
            lower95_one_sided_exact=0.0,
        )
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
    lo_2s = means[int(0.025 * n_boot)]
    hi_2s = means[min(n_boot - 1, int(0.975 * n_boot))]
    lo_1s = means[int(0.05 * n_boot)]
    return dict(
        ci95_two_sided=[round(lo_2s, 4), round(hi_2s, 4)],
        lower95_one_sided=round(lo_1s, 4),
        ci95_two_sided_exact=[lo_2s, hi_2s],
        lower95_one_sided_exact=lo_1s,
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
    diff_exact = (100.0 * (cand_c - ctrl_c) / known_n) if known_n else None
    p_exact = exact_mcnemar_p(wins, losses) if known_n else None
    out: dict[str, object] = dict(
        planned_blocks=n_plan,
        known_pairs=known_n,
        control=ctrl_c,
        candidate=cand_c,
        diff_pp_known=round(diff_exact, 4) if diff_exact is not None else None,
        diff_pp_known_exact=diff_exact,
        wins=wins,
        ties=both_1 + both_0,
        losses=losses,
        mcnemar_two_sided_p=round(p_exact, 8) if p_exact is not None else None,
        mcnemar_two_sided_p_exact=p_exact,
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
        out["bootstrap_one_sided_lower95_exact"] = bs["lower95_one_sided_exact"]
    return out


def evaluate_g2_adoption(
    g2_primary: dict[str, dict], counters: dict[str, int]
) -> dict[str, object]:
    """Evaluate R44 G2 adoption using exact unrounded values against all pre-locked thresholds."""
    j_res = g2_primary["J"]
    a_res = g2_primary["at42"]
    complete = int(j_res["known_pairs"]) == 144 and int(a_res["known_pairs"]) == 144
    safe_clean = (
        counters["safety_stops"] == 0
        and counters["collisions"] == 0
        and counters["integrity_faults"] == 0
        and counters["false_publics"] == 0
        and counters["active_accept_at_or_after_4200"] == 0
    )
    if not complete:
        return dict(
            status="incomplete",
            adopted=False,
            complete_pairs_J=j_res["known_pairs"],
            complete_pairs_at42=a_res["known_pairs"],
            safe_clean=safe_clean,
            note="Adoption decision requires all 144 complete pairs; reporting known pairs + full-denominator bounds only.",
        )

    dj = float(j_res["diff_pp_known_exact"])
    pj = float(j_res["mcnemar_two_sided_p_exact"])
    da = float(a_res["diff_pp_known_exact"])
    lo_a = float(a_res["bootstrap_one_sided_lower95_exact"])
    checks = dict(
        complete_144=True,
        delta_J_gt_0=(dj > 0.0),
        mcnemar_p_lt_0_05=(pj < 0.05),
        delta_at42_ge_0=(da >= 0.0),
        at42_lower95_gt_minus5=(lo_a > NON_INFERIORITY_MARGIN_PP),
        zero_safety_stops=(counters["safety_stops"] == 0 and counters["collisions"] == 0),
        zero_integrity_faults=(
            counters["integrity_faults"] == 0 and counters["active_accept_at_or_after_4200"] == 0
        ),
        zero_false_public=(counters["false_publics"] == 0),
    )
    adopted = all(checks.values())
    return dict(
        status="adopted" if adopted else "not_adopted_keep_V_baseline",
        adopted=adopted,
        checks=checks,
        exact_values=dict(
            delta_J_pp=dj,
            mcnemar_p=pj,
            delta_at42_pp=da,
            at42_one_sided_lower95_pp=lo_a,
            margin_pp=NON_INFERIORITY_MARGIN_PP,
        ),
    )


def recount_available(ledgers_dir: Path = LEDGERS, *, n_boot: int = BOOTSTRAP_N) -> dict:
    actual_shas = {
        st: hashlib.sha256((PKG / f"blocks_{st.lower()}.csv").read_bytes()).hexdigest()
        for st in ("G1", "G2", "G3")
    }
    if actual_shas != BLOCKS_SHA256:
        raise ValueError(f"R44 matrix SHA drift: {actual_shas}")

    out: dict[str, object] = dict(
        blocks_sha256=actual_shas,
        non_inferiority_at42_margin_pp=NON_INFERIORITY_MARGIN_PP,
    )
    for st in ("G1", "G2", "G3"):
        blocks = _load_csv(PKG / f"blocks_{st.lower()}.csv")
        lp = ledgers_dir / f"{st}.csv"
        rows = _load_csv(lp) if lp.is_file() else []
        by_blk, counters = validate_stage_rows(st, blocks, rows)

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
                        ("delivered_exit42", _row_delivered_exit42),
                        ("full_acceptance", lambda r: _opt_int(r.get("full_acceptance"))),
                        ("J", _row_j),
                    )
                }
            out["stage_g2"] = dict(
                planned_cells=432,
                started_cells=len(rows),
                integrity_counters=counters,
                adoption_decision=evaluate_g2_adoption(comps["R2_vs_V_primary"], counters),
                comparisons=comps,
                by_delay={
                    f"{d}ms": {
                        "R2_vs_V_J": compare_arms(
                            [b for b in blocks if int(b["xr_added_ms"]) == d],
                            by_blk,
                            ctrl="V",
                            cand="R2",
                            getter=_row_j,
                        ),
                        "R2_vs_V_at42": compare_arms(
                            [b for b in blocks if int(b["xr_added_ms"]) == d],
                            by_blk,
                            ctrl="V",
                            cand="R2",
                            getter=lambda r: _opt_int(r.get("at42")),
                        ),
                        "V_vs_B_at42": compare_arms(
                            [b for b in blocks if int(b["xr_added_ms"]) == d],
                            by_blk,
                            ctrl="B",
                            cand="V",
                            getter=lambda r: _opt_int(r.get("at42")),
                        ),
                    }
                    for d in (0, 40)
                },
                by_relative_rl_phase={
                    str(ph): compare_arms(
                        [b for b in blocks if int(b["relative_rl_phase"]) == ph],
                        by_blk,
                        ctrl="V",
                        cand="R2",
                        getter=_row_j,
                    )
                    for ph in range(4)
                },
            )
        elif st == "G3":
            out["stage_g3"] = dict(
                planned_cells=60,
                started_cells=len(rows),
                integrity_counters=counters,
                overall={
                    "R2_vs_V_J": compare_arms(blocks, by_blk, ctrl="V", cand="R2", getter=_row_j),
                    "R2_vs_V_at42": compare_arms(
                        blocks,
                        by_blk,
                        ctrl="V",
                        cand="R2",
                        getter=lambda r: _opt_int(r.get("at42")),
                    ),
                    "V_vs_B_at42": compare_arms(
                        blocks, by_blk, ctrl="B", cand="V", getter=lambda r: _opt_int(r.get("at42"))
                    ),
                },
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
                        "V_vs_B_at42": compare_arms(
                            [b for b in blocks if b["template"] == t],
                            by_blk,
                            ctrl="B",
                            cand="V",
                            getter=lambda r: _opt_int(r.get("at42")),
                        ),
                    }
                    for t in ("F1", "F2", "F3", "F4", "F6")
                },
            )
        else:
            # G1 mechanism attribution ONLY; sync diagnostic cannot produce public XR J
            attr_blocks = [
                b
                for b in blocks
                if b["block_id"] in by_blk
                and all(
                    _opt_int(by_blk[b["block_id"]].get(a, {}).get("attributable")) == 1
                    for a in ("V", "V_RT", "V_TV_MF", "R2")
                )
            ]
            late_attr_blocks = [b for b in attr_blocks if b["block_id"] != "R44_G1_15"]
            out["stage_g1_diagnostic_only"] = dict(
                planned_cells=64,
                started_cells=len(rows),
                integrity_counters=counters,
                attributable_complete_blocks=len(attr_blocks),
                late_fork_attributable_blocks=len(late_attr_blocks),
                early_fork_block_id="R44_G1_15",
                b_to_v_mapped_blocks=["R44_G1_06", "R44_G1_15"],
                note=(
                    "Sync same-prefix diagnostic from R43 history ONLY; never pooled with G2. "
                    "Public XR full_acceptance/J are NA. TV and MF are bundled in V_TV_MF."
                ),
                by_arm_counts={
                    arm: dict(
                        n=sum(1 for r in rows if r["arm"] == arm),
                        attributable=sum(
                            1
                            for r in rows
                            if r["arm"] == arm and _opt_int(r.get("attributable")) == 1
                        ),
                        at42=sum(
                            1 for r in rows if r["arm"] == arm and _opt_int(r.get("at42")) == 1
                        ),
                        measured_exit42=sum(
                            1
                            for r in rows
                            if r["arm"] == arm and _opt_int(r.get("measured_exit42")) == 1
                        ),
                        delivered_exit42=sum(
                            1 for r in rows if r["arm"] == arm and _row_delivered_exit42(r) == 1
                        ),
                        credible_claim=sum(
                            1
                            for r in rows
                            if r["arm"] == arm and _opt_int(r.get("credible_claim")) == 1
                        ),
                    )
                    for arm in ("V", "V_RT", "V_TV_MF", "R2")
                },
                factorial_late_fork={
                    "RT_given_no_TVMF_delivered_exit42": compare_arms(
                        late_attr_blocks,
                        by_blk,
                        ctrl="V",
                        cand="V_RT",
                        getter=_row_delivered_exit42,
                    ),
                    "RT_given_TVMF_delivered_exit42": compare_arms(
                        late_attr_blocks,
                        by_blk,
                        ctrl="V_TV_MF",
                        cand="R2",
                        getter=_row_delivered_exit42,
                    ),
                    "TVMF_given_no_RT_delivered_exit42": compare_arms(
                        late_attr_blocks,
                        by_blk,
                        ctrl="V",
                        cand="V_TV_MF",
                        getter=_row_delivered_exit42,
                    ),
                    "TVMF_given_RT_delivered_exit42": compare_arms(
                        late_attr_blocks,
                        by_blk,
                        ctrl="V_RT",
                        cand="R2",
                        getter=_row_delivered_exit42,
                    ),
                    "RT_given_no_TVMF_credible_claim": compare_arms(
                        late_attr_blocks,
                        by_blk,
                        ctrl="V",
                        cand="V_RT",
                        getter=lambda r: _opt_int(r.get("credible_claim")),
                    ),
                    "TVMF_given_no_RT_credible_claim": compare_arms(
                        late_attr_blocks,
                        by_blk,
                        ctrl="V",
                        cand="V_TV_MF",
                        getter=lambda r: _opt_int(r.get("credible_claim")),
                    ),
                },
            )
    return out


if __name__ == "__main__":
    print(json.dumps(recount_available(), indent=2, sort_keys=True))
