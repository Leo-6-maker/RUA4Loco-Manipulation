"""Static R37 assignments. No noise tape is generated during expansion."""

from __future__ import annotations

import hashlib
from pathlib import Path

from research.r36b.allocation import _templates, active_goal, goal_history
from rua.harness.mobile import MobileRequest
from scripts import check_r37_plan

from .records import ROOT, check, digest, sha

M = "0966b6017a98f16559a4295efe35fbfff68f886d"
H = "2c96a32a1418bb014a66586560719bb211b25f24"
PARENT = "34134040553ef248398bae335af6165c7078a038"
BRANCH = "research/r37-progress-codex"
CAMPAIGN = "r37-progress-20261229-v1"
PERMIT = ROOT / "reports/audit_r37/CONDITIONAL.json"
PROTOCOL = ROOT / "docs/plans/R37_12H.md"
PLAN = "503ba4c472fb4f3a3e5175dfc7042bb8c4ccd19d5663a271e95b27f9ef8161eb"
GRANT = "f79de6d2432626c647512e487908ac034a759121ff3f6e072e2b7b736d462244"
BASE_RULES = ("original", "limit", "stall")
METHODS = {"D": "budget", "V": "budget"}
STAGES = ("D", "V")
STATE = Path.home() / ".local/state/rua" / CAMPAIGN
LOCK = Path.home() / ".cache/rua/r35-physics.lock"
OUT = Path.home() / "rua-experiments"


def phase(stage):
    check(stage in STAGES, "unknown stage")
    check(sha(PERMIT) == GRANT and sha(PROTOCOL) == PLAN, "permit or charter drift")
    permit, blocks = check_r37_plan.verify(ROOT)
    check(
        permit["campaign"] == CAMPAIGN
        and permit["source_commit"] == H
        and permit["branch"] == BRANCH
        and Path(permit["lock"]).expanduser() == LOCK
        and Path(permit["state_dir"]).expanduser() == STATE,
        "wrong authority",
    )
    spec = permit["phases"][STAGES.index(stage)]
    check(stage == spec["stage"], "stage mismatch")
    return spec, blocks[stage]


def matrix(stage):
    if stage.startswith("39"):
        from research.r39.design import matrix as r39_matrix

        return r39_matrix(stage)
    # Static registration only. Old launchers and their STOP remain closed.
    if stage.startswith("38"):
        from research.r38.design import matrix as r38_matrix

        return r38_matrix(stage)
    spec, blocks = phase(stage)
    scripts = _templates()
    result = []
    rules = dict(zip(("C0", "C1", "C2", "C3"), (*BASE_RULES, METHODS[stage]), strict=True))
    for b in blocks:
        name = b["template"]
        p, j, seed, delay = (int(b[k]) for k in ("phase", "shift", "vision_seed", "xr_added_ms"))
        script = scripts[name]
        d = hashlib.sha256(("\n".join(script) + "\n").encode()).hexdigest()
        for position in range(1, 5):
            order = len(result) + 1
            arm = b[f"arm_{position}"]
            rid = digest([CAMPAIGN, stage, spec["sha256"], order])[:24]
            result.append(
                dict(
                    run_id=rid,
                    stage=stage,
                    order=order,
                    block_id=b["block_id"],
                    position=position,
                    stratum=b["stratum"],
                    arm=arm,
                    policy="H1",
                    rule=rules[arm],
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
    check(len(result) == spec["cells"], "partial matrix")
    return result


def request_for(c):
    cells = matrix(c["stage"])
    index = c["order"]
    check(
        type(index) is int and 1 <= index <= len(cells) and digest(cells[index - 1]) == digest(c),
        "unregistered cell",
    )
    return MobileRequest(c["run_id"], goal_xy=active_goal(c["template"], 0), max_retries=3)


def bind_physics(c, folder, physical):
    request_for(c)
    k = c["origin_step"]
    check(folder.name == c["run_id"] and k == physical["origin_step"], "different task")
    goals = [
        [t, list(xy)] for t, xy in goal_history(c["template"]) if k + 5 * t < physical["end_step"]
    ]
    check(
        goals
        and goals == physical["goal_history"]
        and [physical["goal_tick"], list(physical["goal_xy"])] == goals[-1],
        "wrong target or clock",
    )


def inventory():
    result = []
    for stage in STAGES:
        cfg = matrix(stage)
        for c in cfg:
            req = request_for(c)
            check(req.task_id == c["run_id"] and req.deadline_s == 42, "bad intent")
            result.append(dict(c, goals=goal_history(c["template"])))
    check(len({c["run_id"] for c in result}) == 128, "duplicate assignment")
    return result
