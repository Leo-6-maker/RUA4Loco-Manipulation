"""Evaluate counterfactual windows on four prefixes, without a command backend."""

import math
from dataclasses import asdict, replace

import numpy as np
from r7_common import rows
from r10_campaign import R6, read, require
from r10_pure import load, matrix, packet, paired
from r10_read import prefix

from rua.backends.telemetry import Replay
from rua.harness.evidence import Journal, Request, canonical
from rua.harness.runtime import Runtime


def shadow_path(a, measured, previous, goal):
    """Historical translation filter with fixed measured orientation, no inferred object or stage."""
    actual = matrix(a, measured)
    ref = matrix(a, previous)
    p = actual[:3, 3].copy()
    v = np.zeros(3)
    z = np.zeros(3)
    raw = np.zeros((40, 10))
    for k in range(40):
        raw[k, :3] = p
        raw[k, 3:9] = a.rotation_matrix_to_rot6d_rows(actual[:3, :3])
        raw[k, 9] = 1.0
        command = a.bounded_velocity(np.asarray(goal[:3]) - p, a.TRANSLATION_SPEED)
        p, v, z = a.advance_filters(p, v, z, command, a.TRANSLATION_TAU)
    return a.FiftyMsProgram(raw, actual, ref, np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0]))


def refuse(api, event, request, distances):
    journal = Journal(":memory:")
    try:
        probe = replace(event, state=dict(event.state, capability="BLOCKED", offsets_m=distances))
        result = Runtime.execute_evidenced(journal, request, api, probe)
        require(
            result.dispatch == "NONE" and not api.calls and api.publishers == api.native_steps == 0,
            "read-only",
        )
        return asdict(result)
    finally:
        journal.db.close()


def one(a, folder):
    run = read(folder / "native.json")["run"]
    src = R6 / "runs" / run
    with (src / "ros.jsonl").open() as stream, (src / "hand.map").open("rb") as h:
        api = Replay(stream, run)
        require(api.poll(lambda row: row[1] == "precheck"), "missing prefix")
        x = api.prefix
        t, pre, n = x.trigger
        require(not x.halted and t - x.b_start >= 4 and pre["sim"][6] == 0 and x.states, "guard")
        item = x.states[-1]
        ev = x.observation(item, prefix.sample(h, item))
        require(
            ev.state["mode"] == "WBC"
            and ev.state["standing"]
            and ev.state["tcp"] == pre["actual"]
            and ev.received <= t
            and x.latest["policy"][0] <= t,
            "causality",
        )
        current = prefix.preview(pre, a.planner)
        r, m, goal = current["R"], current["M"], current["D"]
        p = shadow_path(a, m, r, goal)
        epoch = pre["controller"]
        doc = packet(a, p.preview(0), epoch)
        bindings = paired(a, doc, m, epoch)
        data = {}
        req = Request(
            run,
            "reach-Z",
            "status",
            "reach",
            dict(axis="world_z", meters=0.01),
            str(ev.sequence),
            t + 1.0,
        )
        original = refuse(api, ev, req, current["offsets_m"])
        for mode, b in bindings.items():
            distances = [math.dist(r[:3], m[:3]), *b["distance_m"]]
            result = refuse(api, ev, replace(req, request="shadow-" + mode), distances)
            data[mode] = dict(bound=b, result=result, prior_gap_m=distances[0])
    # Compare against sealed decisions only after generating all proposals.
    prior = read(folder / "api/refusal.json")["result"]
    require(
        read(folder / "api/path.json") == current
        and prior["reason"] == original["reason"]
        and prior["dispatch"] == original["dispatch"]
        and prior["evidence_refs"] == original["evidence_refs"],
        run,
    )
    return dict(
        run=run,
        cutoff_row=n,
        cutoff_mono=t,
        source="R6_REAL_PREFIX_OFFLINE_PROPOSAL",
        reference_evidence="last single solver policy target at precheck; selected ID unknown",
        measured=asdict(ev),
        policy_received=x.latest["policy"][0],
        policy_age_s=pre["age"]["policy"],
        sim_s=ev.sim_s,
        controller_s=epoch,
        request=asdict(req),
        original_c2=original,
        original_samples=current["full_samples"],
        previous=r,
        actual=m,
        goal=goal,
        rotation_rad=current["rotation_rad"],
        c2_offsets_m=current["offsets_m"],
        desired=p.desired_path.tolist(),
        installed_candidate=p.reference_path.tolist(),
        wire_candidate=doc,
        projections=data,
        accepted=None,
        actual_after=None,
        selected_id=None,
        object_pose=None,
        tracking_rms=None,
        assumptions="Zero initial filter state, measured attitude, no BASE channel. Hand column unused. Offline source equals query clock, no live TTL or ACK evidence.",
        original_gate="REFERENCE_CONTINUOUS / CURRENT_GATE_FAIL"
        if bindings["legacy"]["first_jump_mm"] < 0.01 and bindings["legacy"]["max_mm"] > 10
        else "CHECK",
    )


def compare(out):
    a = load()
    summary = []
    with (out / "proposals.jsonl").open("x") as f:
        for folder in sorted(R6.glob("slots/W0-0[1234]")):
            item = one(a, folder)
            f.write(canonical(item) + "\n")
            for name, view in item["projections"].items():
                b = view["bound"]
                summary.append(
                    dict(
                        slot=folder.name,
                        run=item["run"],
                        binding=name,
                        mode=item["measured"]["state"]["mode"],
                        cutoff_row=item["cutoff_row"],
                        source_age_ms=(item["cutoff_mono"] - item["measured"]["received"]) * 1000,
                        policy_age_ms=item["policy_age_s"] * 1000,
                        sim_s=item["sim_s"],
                        controller_s=item["controller_s"],
                        gap_mm=1000 * view["prior_gap_m"],
                        rotation_deg=math.degrees(item["rotation_rad"]),
                        c2_effective_50ms_mm=item["c2_offsets_m"][2] * 1000,
                        c2_samples=item["original_samples"],
                        first_jump_mm=b["first_jump_mm"],
                        max_jump_mm=b["max_jump_mm"],
                        first_breach_ms=b["first_out_s"] * 1000,
                        max_mm=b["max_mm"],
                        first_rotation_deg=math.degrees(b["first_angle_rad"]),
                        max_rotation_deg=math.degrees(b["max_angle_rad"]),
                        reason=view["result"]["reason"],
                        dispatch=view["result"]["dispatch"],
                        accepted="UNKNOWN",
                        object="MISSING",
                        angle_permit="UNKNOWN",
                        cancel="UNQUALIFIED",
                        continuous_clearance="UNPROVEN",
                        tracking_rms="NA",
                        physical_effect="NA",
                    )
                )
    require(
        len(summary) == 8 and all(r["reason"] == "REFERENCE_OUT_OF_BOUNDS" for r in summary),
        "compare",
    )
    rows(out / "comparison.csv", summary)
    return f"4 sealed C2 denials, {sum(r['c2_samples'] for r in summary[::2])} original samples. 8 shadow denials. No motion."
