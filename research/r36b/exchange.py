"""Read-only cross-review of A-side v1 interface data. Never load an A implementation.

Construct single-state probes of the pinned B1/H1 decision code. No online provider
can import these snapshots as task state. Neither simulated actions nor labels
from a counterfactual continuation are produced here.
"""

import hashlib
import json
import math
from pathlib import Path

from research.r35b.b2.intake import load, require
from research.r35b.b2.provider import PINS, _pinned
from rua.harness.mobile import decision_step

SOURCE = "ccff4b01fd915f930f1a6473ce95b8f4941cc1c0"
SHA = "458749b8f15ed82bc5d15760520aaf2d976b2217263ebcea54b76d35b062fc9d"
DIR = Path(__file__).resolve().parents[2] / "reports/r36b/exchange"
OPS = ("NOOP", "MOVE_ARM", "CANCEL", "GRIP", "RELEASE", "WALK")


def probe(kind, obs, intent, prior, start, *, mixed=False):
    # D2/D3 do not use any missing joints/IMU data. Preserve all supplied fields.
    row = [0.0] * 52
    row[:8] = [
        obs["tick"],
        obs["sim_t_s"],
        obs["obs_t_s"] if mixed else obs["sim_t_s"],
        0.0,
        obs["mode"],
        obs["epoch"],
        0.0,
        float(obs["arm_busy"]),
    ]
    row[8:11] = obs["ee_xyz_m"]
    row[14] = row[48] = 1.0
    row[15:18] = obs["base_xyz_m"]
    row[28] = obs["feet_mask"]
    row[30:39] = [
        *obs["obj_xyz_m"],
        *obs["obj_vel_ms"],
        obs["pad_contacts"],
        obs["obj_support"],
        float(obs["walk_busy"]),
    ]
    row[42] = obs["base_yaw_rad"]
    row[45] = obs["loco_settled_steps"]
    _pinned("common34")
    ctrl = _pinned("policies34").EqualSkillDecisionController(
        dict(arm=kind, slot_b_xy=intent["active_slot_b_xy_m"], duration_ticks=4200), 0
    )
    ctrl._go(start["initial_phase"], start["initial_phase_enter_tick"])
    ctrl.sub_iters = start["initial_sub_iters"]
    ctrl.last_cmd_tick = start["initial_last_cmd_tick"]
    ctrl.cid = prior["last_proposal_id"]
    nxt, p = decision_step(ctrl, tuple(row))
    require(nxt is not None, "ineligible synthetic probe")
    return dict(
        op=OPS[int(p[0])],
        cid=int(p[1]) if p[0] else None,
        phase=nxt.phase,
        stale=nxt.stale_wait_ticks > 0,
        ref=list(p[3:6]) if p[0] == 1 else None,
        duration_s=p[6] if p[0] == 1 else None,
    )


def run():
    path = DIR / "A36.json"
    require(hashlib.sha256(path.read_bytes()).hexdigest() == SHA, "foreign fixture")
    source = load(path)
    require(source["physical_authorized"] == 0 and source["label_free"] is True, "scope")
    output = []
    for f in source["fixtures"]:
        obs, intent, prior, start = (f[k] for k in ("obs", "intent", "prior", "session_init"))
        probes = {}
        for name in ("B1", "H1"):
            live = probe(name, obs, intent, prior, start)
            mixed = probe(name, obs, intent, prior, start, mixed=True)
            # Read only after computing both predictions. Never input expectations to a provider.
            given = f["expected_by_policy"][name]
            params = given["params"]
            probes[name] = dict(
                separate_clocks=live,
                camera_as_body=mixed,
                phase_same=given["next_phase"] == live["phase"],
                op_same=given["primitive"] == live["op"],
                id_same=given["proposal_id"] == live["cid"],
                payload_same=(
                    math.dist(live["ref"], params["ref_xyz"]) < 1e-10
                    and abs(live["duration_s"] - params["dur_s"]) < 1e-10
                )
                if live["ref"] and "ref_xyz" in params
                else None,
            )
        ids = [
            v["proposal_id"]
            for v in f["expected_by_policy"].values()
            if v["proposal_id"] is not None
        ]
        output.append(
            dict(
                case=f["fixture_id"],
                tick=obs["tick"],
                prior=prior["last_proposal_id"],
                nonidle=len(ids),
                nonmonotone=sum(i <= prior["last_proposal_id"] for i in ids),
                feasible_plant_time=any(
                    abs((2300 + j) * 0.005 + obs["tick"] * 0.01 - obs["sim_t_s"]) < 1e-7
                    for j in range(-40, 41, 2)
                ),
                age_ticks=obs["obs_age_ticks"],
                budget_ok=abs(intent["remaining_budget_s"] - (4200 - obs["tick"]) * 0.01) < 1e-8,
                probes=probes,
            )
        )
    return dict(
        source=SOURCE,
        sha256=SHA,
        frozen=PINS,
        cases=output,
        physical_starts=0,
        real_h2_executed=False,
    )


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True, indent=2, allow_nan=False))
