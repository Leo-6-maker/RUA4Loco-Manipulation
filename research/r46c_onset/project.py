"""Produce de-identified scientific projections. Old and new clocks stay separate."""

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median

from research.r46c.archives import require, save

from .recount import migration, rows
from .sources import PUB

META = "source_sha stage block arm run_id attempt order seal cohort delay relative phase shift status".split()
HISTORY = "epoch prior_walk prior_cancel walk_k sl_k walk_pad inference delay_sl active_ms rx_age_ms reach progress first_cid last_cid arm_moves lift_moves prior_pad prior_support prior_object_z prior_object_mx last_t last_dx last_dy last_dz last_duration_ms last_prior_z tcp_z proxy_clip_increment before_clip_same_body delta_clip_same_body last_move_residual_um knots new_knots bind_error_nm clip_x clip_y goal_dx".split()
CONTACT = "x0_mx first_loss_ms off_status off_ms off_mx off_vx tap_status tap_ms tap_mx tap_y tap_vx ordered pad_return transport residual tilt_deg near_tip x420_mx vx420 A420 floor_2s_ms vx_step vx_mid vx_fd_err mx_step mx_mid".split()
KIN = [
    f"t{t}_{n}"
    for t in (50, 100, 140, 420)
    for n in ("base", "rotation", "arm", "arm_sync", "tcp", "obj", "pad", "vx")
]
FIELDS = META + HISTORY + CONTACT + KIN


def public(data):
    m = {r["run_id"]: r for r in migration()}
    b = {(r["cohort"], r["order"]): r for r in rows(PUB / "finish.csv")}
    old = {(r["cohort"], r["order"]): r for r in rows(PUB / "votes.csv")}
    result = []
    for r in data:
        idx = r["cohort"], r["order"]
        grade = m[r["run_id"]] if r["cohort"] == "r45M" else b[idx]
        require((grade["block"], grade["arm"]) == (r["block"], r["arm"]), "endpoint join")
        out = {k: r.get(k) for k in FIELDS}
        if r["cohort"] == "r45M":
            out["s1"] = grade["s1"]
        elif idx in old:
            require(old[idx]["block"] == r["block"] and old[idx]["arm"] == r["arm"], "vote join")
            out["s1"] = old[idx]["s1"]
        else:
            out["s1"] = None
        out.update(
            {k: grade[k] for k in ("at42", "exit42", "accept", "J", "floor_ms", "stage_loss")}
        )
        if r.get("progress") == "confirmed":
            out["object_shift_to_walk"] = round(r["x0_mx"] - r["prior_object_mx"], 6)
        result.append(out)
    return result


def stats(archive):
    out = []
    for group in sorted({r["cohort"] for r in archive}):
        for parity in (0, 1):
            g = [r for r in archive if r["cohort"] == group and int(r["relative"]) % 2 == parity]
            a = [r for r in g if r.get("walk_k")]
            paired = [r for r in a if r["status"] == "aligned"]
            measures = {}
            for name in (
                "clip_x",
                "t100_arm",
                "off_vx",
                "tap_mx",
                "x420_mx",
                "delta_clip_same_body",
                "object_shift_to_walk",
            ):
                v = [float(r[name]) for r in paired if r.get(name) not in (None, "")]
                measures[name + "_median"] = round(median(v), 6) if v else None
            out.append(
                dict(
                    cohort=group,
                    parity=parity,
                    allocated=len(g),
                    archives=sum(bool(r.get("seal")) for r in g),
                    entered=len(a),
                    prior_walk=sum(int(r["prior_walk"]) > 0 for r in a),
                    prior_cancel=sum(int(r["prior_cancel"]) > 0 for r in a),
                    epoch2=sum(int(r["epoch"]) == 2 for r in a),
                    s1_eligible=sum(r.get("s1") in ("unchanged", "soft_start") for r in a),
                    votes_soft=sum(r.get("s1") == "soft_start" for r in a)
                    if any(r.get("s1") in ("unchanged", "soft_start") for r in a)
                    else None,
                    aligned=len(paired),
                    early_floor=sum(bool(r["floor_2s_ms"]) for r in paired),
                    **measures,
                )
            )
    return out


def write(path, dest):
    with path.open() as f:
        data = [json.loads(line) for line in f]
    require(
        len({r["run_id"] for r in data}) == len(data) == 848
        and sum(bool(r["seal"]) for r in data) == 847,
        "coverage",
    )
    require(
        Counter(r["cohort"] for r in data)
        == dict(r42bC=128, r43C=128, r43M=64, r44G2=432, r45M=96),
        "population",
    )
    exports = public(data)
    save(dest / "history.csv", exports)
    save(dest / "history_groups.csv", stats(exports))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    write(a.input, a.out)
