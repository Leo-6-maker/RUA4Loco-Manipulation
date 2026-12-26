"""Read-only h01 qualification summary and Windows event archive. No launch path."""

import sys
import tempfile
from pathlib import Path

from r7_common import R6, lines, read, require, rows, sha, write
from r7_exit import ownership
from r8_trace import decode
from r10_campaign import OLD, index
from r11_handoff import mm
from r12_boundary import PREV, ROOT
from r12_life import assess
from r12_opportunity import analyze, export
from r12_registry import HOME, NATIVE, PHASE, PLAN, regression
from r12_review import card, records, verify


def coverage():
    require(not ownership()["processes"], "resource busy")
    diagnostics = []
    for k in PHASE:
        d = HOME / k
        require(index(d) == read(HOME / (k + ".seal")), "diagnostic changed")
        reserve = read(d / "reservation.json")
        base = dict(
            slot=k,
            revision=reserve["commit"],
            phase_ms=PHASE[k],
            manifest=reserve["manifest"],
            contract=reserve["contract"],
            source=reserve["obs"],
            node=reserve["node"],
            lifecycle=reserve["life"],
        )
        if k == "L1":
            require(
                not (d / "launch.log").exists()
                and "Permission denied" in (d / "island.log").read_text(),
                "pre-node",
            )
            diagnostics.append(
                dict(
                    **base,
                    status="TECHNICAL_INTERRUPTION",
                    entry="main",
                    node_started=False,
                    reason="DEV_NULL_SETUP",
                )
            )
            continue
        result = assess(d)
        require(result == read(d / "result.json") and decode(d) == read(d / "ctf.json"), "trace")
        ctf = read(d / "ctf.json")
        trigger = result["trigger_ns"]
        logs = read(d / "lifetime.json")
        (removed,) = [
            (e["ns"] - trigger) * 1e-6
            for e in logs
            if e["name"] == "remove_node" and e["kind"] == "return"
        ]
        result.update(base)
        diagnostics.append(
            dict(
                **result,
                entry="receiver_lifecycle.run",
                node_started=True,
                signal_delivery_exact_ms=None,
                signal_delivery_bound_ms=result["stop_bounds_ms"],
                removed_ms=removed,
                signal_count=1,
                locks_free_on_review=True,
                parameter_events=ctf["rmw_publish"].get("/parameter_events", 0),
                rosout=ctf["rmw_publish"].get("/rosout", 0),
                non_rcl=ctf["rmw_publish"].get("NON_RCL", 0),
                control_endpoint=False,
                reason="ENABLED_SEGMENT_ONLY",
            )
        )
    return diagnostics


def panel(archive, stats, windows):
    run = stats["run"]
    (d,) = R6.glob("runs/*" + run)
    log = lines(d / "ros.jsonl")
    ack = next(t for t, k, v in log if k == "mode" and v == "WBC")
    t, (_, (target,)) = next((t, v) for t, k, v in log if k == "policy_window" and t > ack)

    def latest(k):
        return next((w, v) for w, j, v in reversed(log) if j == k and ack <= w <= t)

    e, ee = latest("ee")
    o, obs = latest("obs")
    require(ee[0] == obs[0] and ee[2] == 1, "pair at policy receipt")
    vals = records(PREV / "handoff" / (run + "-actual.csv"))
    first = next(v for w, k, v in log if w >= ack and k == "ee" and v[2] == 1)
    pos = [(w, v) for w, k, v in log if k == "ee" and v[2] == 1 and t < w <= ack + 0.39]
    data = [
        [
            1000 * (t - ack),
            mm(ee[1], target),
            mm(ee[1], first[1]),
            10.0,
            "首次看见策略 · 使用已到状态",
        ]
    ]
    for w, v in pos:
        data.append([1000 * (w - ack), mm(v[1], target), mm(v[1], first[1]), 10.0, "A · EE 实测"])
    markers = [
        ("first_use_ms", "首次采用"),
        ("first_visible_over_ms", "首次可见超限"),
        ("first_renew_ms", "续装检查"),
    ]
    for key, label in markers:
        ms = float(stats[key])
        row = next(v for v in data if v[0] >= ms - 1e-7)
        row[-1] += f" · {label} {ms:.2f} ms"
    require(len(vals) >= len(data), "source count")
    archive["H · " + run] = card(
        "首次采用与首个续装时机 · " + run,
        "A 实录。事件标在其后首个 EE 样本，具体时刻见行末。无合法窗口，未安装首包或切换 14→7。",
        "确认后 ms",
        ["A 误差 mm", "A 移动 mm", "边界 mm"],
        data,
        True,
    )
    renew = [
        [
            float(r["ack_ms"]),
            float(r["initial_fixed_window_mm"]),
            float(r["observed_motion_mm"]),
            10.0,
            ("固定初态提案" if r["sequence"] == "0" else "续装检查 " + r["sequence"]) + " · 未派发",
        ]
        for r in windows
        if r["run"] == run
    ]
    archive["R · " + run] = card(
        "固定目标与 A 实测 · " + run,
        "初装与 18 次续装机会。仅作对照，不能推断 B 的运动或 TTL 实绩。没有 14→7 安装回执。",
        "确认后 ms",
        ["候选距离 mm", "A 移动 mm", "边界 mm"],
        renew,
        True,
    )
    return dict(
        run=run,
        controller_s=ee[0],
        visible_wall_s=t,
        ack_ms=1000 * (t - ack),
        last_ee_age_ms=1000 * (t - e),
        last_obs_age_ms=1000 * (t - o),
        error_at_latest_ee_mm=mm(ee[1], target),
        movement_at_latest_ee_mm=mm(ee[1], first[1]),
        qualified=False,
        reason="STANDING_NOT_ADMITTED",
    )


def release(out):
    require(
        sha(HOME / "plan.md") == PLAN and read(HOME / "manifest.json")["plan"] == PLAN, "authority"
    )
    source = read(OLD / "X1/gate_decision.json")["candidate_sources"]
    require(all(sha(Path(p)) == v for p, v in source.items()), "re-evaluate installed exit paths")
    cases = coverage()
    archive = read(ROOT / "review/review.json")
    identity = sha(HOME / "manifest.json")
    for r in cases[1:]:
        d = HOME / r["slot"]
        tx = lines(d / "source.jsonl")
        rx = lines(d / "listener.jsonl")
        values = [
            (e["ns"], i, e["topic"])
            for i, stream in enumerate((tx, rx))
            for e in stream
            if e["kind"] in ("PUBLISH", "CALLBACK")
        ]
        counts = [0, 0, 0]
        data = []
        for t, side, topic in sorted(values):
            if side:
                counts[1 + int(topic.endswith("observation"))] += 1
            elif topic.endswith("ee_state"):
                counts[0] += 1
            else:
                continue
            ms = (t - r["trigger_ns"]) * 1e-6
            data.append(
                [
                    round(ms, 4),
                    *counts,
                    ("回调 " if side else "发出 ")
                    + topic.split("/")[-1]
                    + (" · 触发后" if ms >= 0 else ""),
                ]
            )
        require(
            counts == [300, r["ee_state_callbacks"], r["observation_callbacks"]],
            "playback coverage",
        )
        archive["L · " + r["slot"]] = card(
            "双路订阅退出 · " + r["slot"],
            "累计计数，按事件排列。0 ms 为主管触发。未计入退出后的回调，未测得精确信号处理时刻。",
            "相对触发 ms",
            ["EE 已发", "EE 回调", "观测回调"],
            data,
        )
    windows = records(HOME / "windows.csv")
    stats = records(HOME / "opportunity.csv")
    rows(out / "visible_pair.csv", [panel(archive, s, windows) for s in stats])
    rows(out / "exit_coverage.csv", cases)
    rows(
        out / "trials.csv",
        [
            dict(
                slot=r["slot"],
                revision=r["revision"],
                occupied=1,
                group="isolated",
                started=r["node_started"],
                manifest=identity,
                status=r["status"],
                reason=r["reason"],
                evidence=r["slot"] + ".seal",
            )
            for r in cases
        ]
        + [
            dict(
                slot=k,
                occupied=0,
                group="native",
                started=False,
                manifest=identity,
                status="NOT_RUN",
                reason=(
                    "EXIT_PATH"
                    if k.startswith("X")
                    else "X_NOT_QUALIFIED"
                    if k.startswith("Q")
                    else "X_AND_PAUSE_INTERFACE"
                    if k == "I"
                    else "I_MISSING"
                    if k == "B0"
                    else "B0_MISSING"
                    if k.startswith("AB")
                    else "NO_MOTION_QUALIFICATION"
                ),
            )
            for k in NATIVE
        ],
    )
    proposals = read(HOME / "proposals.json")
    rows(
        out / "dispatch.csv",
        [
            dict(
                episode=p["episode"],
                request_id=p["request_id"],
                sequence=p["sequence"],
                scope=p["scope"],
                decision=p["decision"],
                reason="|".join(p["reasons"]),
                authority="NONE",
                calls=0,
                actual_boundary=False,
                native_effect=None,
            )
            for p in proposals
        ]
        + [
            dict(
                episode=k,
                scope="NATIVE_MACRO",
                decision="NOT_RUN",
                authority="NONE",
                reason="X_NOT_QUALIFIED",
                calls=0,
                actual_boundary=False,
                actual_receipts=None,
                native_effect=None,
            )
            for k in ("Q0-D", "Q0-A")
        ],
    )
    write(
        out / "gate_decision.json",
        dict(
            ROOT_CAUSE="UNKNOWN",
            PATH_EVIDENCE="INSUFFICIENT",
            ONLINE_GATE="BLOCKED",
            incident="a995d665 SAFETY_STOP",
            same_candidates=len(source),
            independent_exit="ENABLED_WBC_SEGMENT_ONLY",
            missing=[
                "No supported managed entry in installed launch",
                "HOLD EE activates a control publication",
                "No proof of clean stop and pending-request disposition in full activity",
            ],
            selected_dual="UNOBSERVED",
            early_dual="NO_WRITE_AUTHORITY",
            pause="NO_SUPPORTED_INTERFACE",
            X="NOT_RUN",
            Q="X_NOT_QUALIFIED",
            T_required_for_Q=False,
            new_native_launches=0,
            active_callbacks=sum(r.get("callbacks", 0) for r in cases),
            paired_native_effect=None,
            objects_authorized=False,
        ),
    )
    write(out / "studio.json", archive)
    print(len(archive), "cards", sum(len(v["data"]) for v in archive.values()), "positions")


def transitions(out):
    """Check if the enabled-only diagnosis includes the actual post-HOLD traffic."""
    from collections import defaultdict

    summary, detail = [], []
    for row in records(ROOT / "review/macro_exit.csv"):
        run = row["run"]
        (folder,) = R6.glob("runs/*" + run)
        require(
            sha(folder / "hashes.json") == row["source"]
            and sha(folder / "ros.jsonl") == read(folder / "hashes.json")["ros.jsonl"],
            "mode trace",
        )
        log = lines(folder / "ros.jsonl")
        ack, hold = [t for t, k, v in log if k == "mode" and v in ("WBC", "HOLD")]
        seen = defaultdict(list)
        for t, k, v in log:
            if k == "ee":
                seen[v[0]].append((t, v[1], v[2]))
            if k != "target_window" or ack <= t <= hold:
                continue
            (stamp,), (target,) = v
            hits = [
                wall
                for wall, pose, mode in seen[stamp]
                if mode == 0 and wall <= t and pose == target
            ]
            detail.append(
                dict(
                    run=run,
                    phase="PRE_WBC" if t < ack else "POST_HOLD",
                    probe_target_s=t,
                    controller_s=stamp,
                    dim=len(target),
                    exact_preceding_disabled_matches=len(hits),
                    ee_rx_s=hits[0] if len(hits) == 1 else None,
                    relative_ms=1000 * (t - (ack if t < ack else hold)),
                )
            )
        for name in ("PRE_WBC", "POST_HOLD"):
            segment = [r for r in detail if r["run"] == run and r["phase"] == name]
            summary.append(
                dict(
                    run=run,
                    phase=name,
                    leaf_exit=int(row["ee_trajectory_node"]),
                    disabled_ee=sum(
                        k == "ee" and v[2] == 0 and (t < ack if name == "PRE_WBC" else t > hold)
                        for t, k, v in log
                    ),
                    windows=len(segment),
                    matched=sum(r["exact_preceding_disabled_matches"] == 1 for r in segment),
                    nearest_transition_ms=min(abs(r["relative_ms"]) for r in segment),
                    last_matches=segment[-1]["exact_preceding_disabled_matches"],
                    actual_publisher_id=None,
                )
            )
    rows(out / "mode_coverage.csv", summary)
    rows(out / "hold_targets.csv", detail)


def check():
    verify()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        rows(folder / "parser_recheck.csv", regression())
        export(folder, analyze())
        release(folder)
        transitions(folder)
        for k, v in index(folder).items():
            require(sha(HOME / k) == v, k)
    if (HOME / "seal.json").exists():
        require(
            {k: v for k, v in index(HOME).items() if k != "seal.json"} == read(HOME / "seal.json"),
            "h01 seal",
        )
    print("Verified h01 and original failures. No ROS or native run invoked by verification.")


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        check()
    elif sys.argv[1:] == ["build"]:
        release(HOME)
        transitions(HOME)
    else:
        raise SystemExit("expected build or verify")
