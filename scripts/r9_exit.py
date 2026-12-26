"""Limit shutdown claims to the observed level. No live process interaction."""

import subprocess

from r7_common import lines, rows
from r9_audit import folder
from r9_campaign import MANAGER, PREVIOUS, ROOT, ROS, WS, read, require, save, sha, stage

TOPICS = [
    "observation",
    "ee_state",
    "marker_target",
    "goal",
    "base_goal",
    "base_goal_clear",
    "start_trajectory",
    "trajectory_json",
]
TYPES = [
    "MpcObservation",
    "MpcObservation",
    "MpcTargetTrajectories",
    "PoseStamped",
    "PoseStamped",
    "Empty",
    "Empty",
    "String",
]


def signature(log):
    return all(
        x in log
        for x in [
            "ee_trajectory_node.py",
            "line 333, in main",
            "line 478, in _take_subscription",
            "take_message(sub.msg_type, sub.raw)",
            "RuntimeError: Unable to convert call argument '0' to Python object",
        ]
    )


def history(out):
    coverage = []
    for v in read(PREVIOUS / "A0/exits.json"):
        d = folder(v["slot"])
        log = (d / "wbc.log").read_text()
        ev = lines(d / "ros.jsonl")
        leaf = v["processes"]["ee_trajectory_node"]
        launch = next(d.glob("logs/20*/launch.log")).read_text()
        require(
            launch.count("sending signal 'SIGINT' to process[ee_trajectory_node") == 1,
            "forwarding count",
        )
        require(signature(log) == (leaf["exit"] == 1), "signature")
        if signature(log):
            save(out / "original-stderr.txt", log[log.index("Traceback") :])
            require(
                (out / "original-stderr.txt").read_bytes()
                == (PREVIOUS / "X0a/traceback.txt").read_bytes(),
                "original stack",
            )
        stamps = {
            k: max(t for t, q, _ in ev if q == k)
            for k in ("ee", "obs", "mode", "policy", "target", "bc", "ac", "exit", "key")
        }
        save(
            out / (v["slot"] + ".json"),
            dict(
                raw=v,
                last_observer_mono=stamps,
                manager_last_take="UNKNOWN",
                sender="consistent with Trial.close, OS identity unknown",
                flush="UNKNOWN",
                context="UNKNOWN",
            ),
        )
        coverage.append(
            dict(
                slot=v["slot"],
                subject="original graph",
                types="8 candidates",
                test_publishers="NA",
                sent="UNKNOWN",
                rmw_takes="UNKNOWN",
                callbacks="UNKNOWN",
                pending="UNKNOWN",
                trigger="launch SIGINT",
                last_observer_ee_to_launch_ms=(v["receipt_signals"][0] - stamps["ee"]) * 1e3,
                last_callback_to_shutdown_ms="UNKNOWN",
                parent=v["aggregate"]["launcher"],
                leaf=leaf["exit"],
                matched="SOURCE" if signature(log) else "NO",
            )
        )
    for n in range(1, 5):
        run = PREVIOUS / f"D-{n}"
        item = read(run / "account.json")
        counts = read(PREVIOUS / f"X0/D-{n}.json")
        require(
            counts["discard_zero"] and not any(t != "NON_RCL" for t in counts["rmw_take"]),
            "unexpected payload",
        )
        coverage.append(
            dict(
                slot=f"R8-D{n}",
                subject=["empty", "empty-node", "original solo", "original launch-only"][n - 1],
                types="none" if n < 3 else "8 candidates",
                test_publishers=0,
                sent=0,
                rmw_takes=0,
                callbacks="no application sample",
                pending="UNKNOWN",
                trigger=item["closure"]["signals"] or "natural",
                last_callback_to_shutdown_ms="NA",
                parent=item["closure"]["code"],
                leaf=item["leaf"],
                matched="NO",
                non_application_take=counts["rmw_take"].get("NON_RCL", 0),
            )
        )
    rows(out / "previous.csv", coverage)
    topics = read(PREVIOUS / "X0/D-4.json")["subscriptions"]
    rows(
        out / "candidates.csv",
        [
            dict(topic=t, role=k, type=name, failed_identity="UNKNOWN")
            for t, k, name in zip(topics, TOPICS, TYPES, strict=True)
        ],
    )
    files = [
        MANAGER,
        ROS / "executors.py",
        ROS / "task.py",
        ROS / "__init__.py",
        *ROS.glob("_rclpy*.so"),
        WS / "install/share/go2_x5_planning/README.md",
        WS / "install/share/go2_x5_ocs2/README.md",
        *sorted((WS / "install/lib").glob("libocs2_msgs*.so")),
    ]
    save(out / "installed.json", {str(p): sha(p) for p in files})
    save(
        out / "packages.txt",
        subprocess.check_output(
            [
                "dpkg-query",
                "-W",
                "python3.12",
                "ros-jazzy-rclpy",
                "ros-jazzy-launch",
                "ros-jazzy-launch-ros",
                "ros-jazzy-rmw-fastrtps-cpp",
                "ros-jazzy-tracetools",
            ],
            text=True,
        ),
    )
    require(sha(out / "packages.txt") == sha(PREVIOUS / "X0a/packages.txt"), "version drift")


def decision(*, corrected=False, distinct=False, matched=False, shared=True, common=False):
    path = "INSUFFICIENT"
    if matched and not shared:
        if corrected:
            path = "CORRECTED_CALLER"
        elif distinct:
            path = "SUPPORTED_ALTERNATIVE"
    eligible = common and path != "INSUFFICIENT"
    return dict(
        ROOT_CAUSE="CONFIRMED" if corrected and matched else "UNKNOWN",
        PATH_EVIDENCE=path,
        ONLINE_GATE="ELIGIBLE_FOR_X2" if eligible else "BLOCKED",
    )


if __name__ == "__main__":
    with stage("X0", ["A0"], sha(ROOT / "M0/contract.json")) as (out, res):
        history(out)
        res.append(
            "Required trajectory node, take_message conversion. R8 measured no application take. Unknown topic."
        )
