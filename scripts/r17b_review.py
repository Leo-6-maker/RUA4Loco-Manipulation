"""Append-only R17B evidence packet from frozen R17 data and private experiments."""

import csv
import json
import math
import sys
from pathlib import Path

import numpy as np
from r7_common import WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r17_score import fk
from r17b_island import BASE, OLD, ROOT, validate
from r17b_physics import SCENE, NativeModel, score

from rua.harness.continuous import angle
from rua.harness.handoff_window import Evidence, Scope, bounded_step, common, successor

R16 = Path("../rua-sys0-r16/outputs/SYS0-R16/c01")
CONTROL = WS / "src/ctrl"
HISTORY = "R17.1_HISTORY"


def records(p):
    with p.open() as stream:
        return list(csv.DictReader(stream))


def baseline(dest, desktop):
    validate()
    gate = read(R16 / "baseline.json")
    required = ["trials.csv", "reset.csv", "feedback_matrix.csv", "gate_map.csv"]
    windows = desktop / "SYS0-R16"
    for f in required:
        require(sha(windows / "evidence" / f) == sha(R16 / f), f)
    archive = [
        windows / name
        for name in ("SYS0_R16.html", "SYS0_R16_HANDOFF.html", "evidence/verification/commits.txt")
    ]
    require(all(p.stat().st_size for p in archive), "desktop archive")
    trials = records(R16 / "trials.csv")
    require(len(trials) == 7 and all(t["attempted"] == "0" for t in trials), "old slots")
    write(
        dest / "baseline.json",
        dict(
            R16=git("-C", str(R16), "rev-parse", "HEAD"),
            R17=BASE,
            version=git("rev-parse", "HEAD"),
            prior_unstarted=7,
            P2A=gate["P2A"],
            P2B_P3B=records(R16 / "feedback_coverage.csv"),
            history={str(p): sha(p) for p in archive + [R16 / k for k in required]},
            carry_forward=False,
            remaining=0,
            ownership=ownership(),
        ),
    )
    cases = [
        ("G1", "No new native permission"),
        ("G2", "R17.1 G2 tripped, no reuse"),
        ("I1", "G incomplete, DIRECT endpoint rejected, INIT owner missing"),
        ("H1", "No qualified I1"),
        ("H2", "No H1"),
        ("CE1", "No H pair, clearance and drain missing"),
        ("V1", "No CE1"),
    ]
    stages = "launch predelivery_rejection dispatch receipt installation solver_target selection application effect stop_status clean_exit".split()
    rows(
        dest / "dependencies.csv",
        (
            dict(old=trial["reason"], slot=slot, reason=why, dependency=trial["requires"])
            for trial, (slot, why) in zip(trials, cases, strict=True)
        ),
    )
    rows(
        dest / "trials.csv",
        (
            dict(
                slot=slot,
                scope="R17B_NATIVE",
                request_id="NA",
                version=BASE,
                reason=why,
                planned="VERIFIED",
                provider_status="NOT_RUN",
                **dict.fromkeys(stages, "NOT_RUN"),
                budget_s=0,
                max_move_mm=0,
                retry_allowed=False,
                allowed_next=False,
                remaining_budget=0,
                evidence_refs="docs/protocols/SYS0_R17B.md",
            )
            for slot, why in cases
        ),
    )
    sources = [
        ("ac", "WBC", "JointTrajectory", "header + DDS", "100", "Guard.read"),
        ("bc", "WBC", "Float32MultiArray", "DDS no header", "100", "Guard.read"),
        ("arm", "sim", "JointState", "header", "100", "Trial.feedback"),
        ("odom", "sim", "Odometry", "header", "100", "Trial.feedback"),
        ("ee", "WBC", "MpcObservation", "controller time", "100", "Trial.feedback"),
        ("obs", "WBC", "MpcObservation", "controller time", "100", "Trial.feedback"),
        ("policy", "MPC", "MpcFlattenedController", "initial observation", "250", "Trial.feedback"),
    ]
    rows(
        dest / "feedback_sources.csv",
        (
            dict(
                channel=k,
                producer=p,
                message=m,
                source=t,
                physical_sample_step="UNKNOWN",
                read=r,
                limit_ms=limit,
                comparison=">",
                original_age="probe monotonic since callback",
                extra_age="publication lower bound and host age" if k in ("ac", "bc") else "NA",
                history="R16 feedback_timeline.csv / R17 studio/feedback_age.csv",
            )
            for k, p, m, t, limit, r in sources
        ),
    )
    rows(
        dest / "owner_map.csv",
        [
            dict(owner=o, role=k, observed=e, missing=h)
            for o, k, e, h in [
                (
                    "MRT_ROS_Interface",
                    "reset",
                    "async caller / private server_done",
                    "same generation external lease",
                ),
                (
                    "EETrajectoryManager",
                    "JSON binding",
                    "armed + timer + target",
                    "old-generation reject and drained queue",
                ),
                (
                    "MPC_ROS_Interface",
                    "pre-solver",
                    "full policy payload",
                    "owner-specific receipt",
                ),
                (
                    "WbcBridgeCore::Evaluate",
                    "two policy reads",
                    "bridge after evaluation on historical reset",
                    "unique selected ID to request",
                ),
                (
                    "RobotControl",
                    "actuation",
                    "applied arm command on history",
                    "retired sequence fence",
                ),
                ("Harness", "no native writer", "local veto", "no power to issue upstream lease"),
            ]
        ],
    )
    rows(
        dest / "gate_delta.csv",
        [
            dict(source="R16/gate_map.csv", metric=a, change="none", gap=b)
            for a, b in [
                (
                    "W1 / world / preflight / >10 mm",
                    "fixed observation vs previous endpoint and full path, unchanged",
                ),
                (
                    "F / B end / <=20 mm and <=0.05 rad",
                    "E003 pair only; G2 stopped; one valid start",
                ),
                (
                    "E / after C",
                    "activity, independent reverse clearance and no old-request revival unverified",
                ),
                ("pre-B INIT", "no lease"),
                ("post-B DIRECT", "all 15 start gaps fail"),
                ("native runtime", "zero starts by explicit scope"),
            ]
        ],
    )
    loaded = {}
    for g in ("G1", "G2"):
        folder = OLD / "c02" / g
        p = next((folder / "runs").iterdir())
        data = read(p / "loaded.json")
        for key, lib in read(folder / "libraries.json").items():
            if key in data and isinstance(data[key], dict):
                require(sha(Path(lib["exe"])) == data[key]["sha"], key)
        loaded[g] = dict(
            data=data,
            run=p.name,
            files={str(q): sha(q) for q in p.iterdir() if q.is_file()},
            launch=sha(folder / "launch.json"),
            maps=sha(folder / "libraries.json"),
        )
    extra = [
        CONTROL / "ocs2_ros2/mpc/ocs2_mpc/src/MRT_BASE.cpp",
        CONTROL / "ocs2_ros2/mpc/ocs2_mpc/include/ocs2_mpc/MRT_BASE.h",
        CONTROL / "go2_x5_ocs2/include/wbc_bridge/wbc_bridge_core.hpp",
        WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory.py",
        WS / "install/share/go2_x5_ocs2/launch/go2_x5_ros_mpc.launch.py",
    ]
    write(
        dest / "build_manifest.json",
        dict(
            prior=read(OLD / "verified/source_map.json"),
            extra={str(p): sha(p) for p in extra},
            loaded=loaded,
            original=BASE,
            revision=git("rev-parse", "HEAD"),
            changed=git("diff", "--name-status", BASE),
            prior_gate=sha(R16 / "gate_map.csv"),
            R16_build=sha(R16 / "build_manifest.json"),
            R17_seal=sha(OLD / "seal.json"),
        ),
    )


def software(dest):
    scope = Scope("fixture", "m1", "mono", "state0")
    facts = {k: Evidence(scope, 0, 100) for k in ("ee", "obs", "preflight", "reset", "owner")}
    facts["owner"] = Evidence(scope, 0, 40)
    facts["obs"] = Evidence(scope, 50, 95)
    points = [
        (0.0, 0.0, 0.01 * u**3 * (10 - 15 * u + 6 * u * u)) for u in (i / 50 for i in range(41))
    ]
    gap = max(x.at for x in facts.values())
    case = dict(
        scope="SYNTHETIC",
        ready=gap,
        deadline=80,
        owner_exclusive_end=40,
        observed=50,
        old_max_passes=gap < 80,
        interval=common(scope, facts, 51),
        expired_rejected=common(scope, facts, 51) is None,
        false_positive=successor("VERIFIED", "FAILED", False, True),
        same_frame=successor("VERIFIED", "VERIFIED", True, True),
        preview_z_mm=points[-1][2] * 1000,
        consumed_z_mm=points[10][2] * 1000,
        prototype=bounded_step(points, 10, points[10], (0, 0, 0.01), 0.001),
        issued=0,
    )
    require(
        case["expired_rejected"]
        and case["false_positive"] == "DENY"
        and case["same_frame"] == "STOP",
        "veto",
    )
    write(dest / "counterexamples.json", case)
    # No confirmed historical consumption index for the proposed increments.
    # Evaluate necessary geometry only, never grant a dispatch or claim an effect.
    results = []
    for record in records(OLD / "verified/geometry.csv"):
        d = [float(record[k]) / 1000 for k in ("dx_mm", "dy_mm", "dz_mm")]
        proposal = bounded_step([d], 0, [0.0, 0.0, 0.0], [0.0, 0.0, 0.010], 0.001)
        require("ENDPOINT" in proposal["reject"], "endpoint changed")
        results.append(
            dict(
                **record,
                proposal_only=proposal["target"],
                confirmed_progress="UNKNOWN",
                claims_effect=False,
                scope_note="shadow fixed hold as index zero",
            )
        )
    rows(dest / "geometry.csv", results)


def lookahead(dest):
    model = NativeModel(WS / SCENE)
    snapshots = []
    for name in ("reset2", "A0single2", "A0dual2"):
        p = read(OLD / ("c01/r17_mpc-" + name) / "policy.json")[0]
        x = np.array([v["value"] for v in p["state_trajectory"]])
        t = np.array(p["time_trajectory"]) - p["init_observation"]["time"]
        ref = p["plan_target_trajectories"]["state_trajectory"][0]["value"][:3]
        for dt in (0.01, 0.15, 0.30):
            require(t[0] <= dt <= t[-1], "horizon")
            s = np.array([np.interp(dt, t, col) for col in x.T])
            pose = fk(model, s)
            snapshots.append(
                dict(
                    case=name,
                    scope="R17_PRIVATE_POLICY",
                    lookahead_s=dt,
                    nominal_tcp=pose[:3],
                    mounting=s[:6].tolist(),
                    arm=s[6:].tolist(),
                    error_mm=1000 * math.dist(pose[:3], ref),
                    actual_use="UNKNOWN",
                    physical="NOT_RUN",
                )
            )
    rows(dest / "forward.csv", snapshots)


def windows(folder, dest):
    data = read(folder / "samples.json")
    policies = read(folder / "policy.json")
    ev = lines(folder / "events.jsonl")
    require(ev[-1]["rc"] == 0 and len(data) == len(policies) == 9, "solver accounting")
    evidence = []
    for seq, (sample, p) in enumerate(zip(data, policies, strict=True), 1):
        key = sample["key"]
        ts, states, u = sample["window"]
        target = p["plan_target_trajectories"]
        require(
            target["time_trajectory"] == ts
            and all(
                [row["value"] for row in target[k]] == arr
                for k, arr in (("state_trajectory", states), ("input_trajectory", u))
            ),
            "solver payload",
        )
        require(
            len(states) == len(ts)
            and all(np.diff(ts) > 0)
            and all(len(x) == sample["dim"] for x in states),
            "shape",
        )
        sha256 = sample["hash"]
        pub = next(
            i for i, e in enumerate(ev) if e["event"] == "target_seen" and e["digest"] == sha256
        )
        emit = next(e["ns"] for e in reversed(ev[:pub]) if e["event"] == "publish_begin")
        carried = next(e["ns"] for e in ev if e["event"] == "policy_seen" and e["digest"] == sha256)
        m = sample["measured"]
        q = next(
            (
                e
                for e in ev
                if e["event"] in ("submit", "synthetic_late")
                and e["key"] == ("old14" if key == "revived" else key)
            ),
            None,
        )
        issue = q["ns"] if q else None
        if q:
            rx = next(
                e["ns"]
                for e in ev
                if e["event"] == "receive" and e["ns"] >= issue and e["raw"] == q["sha"]
            )
            require(issue <= rx <= emit <= carried, "order")
        old = (
            data[seq - 2]["window"]
            if seq > 1 and key in ("rolling", "suffix14", "suffix7")
            else None
        )
        diffs = []
        turn = []
        if old:
            for t, x in zip(ts, states, strict=True):
                if old[0][0] <= t <= old[0][-1]:
                    prior = [np.interp(t, old[0], col) for col in np.array(old[1]).T[:7]]
                    diffs.append(1000 * math.dist(x[:3], prior[:3]))
                    turn.append(angle(x[3:7], prior[3:7]))
        d = [1000 * math.dist(x[:3], m[:3]) for x in states]
        evidence.append(
            dict(
                seq=seq,
                key=key,
                hash=sha256,
                scope="PRIVATE_SOLVER",
                width=sample["dim"],
                points=len(ts),
                origin=sample["origin"],
                trajectory_started=sample["armed"],
                ee_time=sample["ee"],
                observation_time=sample["obs"],
                head=ts[0],
                tail=ts[-1],
                solver_observation=sample["solver_time"],
                issue_ns=issue or "NA",
                receipt_ns=rx if issue else "NA",
                publish_ns=emit,
                policy_seen_ns=carried,
                receipt_ms=(rx - issue) / 1e6 if issue else "NA",
                submit_to_publish_ms=(emit - issue) / 1e6 if issue else "NA",
                publish_to_policy_ms=(carried - emit) / 1e6,
                overlap_samples=len(diffs),
                max_overlap_mm=max(diffs, default="NA"),
                max_overlap_rad=max(turn, default="NA"),
                changed=sum(v > 1e-8 for v in diffs),
                first_to_M_mm=d[0],
                first_jump_mm=1000 * math.dist(states[0][:3], states[1][:3])
                if len(ts) > 1
                else "NA",
                first_jump_rad=angle(states[0][3:7], states[1][3:7]) if len(ts) > 1 else "NA",
                max_to_M_mm=max(d),
                near_coincident_knots=sum(0 < v < 1e-12 for v in np.diff(ts)),
                solver_target="VERIFIED",
                selection="UNKNOWN",
                application="NOT_RUN",
                effect="NOT_RUN",
            )
        )
    require(
        evidence[1]["changed"] == 0
        and evidence[2]["max_overlap_mm"] > 1
        and evidence[3]["changed"] == 0,
        "suffix",
    )
    require(
        data[-3]["armed"]
        and data[-3]["dim"] == 7
        and data[-2]["dim"] == 14
        and not data[-1]["armed"],
        "late",
    )
    require(next(e for e in ev if e["event"] == "idle_control")["armed"] is False, "control")
    rows(dest / "window_timing.csv", evidence)
    old = next(e for e in ev if e["event"] == "synthetic_late")
    first = next(e for e in ev if e["event"] == "submit")
    require(old["sha"] == first["sha"], "same old payload")
    results = []
    for w in evidence:
        key = w["key"]
        explanation = "no MRT or actuators in private namespace"
        if key in ("disabled_late", "revived"):
            explanation = "revoked generation, never permit"
        results.append(
            dict(
                window=key,
                request_id={"rolling": "initial14", "revived": "old14"}.get(
                    key, key if w["issue_ns"] != "NA" else "NA"
                ),
                scope="PRIVATE_SOLVER",
                provider_status="UNKNOWN",
                dispatch="VERIFIED" if w["issue_ns"] != "NA" else "NOT_RUN",
                installation="VERIFIED",
                solver_target="VERIFIED",
                selection="UNKNOWN",
                application="NOT_RUN",
                effect="NOT_RUN",
                stop_status="UNKNOWN",
                evidence_refs=[str(folder / "samples.json"), w["hash"]],
                remaining_budget=0,
                retry_allowed=False,
                allowed_next=False,
                first_blocker=explanation,
            )
        )
    write(dest / "results.json", results)
    return evidence


def ledger(dest, group):
    private = ROOT / ("WX-" + group)
    f = ROOT / ("F-" + group)
    facts = windows(private, dest)
    raw = read(f / "summary.json")
    require(
        raw["injected_exit"] == 11
        and len(raw["local_interlock_ns"]) == 1
        and raw["command_sends"] == 0,
        "stop",
    )
    rows(
        dest / "feedback_age.csv",
        (dict(r, scope=HISTORY) for r in records(OLD / "studio/feedback_age.csv")),
    )
    rows(
        dest / "cache.csv",
        (
            dict(
                path=str(p.relative_to(private)),
                sha256=sha(p),
                loaded=str(p.resolve()) in (private / "loaded.txt").read_text(),
            )
            for p in sorted((private / "cache").rglob("*.so"))
        ),
    )
    for source, name in [
        (R16, "feedback_coverage.csv"),
        (R16, "feedback_matrix.csv"),
        (R16, "feedback_timeline.csv"),
        (OLD / "verified", "solver_timing.csv"),
        (OLD / "verified", "nominal.csv"),
    ]:
        rows(dest / name, records(source / name))
    rows(
        dest / "worker_age.csv", ({**r, "scope": "synthetic"} for r in read(f / "guard-True.json"))
    )
    rows(
        dest / "timing_precheck.csv",
        (
            dict(**r, lease="UNKNOWN", common_interval="UNKNOWN", issue="NOT_RUN")
            for r in records(OLD / "verified/startup_windows.csv")
        ),
    )
    physical = records(dest / "physics.csv")
    with (dest / "handoff_events.jsonl").open("x") as output:

        def log(record):
            output.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")

        for e in lines(OLD / "verified/native_events.jsonl"):
            log(dict(**{**e, "scope": "HISTORY_" + e["scope"]}, new_native=False))
        for r in physical:
            for key in ("stop_request", "last_arm_apply", "hold_observed"):
                log(
                    dict(
                        run_id=r["run"],
                        scope=HISTORY,
                        event=key,
                        mono_s=float(r[key]),
                        source="physics.csv",
                        new_native=False,
                    )
                )
        seq = 0
        request_id = "NA"
        mode = 0
        enabled = None
        version = 0
        cycle = private.name
        for i, e in enumerate(lines(private / "events.jsonl")):
            event = e["event"]
            if event == "inputs_visible":
                if enabled != e["enabled"]:
                    mode += 1
                    if not e["enabled"]:
                        request_id = "NA"
                enabled = e["enabled"]
                version += 1
            if event in ("submit", "synthetic_late"):
                request_id = e["key"]
            if event == "publish_begin":
                seq += 1
            held = not enabled and event in (
                "publish_begin",
                "publish_end",
                "target_seen",
                "policy_seen",
                "tick",
                "carry",
                "verified_target",
            )
            log(
                dict(
                    e,
                    scope="PRIVATE_SOLVER",
                    run_id=cycle,
                    boot_epoch=cycle,
                    mode_epoch=mode,
                    request_id="NA" if held else request_id,
                    last_json=request_id,
                    window_seq=seq,
                    state_version=version,
                    owner="private manager",
                    remote_identity="UNKNOWN",
                    clock="monotonic_ns",
                    line=i + 1,
                    new_native=False,
                )
            )
    for slot in ("G1", "G2"):
        evidence = records(dest / (slot + "_applications.csv"))
        require(all(row["stamp_chain"] == "True" for row in evidence), "stamp order")
    write(
        dest / "qualification.json",
        dict(
            native_count=0,
            new_native_submissions=0,
            solver_matches=len(facts),
            activated_old=True,
            arm_scope="history only",
            physical=physical,
            private=raw,
            remaining_requests=0,
            ownership=ownership(),
        ),
    )


def main():
    group, desktop = sys.argv[1:]
    require(group in ("dev", "check"), "scope")
    dest = ROOT / ("verified-" + group)
    dest.mkdir()
    baseline(dest, Path(desktop))
    lookahead(dest)
    software(dest)
    score(dest)
    ledger(dest, group)
    print("complete", dest)


if __name__ == "__main__":
    main()
