"""Preflight real R15/R14 records against the still installed provider. No ROS."""

import json
import math

from r7_common import R6, WS, lines, read, require, sha
from r14_score import runpath
from r16_baseline import C03, OLD, ROOT
from r16_path import bound, inspect, reserve, world
from wbc_prefix import installed

from rua.harness.continuous import angle


def prefix(folder, planner):
    run = runpath(folder)
    ev = lines(run / "ros.jsonl")
    t, data = next((t, v) for t, k, v in ev if k == "precheck")

    def latest(key):
        return next((s, v) for s, k, v in reversed(ev) if k == key and s <= t)

    received, measurement = latest("ee")
    solver, reference = latest("policy_window")
    policy, _ = latest("policy")
    target_at, target = latest("target_window")
    m = data["actual"]
    require(
        data["reference_window"] == reference
        and m == measurement[1]
        and data["controller"] == measurement[0]
        and len(reference[0]) == 1,
        "single point and current sample",
    )
    endpoint = reference[1][-1]
    doc = world(endpoint, m)
    windows = bound(planner, doc, m, data["controller"])
    metrics = inspect(endpoint, m, doc, windows)
    epoch = lines(run / "startup.jsonl")[0]["source"]
    owner = "UNVERIFIED"
    tx = reserve(
        run.name,
        epoch,
        1,
        owner,
        f"ee:{measurement[0]}",
        round(received * 1e9),
        round(t * 1e9),
        doc,
    )
    checks = [
        "SHADOW_ONLY",
        "NO_SAME_GENERATION_LIVE_OWNER",
        "NO_ACTIVE_CANCEL_PROOF",
        "FEEDBACK_NOT_QUALIFIED",
        "NATIVE_ANGLE_LIMIT_UNKNOWN",
        "JOINT_MARGIN_SPEED_CLEARANCE_UNVERIFIED",
    ]
    if target != reference:
        checks.append("TARGET_MISMATCH")
    gates = metrics["reject"] + checks

    def forbidden(_):
        raise RuntimeError("no transport")

    require(not tx.submit(round(t * 1e9), epoch, owner, not gates, forbidden), "no release")
    ee = [(s, v) for s, k, v in ev if k == "ee" and v[2]]
    mode = next(s for s, k, v in ev if k == "mode" and v == "WBC")
    stage = next(s for s, k, v in ev if k == "phase" and v == "B_hold")
    over = next(
        (s for s, v in ee if mode <= s <= t and math.dist(v[1][:3], endpoint[:3]) > 0.010), None
    )
    return dict(
        scope="READ_ONLY_PREFIX",
        slot=folder.name,
        run_id=run.name,
        generation=epoch,
        seq=1,
        request_id=tx.request.key,
        observe=tx.request.observation,
        owner=owner,
        valid_ns=[tx.request.valid_from, tx.request.expires],
        sha256=tx.request.digest,
        R_end=endpoint,
        M=m,
        D=[*m[:2], m[2] + 0.01, *m[3:]],
        S=doc["ee"]["waypoints"][-1],
        R_t_published="UNKNOWN",
        last_changed_target=target,
        last_target_change_receipt=target_at,
        last_policy_change_receipt=solver,
        policy_receipt=policy,
        ee_receipt=received,
        preflight=t,
        policy_mode=measurement[2],
        wbc_mode=mode,
        B_hold=stage,
        first_enabled_ee=ee[0][0],
        first_over_vs_later_endpoint=over,
        controller_s=data["controller"],
        old_endpoint_s=reference[0][0],
        controller_selected_id="UNKNOWN",
        mount_state=latest("obs")[1][1][:6],
        **metrics,
        reasons=gates,
        dispatch="REJECTED_OFFLINE",
        attempted=False,
        evidence={
            k: "UNKNOWN"
            for k in ["send", "receive", "bind", "solver", "applied", "physical", "active_cancel"]
        },
        delta_old_to_request_m=math.dist(endpoint[:3], doc["ee"]["waypoints"][0]["position"]),
        delta_old_to_request_rad=angle(endpoint[3:], doc["ee"]["waypoints"][0]["quaternion_xyzw"]),
    )


def results():
    provider = read(R6 / "provider.json")
    planner = installed(provider)
    for f, v in read(ROOT / "baseline.json")["live_contract"]["planner"].items():
        require(sha(WS / f) == v, "provider identity")
    for p in [OLD / "g01/P2-B", C03 / "D0"]:
        yield prefix(p, planner)


def check():
    for r in results():
        print(json.dumps(r, allow_nan=False))
