"""Read the new M table in order. There are no launch rights in this module."""

from __future__ import annotations

import hashlib
from pathlib import Path

from research.r36b.allocation import _templates
from research.r37.records import ROOT, check, data, digest, rows, sha

M = "748a998b4e6cf303ead0db06742315189a52a65a"
H = "9f1532b6b86e9fe0854a58782d9107fa1ab83f2b"
BRANCH = "research/r38-effects-codex"
CAMPAIGN = "r38-effects-20261229-v1"
STATE = Path.home() / ".local/state/rua" / CAMPAIGN
REPORT = ROOT / "reports/r38"
PLAN = ROOT / "docs/plans/R38_LONG_RUN.md"
TABLE = ROOT / "docs/plans/r38/blocks.csv"
SHA = "837311ea43b9115d2bd9e0b67609065adf661faf1e572f50220beb8dd69c22b2"
STAGES = ("38A1", "38A2", "38R1", "38R2", "38B1", "38B2", "38X", "38V")
SLICES = (0, 4, 8, 12, 16, 20, 24, 28, 52)
PICK = REPORT / "PICK.json"
RULES = {
    "C2": "stall",
    "C3": "budget",
    "A2": "stall",
    "A3": "budget",
    "REC": "stall",
    "OPEN": "stall",
}


def blocks():
    check(
        sha(TABLE) == SHA
        and sha(PLAN) == "c349c454e9a3a90dfb0850995c109bad53fb3582c5e7e7ceb6f67fb9c52e56c0",
        "plan bytes",
    )
    return rows(TABLE)


def matrix(stage, *, static=False):
    i = STAGES.index(stage)
    scripts = _templates()
    chosen = "PICK" if static or stage != "38V" else data(PICK)["selected"]
    result = []
    for b in blocks()[SLICES[i] : SLICES[i + 1]]:
        name = b["template"]
        p, j, seed, delay = (int(b[k]) for k in ("phase", "shift", "vision_seed", "xr_added_ms"))
        script = scripts[name]
        d = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        check(
            stage[2] == b["stage"]
            and p in range(4)
            and j % 2 == 0
            and b["physical_authorized"] == "0",
            "invalid block",
        )
        for pos in range(1, int(b["n_arms"]) + 1):
            order = len(result) + 1
            slot = b[f"arm_{pos}"]
            arm = chosen if slot == "PICK" else slot
            check(arm in RULES or static and arm == "PICK", "unavailable method")
            rid = digest([CAMPAIGN, SHA, stage, order])[:24]
            result.append(
                dict(
                    run_id=rid,
                    campaign=CAMPAIGN,
                    stage=stage,
                    order=order,
                    block_id=b["block_id"],
                    position=pos,
                    stratum=b["vision"],
                    arm=arm,
                    slot=slot,
                    policy="H1",
                    rule=RULES.get(arm),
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
    check(
        len(result) == (48 if stage == "38V" else 16 if stage == "38X" else 8), "incomplete slice"
    )
    return result


def target(stage):
    check(stage in STAGES, "foreign stage")
    return Path.home() / "rua-experiments" / (CAMPAIGN + "-" + stage)


def spent(stage):
    check(stage in STAGES, "foreign stage")
    return STATE / (stage + ".spent")
