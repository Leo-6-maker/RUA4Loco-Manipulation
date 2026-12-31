"""Frozen deterministic experimental matrices for R40.

Three strictly separated stages:
  - 40M1 (Mechanistic Proof, DEV only): 6 historical failure/near-miss regimes x 2 arms = 12 cells
  - 40H1 (Held-Out Confirmation): 20 fresh disjoint blocks x 2 arms (BASE_REC vs H40) = 40 cells
  - 40A1 (Held-Out Single-Factor Ablation): 8 fresh disjoint blocks x 4 arms = 32 cells

All held-out blocks (40H1 + 40A1) use:
  1. 100% never-executed (phase, shift) pairs in [-40, +40] even (strictly disjoint
     from all 32 physically executed R36-R39 pairs), and
  2. 100% fresh SHA-256-derived vision_seeds strictly disjoint from all 162 R36-R39 seeds.
"""

from __future__ import annotations

import csv
import hashlib
from pathlib import Path

from research.r36b.allocation import _templates, active_goal, goal_history
from research.r37.records import ROOT, check, digest
from rua.harness.mobile import MobileRequest

CAMPAIGN = "r40-agy-v1"
STAGES = ("40M1", "40M2", "40H1", "40H2", "40A1")
REPORT = ROOT / "reports/r40"
STATE = Path.home() / ".local/state/rua" / CAMPAIGN

# Stage 40M1: exact coordinates of 6 historical failure / near-miss regimes (DEV proof only)
M1_BLOCKS = (
    # (block_id, stratum, template, delay_ms, phase, shift, vision_seed, arms)
    ("R40M1_01", "windup_f1", "F1", 0, 3, 4, 1829648418, ("BASE_REC", "WG_ONLY")),
    ("R40M1_02", "windup_sl", "SL", 0, 0, 28, 1238605988, ("BASE_REC", "WG_ONLY")),
    ("R40M1_03", "dock_f3_timeout", "F3", 40, 0, 18, 1750336377, ("WG_ONLY", "CD_ONLY")),
    ("R40M1_04", "dock_f3_refusal", "F3", 0, 1, -18, 986202849, ("WG_ONLY", "CD_ONLY")),
    ("R40M1_05", "overlap_sl_nr02", "SL", 40, 1, -4, 1996340102, ("WG_ONLY", "EO_ONLY")),
    ("R40M1_06", "full_f3_nearmiss", "F3", 40, 0, -32, 241195618, ("BASE_REC", "H40")),
)


def _historical_exclusions() -> tuple[set[tuple[int, int]], set[int]]:
    """Load all physically executed (phase, shift) pairs and all 162 historical seeds."""
    exec_ps: set[tuple[int, int]] = set()
    all_seeds: set[int] = set()
    sources = (
        (ROOT / "reports/r36b/inputs/PILOT32.csv", None),
        (ROOT / "reports/r37/ledger.csv", "started"),
        (ROOT / "reports/r38/ledger.csv", "started"),
        (ROOT / "reports/r39/physical/ledger.csv", "started"),
    )
    for path, col in sources:
        with path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                all_seeds.add(int(r["vision_seed"]))
                if col is None:
                    if int(r["block_id"][1:]) <= 5:
                        exec_ps.add((int(r["phase"]), int(r["shift"])))
                elif r.get(col) == "1":
                    exec_ps.add((int(r["phase"]), int(r["shift"])))
    for path in (ROOT / "docs/plans/r38/blocks.csv", ROOT / "docs/plans/r39/blocks.csv"):
        with path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                all_seeds.add(int(r["vision_seed"]))
    return exec_ps, all_seeds


def _fresh_seed(tag: str, forbidden: set[int]) -> int:
    salt = 0
    while True:
        h = hashlib.sha256(f"{CAMPAIGN}/seed/{tag}/{salt}".encode()).digest()
        val = int.from_bytes(h[:4], "big") % 2_000_000_000 + 10_000_000
        if val not in forbidden:
            forbidden.add(val)
            return val
        salt += 1


def _build_fresh_heldout_specs() -> tuple[list[tuple], list[tuple], list[tuple]]:
    exec_ps, forbidden_seeds = _historical_exclusions()
    never_exec = sorted(
        (p, s) for p in range(4) for s in range(-40, 41, 2) if (p, s) not in exec_ps
    )
    # Deterministically shuffle never_exec by SHA-256 so phases/shifts spread evenly across strata
    never_exec.sort(
        key=lambda ps: hashlib.sha256(f"{CAMPAIGN}/ps/{ps[0]}/{ps[1]}".encode()).digest()
    )
    check(len(never_exec) >= 48, "insufficient never-executed (phase, shift) pairs")

    # 40H1 (sealed): 20 blocks (6 F3, 6 SL, 2 F2, 2 F6, 2 F4, 2 F1), BASE_REC vs H40
    h1_plan = [
        ("F3", 0),
        ("F3", 40),
        ("F3", 0),
        ("F3", 40),
        ("F3", 0),
        ("F3", 40),
        ("SL", 0),
        ("SL", 40),
        ("SL", 0),
        ("SL", 40),
        ("SL", 0),
        ("SL", 40),
        ("F2", 0),
        ("F2", 40),
        ("F6", 0),
        ("F6", 40),
        ("F4", 0),
        ("F4", 40),
        ("F1", 0),
        ("F1", 40),
    ]
    h1_blocks = []
    for idx, (tmpl, delay) in enumerate(h1_plan):
        p, s = never_exec[idx]
        bid = f"R40H1_{idx + 1:02d}"
        seed = _fresh_seed(bid, forbidden_seeds)
        arms = ("BASE_REC", "H40") if idx % 2 == 0 else ("H40", "BASE_REC")
        h1_blocks.append((bid, f"heldout_{tmpl.lower()}", tmpl, delay, p, s, seed, arms))

    # 40A1: 8 disjoint blocks x 4 arms (BASE_REC, WG_ONLY, H40, H40_V2) = 32 cells
    a1_plan = [
        ("F3", 0),
        ("F3", 40),
        ("F3", 40),
        ("SL", 0),
        ("SL", 40),
        ("SL", 40),
        ("F2", 40),
        ("F1", 0),
    ]
    a1_orders = (
        ("BASE_REC", "WG_ONLY", "H40", "H40_V2"),
        ("H40_V2", "H40", "WG_ONLY", "BASE_REC"),
        ("WG_ONLY", "BASE_REC", "H40_V2", "H40"),
        ("H40", "H40_V2", "BASE_REC", "WG_ONLY"),
    )
    a1_blocks = []
    for idx, (tmpl, delay) in enumerate(a1_plan):
        p, s = never_exec[20 + idx]
        bid = f"R40A1_{idx + 1:02d}"
        seed = _fresh_seed(bid, forbidden_seeds)
        arms = a1_orders[idx % len(a1_orders)]
        a1_blocks.append((bid, f"ablation_{tmpl.lower()}", tmpl, delay, p, s, seed, arms))

    # 40H2: 20 BRAND-NEW disjoint blocks (never_exec[28:48]) for H40_V2 vs BASE_REC confirmation!
    h2_blocks = []
    for idx, (tmpl, delay) in enumerate(h1_plan):
        p, s = never_exec[28 + idx]
        bid = f"R40H2_{idx + 1:02d}"
        seed = _fresh_seed(bid, forbidden_seeds)
        arms = ("BASE_REC", "H40_V2") if idx % 2 == 0 else ("H40_V2", "BASE_REC")
        h2_blocks.append((bid, f"heldout2_{tmpl.lower()}", tmpl, delay, p, s, seed, arms))

    return h1_blocks, a1_blocks, h2_blocks


def matrix(stage: str) -> list[dict]:
    check(stage in STAGES, "unknown R40 stage")
    scripts = _templates()
    if stage == "40M1":
        specs = list(M1_BLOCKS)
    elif stage == "40M2":
        # DEV mechanistic proof on the 3 exact 40H1 SL failure blocks (07, 10, 12)
        h1_blocks, _, _ = _build_fresh_heldout_specs()
        b07 = h1_blocks[6]
        b10 = h1_blocks[9]
        b12 = h1_blocks[11]
        specs = [
            ("R40M2_01", "pd_sl_h1_07", b07[2], b07[3], b07[4], b07[5], b07[6], ("H40", "H40_V2")),
            ("R40M2_02", "wh_sl_h1_10", b10[2], b10[3], b10[4], b10[5], b10[6], ("H40", "H40_V2")),
            ("R40M2_03", "pd_sl_h1_12", b12[2], b12[3], b12[4], b12[5], b12[6], ("H40", "H40_V2")),
        ]
    else:
        h1_blocks, a1_blocks, h2_blocks = _build_fresh_heldout_specs()
        specs = h1_blocks if stage == "40H1" else (h2_blocks if stage == "40H2" else a1_blocks)

    cells: list[dict] = []
    for block_id, stratum, tmpl, delay, p, s, seed, arms in specs:
        check(p in range(4) and s % 2 == 0 and -40 <= s <= 40, "invalid phase/shift")
        script = scripts[tmpl]
        script_sha = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        for pos, arm in enumerate(arms, 1):
            order = len(cells) + 1
            rid = digest([CAMPAIGN, stage, block_id, pos, arm])[:24]
            cells.append(
                dict(
                    run_id=rid,
                    campaign=CAMPAIGN,
                    stage=stage,
                    order=order,
                    block_id=block_id,
                    position=pos,
                    stratum=stratum,
                    arm=arm,
                    slot=arm,
                    policy="H1",
                    rule="stall",
                    scheduler="R1",
                    template=tmpl,
                    vision_seed=seed,
                    phase=p,
                    shift=s,
                    origin_step=(2300 + s) * 5 // 2,
                    relative_rl_phase=(p - 2300 - s) % 4,
                    xr_added_ms=delay,
                    delay_ms=delay,
                    duration_ticks=4200,
                    init_grip=0.044,
                    async_rt=True,
                    transport="xr",
                    layout="parallel",
                    obs_mode="deployable",
                    max_recoveries=3,
                    skills="G1",
                    physical_authorized=1,
                    disturbances=list(script),
                    script_sha256=script_sha,
                )
            )
    return cells


def target(stage: str) -> Path:
    check(stage in STAGES, "unknown R40 stage")
    return Path.home() / "rua-experiments" / f"{CAMPAIGN}-{stage}"


def request_for(cell: dict) -> MobileRequest:
    cells = matrix(cell["stage"])
    idx = cell["order"]
    check(
        type(idx) is int and 1 <= idx <= len(cells) and digest(cells[idx - 1]) == digest(cell),
        "unregistered R40 cell",
    )
    return MobileRequest(cell["run_id"], goal_xy=active_goal(cell["template"], 0), max_retries=3)


def bind_physics(cell: dict, folder: Path, physical: dict) -> None:
    request_for(cell)
    k = cell["origin_step"]
    check(folder.name == cell["run_id"] and k == physical["origin_step"], "different R40 task")
    goals = [
        [t, list(xy)]
        for t, xy in goal_history(cell["template"])
        if k + 5 * t < physical["end_step"]
    ]
    check(
        goals
        and goals == physical["goal_history"]
        and [physical["goal_tick"], list(physical["goal_xy"])] == goals[-1],
        "wrong R40 target or clock",
    )
