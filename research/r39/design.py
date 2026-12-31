"""Read the new M table in order. There are no launch rights in this module."""

from __future__ import annotations

import hashlib
from pathlib import Path

from research.r36b.allocation import _templates
from research.r37.records import ROOT, check, data, digest, rows, sha

M = "b36d79205a1358f5e331c8f7b7d246d2614d7eef"
H = "ce5e9ee3b8ccea31464380e492986865fbaae7d4"
BRANCH = "research/r39-overlap-codex"
CAMPAIGN = "r39-overlap-v1"
STATE = Path.home() / ".local/state/rua" / CAMPAIGN
REPORT = ROOT / "reports/r39"
PLAN = ROOT / "docs/plans/R39_LONG_RUN.md"
TABLE = ROOT / "docs/plans/r39/blocks.csv"
PERMIT = TABLE.with_name("CONDITIONAL.json")
GRANT = "d7f092ca85e912bd2d2179d0c2cc825cdde487c378c63186274a5f6f7197d2e4"
STAGES = ("39G0", "39G1a", "39G1b", "39G2a", "39G2b", "39G3")
SLICES = (0, 6, 10, 14, 18, 22, 46)


def blocks():
    check(sha(PERMIT) == GRANT, "different grant")
    g = data(PERMIT)
    check(all(sha(ROOT / x["path"]) == x["sha256"] for x in g["inputs"]), "fixed study inputs")
    return rows(TABLE)


def matrix(stage):
    i = STAGES.index(stage)
    scripts = _templates()
    batch = blocks()[SLICES[i] : SLICES[i + 1]]
    spec = data(PERMIT)["stages"][int(stage[3])]
    result = []
    for b in batch:
        name = b["template"]
        p, j, seed, delay = (int(b[k]) for k in ("phase", "shift", "vision_seed", "xr_added_ms"))
        script = scripts[name]
        d = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        check(
            stage[2:4] == b["stage"] == spec["id"]
            and p in range(4)
            and j % 2 == 0
            and b["physical_authorized"] == "0",
            "invalid block",
        )
        for pos in range(1, int(b["n_arms"]) + 1):
            order = len(result) + 1
            slot = b[f"arm_{pos}"]
            arm = slot
            check(arm in spec["arms"], "unavailable method")
            rid = digest([CAMPAIGN, GRANT, stage, order])[:24]
            result.append(
                dict(
                    run_id=rid,
                    campaign=CAMPAIGN,
                    stage=stage,
                    order=order,
                    block_id=b["block_id"],
                    position=pos,
                    stratum=b["stratum"],
                    arm=arm,
                    slot=slot,
                    policy="H1",
                    rule="stall",
                    scheduler="R1",
                    template=name,
                    vision_seed=seed,
                    phase=p,
                    shift=j,
                    origin_step=(2300 + j) * 5 // 2,
                    relative_rl_phase=(p - 2300 - j) % 4,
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
                    physical_authorized=0,
                    disturbances=list(script),
                    script_sha256=d,
                )
            )
    check(len(result) == (12, 8, 8, 16, 16, 48)[i], "incomplete slice")
    return result


def target(stage):
    check(stage in STAGES, "foreign stage")
    return Path.home() / "rua-experiments" / (CAMPAIGN + "-" + stage)


def spent(stage):
    check(stage in STAGES, "foreign stage")
    return STATE / (stage + ".spent")
