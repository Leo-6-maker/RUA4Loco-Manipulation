"""One causal event join per R6 prefix. Frozen post-hoc targets never enter earlier requests."""

import math

import mujoco as mj
import numpy as np
from r7_common import BENCH, R6, lines, read, require, rows, sha, write
from r10_pure import load, matrix, pose
from r11_handoff import mm, mount_pose, snapshot
from r12_boundary import PREV, ROOT, bracket, physical_marks
from r12_review import records
from review_sys0 import hand

from rua.evaluation.r2 import table
from rua.harness.dual_hold import HoldSeed
from rua.harness.evidence import angle


def point(a, body):
    t = np.eye(4)
    t[:3, :3] = body.xmat.reshape(3, 3)
    t[:3, 3] = body.xpos
    return pose(a, t)


def series(a, run, source, used, clock):
    (folder,) = R6.glob("runs/*" + run)
    require(sha(folder / "hashes.json") == source, "identity")
    for key in ("hand.map", "manifest.json", "sim2.bin", "bridge.bin", "ros.jsonl"):
        require(sha(folder / key) == read(folder / "hashes.json")[key], key)
    require(sha(BENCH / "scene.xml") == read(R6 / "provider.json")["scene"], "FK")
    d = mj.MjData(mj.MjModel.from_xml_path(str(BENCH / "scene.xml")))
    h = hand(folder)
    log = lines(folder / "ros.jsonl")
    ack = next(t for t, k, v in log if k == "mode" and v == "WBC")
    stop = next(t for t, k, v in log if k == "mode" and v == "HOLD")
    cut = next(t for t, k, v in log if k == "precheck")
    key = next(t for t, k, v in log if k == "key" and v == "5" and t < ack)
    prev_t, prev = next((t, v) for t, k, v in reversed(log) if t < ack and k == "target_window")
    require(len(prev[0]) == 1 and len(prev[1][0]) == 7, "prior single")
    ((visible, ((epoch,), (target,))),) = [
        (t, v) for t, k, v in log if k == "policy_window" and ack < t < stop
    ]
    require(
        not any(k in ("send", "target_window") for t, k, v in log if ack <= t < stop),
        "not a standing segment",
    )
    marks = physical_marks(table(folder, "sim2"), 0.002)
    bridge = table(folder, "bridge")
    require(np.all(bridge[:, 76:83] == target) and np.all(bridge[:, 83] == 1), "target changed")
    selected = next(x for x in bridge if abs(1000 * (x[1] - ack) - float(used["emit_ms"])) < 1e-6)
    events = []

    def mark(name, t, scope="RECORDED", stamp=None, **extra):
        lo, hi = bracket(marks, t) if t is not None else (None, None)
        events.append(
            dict(
                run=run,
                event=name,
                scope=scope,
                wall_s=t,
                ack_ms=None if t is None else 1000 * (t - ack),
                tick_min=lo,
                tick_max=hi,
                controller_s=stamp,
                **extra,
            )
        )

    mark("WBC_request", key)
    mark("previous_target_seen", prev_t, stamp=prev[0][0], dim=7)
    mark("policy_visible_at_probe", visible, stamp=epoch, dim=7)
    mark("selected_bridge_for_first_use", float(selected[1]), bridge_key=int(selected[6]), dim=7)
    for v in clock:
        mark(
            v["event"],
            float(v["wall_s"]),
            "WALL_PROXY" if v["event"] == "wall_6ms" else "RECORDED",
            step_low=int(v["relative_to_ack_min"]),
            step_high=int(v["relative_to_ack_max"]),
        )
    cmd = ack + float(used["command_ms"]) / 1000
    stream = table(folder, "sim2")
    commands = stream[stream[:, 3] == 10]
    np.testing.assert_array_equal(commands[:, 4], h[:, 1])
    (idx,) = np.flatnonzero(commands[:, 86] == int(used["first_out_cycle"]))
    physical = h[idx]
    require(
        abs(1000 * (physical[1] - float(used["sim_s"])) - float(used["first_out_sim_ms"])) < 1e-6,
        "physical cycle",
    )
    require(int(selected[0]) == int(used["selected_bridge"]), "bridge")
    mark("arm_request_received", ack + float(used["received_ms"]) / 1000)
    mark("reset_target_exact_internal_time", None, "UNOBSERVED")
    mark("auto_hold_publish_exact_internal_time", None, "UNOBSERVED")
    mark("policy_target_solver_exact_internal_time", None, "UNOBSERVED")
    mark(
        "first_FK_above_10_at_sample",
        float(physical[0]),
        "RETROSPECTIVE_FK",
        sim_s=float(physical[1]),
        distance_mm=float(used["first_out_mm"]),
    )
    mark(
        "arm_command_cycle_end",
        cmd,
        sim_s=float(used["sim_s"]),
        distance_mm=float(used["at_command_mm"]),
    )
    for k in (
        "first_legal_send",
        "dual_rx",
        "dual_install",
        "dual_publish",
        "dual_solver",
        "dual_select",
        "dual_renew",
        "free_install",
    ):
        mark(k, None, "NOT_OBSERVED")
    # All paired data below is available at max(arrivals). Never assign a source time
    # to an arrival using a conversion between simulator and controller epochs.
    ee, obs = {}, {}
    pairs = []
    high = -math.inf
    for t, k, v in log:
        if not ack <= t < stop or k not in ("ee", "obs"):
            continue
        if k == "ee" and v[2] != 1:
            continue
        stamp = v[0]
        high = max(high, stamp)
        channel = ee if k == "ee" else obs
        require(stamp not in channel, "duplicate stamp")
        channel[stamp] = (t, v)
        if stamp in ee and stamp in obs:
            pairs.append((t, stamp, high))
    origin, start, _ = pairs[0]
    require(
        start == epoch
        and origin == next(float(v["wall_s"]) for v in clock if v["event"] == "pair_ready"),
        "origin",
    )
    first, _, _ = snapshot(d, h, origin)
    mount = mount_pose(a, obs[start][1]).as_state()
    raw = point(a, d.body("x5_base_link"))
    seed = HoldSeed(run, source, tuple(pose(a, first)), tuple(mount))
    # Exercise the verified numerical builder only. No ROS, historical receiver or driver.
    hold = np.repeat(
        np.r_[
            first[:3, 3],
            a.rotation_matrix_to_rot6d_rows(first[:3, :3]),
            a.WORKING_OPEN_M / a.MECHANICAL_TRAVEL_M,
        ][None],
        40,
        axis=0,
    )
    doc = a.document(
        hold, mode="M_ASSIST", base_poses=np.repeat(matrix(a, mount)[None], 41, axis=0)
    )
    free = a.document(hold, mode="M_FREE")
    require("base" not in free and "base" in doc and free["ee"] == doc["ee"], "base omission")
    require(len(doc["base"]["waypoints"]) == len(doc["ee"]["waypoints"]) == 41, "horizon")
    candidates = []
    proposals = []
    last = None
    for seq in range(19):
        # A controller-source event trigger, not a historical pause or an installed reference.
        t, stamp, frontier = next(p for p in pairs if p[1] >= start + seq * 0.350)
        te, ve = ee[stamp]
        to, vo = obs[stamp]
        i = int(np.searchsorted(h[:, 0], t, "right")) - 1
        require(i >= 0 and h[i, 0] >= ack, "FK before mode")
        prior = target if visible <= t else None
        req = seed.propose(
            sequence=seq,
            source_s=stamp,
            frontier_s=frontier,
            received_s=t,
            ee_s=te,
            obs_s=to,
            fk_s=float(h[i, 0]),
            measured=ve[1],
            prior=prior,
        )
        proposals.append(req)
        before = None if last is None else 1000 * (last + 0.4 - frontier)
        last = stamp
        candidates.append(
            dict(
                run=run,
                request=req["request_id"],
                sequence=seq,
                atom=seq * 7,
                wall_s=t,
                ack_ms=1000 * (t - ack),
                sim_sample_s=float(h[i, 1]),
                mpc_s=stamp,
                frontier_s=frontier,
                ee_arrival_age_ms=1000 * (t - te),
                obs_arrival_age_ms=1000 * (t - to),
                fk_arrival_age_ms=1000 * (t - h[i, 0]),
                projected_previous_remaining_ms=before,
                installed_margin_ms=None,
                after_precheck=t > cut,
                current_visible_reference_mm=mm(prior, ve[1]) if prior is not None else None,
                initial_fixed_window_mm=1000 * req["candidate_max_m"],
                initial_step_mm=0.0,
                target_change_mm=0.0,
                max_including_prior_mm=1000 * req["gate_max_m"],
                observed_motion_mm=mm(ve[1], ee[start][1][1]),
                mount_response_mm=mm(mount_pose(a, vo).as_state(), mount),
                physical_effect_of_proposal=None,
                dispatch="NONE",
                scope="A_PREFIX_ONLY",
            )
        )
        if seq in (0, 1):
            mark(
                "candidate" if not seq else "first_renewal_opportunity",
                t,
                "PROPOSAL_ONLY",
                stamp,
                distance_mm=candidates[-1]["initial_fixed_window_mm"],
                dim=14,
            )
    actual = records(PREV / "handoff" / (run + "-actual.csv"))
    over = next(v for v in actual if v["visible"] == "True" and float(v["error_mm"]) > 10)
    mark(
        "first_visible_EE_above_10",
        float(over["wall"]),
        stamp=float(over["controller_s"]),
        distance_mm=float(over["error_mm"]),
    )

    def within(r):
        return float(r["wall"]) >= cut - 1 and r["visible"] == "True"

    def rms(field):
        return math.sqrt(np.mean([float(v[field]) ** 2 for v in actual if within(v)]))

    ready = candidates[0]
    use = next(float(v["wall_s"]) for v in clock if v["event"] == "first_arm_use")
    valid = [
        (t, z)
        for t, z, _ in pairs
        if visible <= t <= min(use, float(over["wall"])) and mm(ee[z][1][1], target) <= 10
    ]
    # The historical fixed hold has no motion. The EE displacement below comes only from A.
    stats = dict(
        run=run,
        pair_ms=ready["ack_ms"],
        first_policy_visible_ms=1000 * (visible - ack),
        first_visible_in_10_pair_ms=1000 * (valid[0][0] - ack) if valid else None,
        pair_before_first_out=origin < float(physical[0]),
        first_fk_over_ms=1000 * (physical[0] - ack),
        first_visible_over_ms=float(over["ms"]),
        first_use_ms=1000 * (use - ack),
        command_end_ms=1000 * (cmd - ack),
        first_fk_out_sim_s=float(physical[1]),
        pair_controller_s=start,
        first_sim_sample_s=ready["sim_sample_s"],
        ee_obs_source_delta_s=0.0,
        source_age_native_s=None,
        ee_obs_rx_skew_ms=1000 * abs(ee[start][0] - obs[start][0]),
        fk_age_ms=ready["fk_arrival_age_ms"],
        mount_obs_fk_mm=mm(raw, mount),
        mount_angle_deg=math.degrees(angle(raw[3:], mount[3:])),
        first_window_mm=ready["initial_fixed_window_mm"],
        last_auto_hold_ms=1000 * (prev_t - ack),
        prior_to_reset_mm=mm(prev[1][0], target),
        reference_step_mm=0.0,
        first_renew_ms=candidates[1]["ack_ms"],
        renew_window_mm=candidates[1]["initial_fixed_window_mm"],
        min_projected_margin_ms=min(x["projected_previous_remaining_ms"] for x in candidates[1:]),
        first_renew_over_10=next(
            (v["sequence"] for v in candidates[1:] if v["max_including_prior_mm"] > 10), None
        ),
        last_second_samples=sum(map(within, actual)),
        actual_A_last_s_rms_mm=rms("error_mm"),
        actual_A_last_s_angle_rms_deg=rms("angle_deg"),
        actual_A_to_renew_motion_mm=candidates[1]["observed_motion_mm"],
        first_legal_send_ms=None,
        legal_status="NO_AUTHORIZED_WINDOW",
        install="NOT_SENT",
        selected_dual=None,
        task_effect=None,
    )
    return events, stats, candidates, proposals


def analyze():
    a = load()
    events, opportunities, windows, proposals = [], [], [], []
    used = {d["run"]: d for d in records(PREV / "review/consumption.csv")}
    clocks = records(ROOT / "boundary/clock.csv")
    for item in read(PREV / "handoff/summary.json"):
        run = item["run"]
        times, info, detail, requests = series(
            a, run, item["source"], used[run], [x for x in clocks if x["run"] == run]
        )
        events.extend(
            sorted(times, key=lambda e: e["wall_s"] if e["wall_s"] is not None else math.inf)
        )
        opportunities.append(info)
        windows.extend(detail)
        proposals.extend(requests)
    require(
        len({v["request_id"] for v in proposals}) == 76
        and all(v["decision"] == "DENY" for v in proposals),
        "proposal integrity",
    )
    return events, opportunities, windows, proposals


def export(folder, data):
    events, opportunities, windows, proposals = data
    rows(folder / "events.csv", events)
    rows(folder / "opportunity.csv", opportunities)
    rows(folder / "windows.csv", windows)
    write(folder / "proposals.json", proposals)


if __name__ == "__main__":
    from r12_registry import HOME, git, verify_inputs

    verify_inputs()
    require(not git("status", "--porcelain"), "dirty")
    write(
        HOME / "T_input.json",
        dict(
            commit=git("rev-parse", "HEAD"),
            protocol=sha(HOME / "contract.json"),
            static_proposals=True,
            real_dispatch=False,
            identity="frozen R6 W0-01..04",
        ),
    )
    export(HOME, analyze())
