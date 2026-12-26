"""Build or verify the R17 evidence ledger without creating any control processes."""

import sys
from pathlib import Path

import numpy as np
from r7_common import WS, git, lines, read, require, rows, sha, write
from r7_exit import ownership
from r10_campaign import index
from r13_registry import frozen_installation
from r14_score import runpath
from r15_batch import FIXED
from r16_baseline import records
from r17_batch import BASE, FIRST, OUT
from r17_island import MPC, TASK, URDF
from r17_score import TAGS

from rua.evaluation.r1 import restarts

ROOT = OUT.parent
RESULT = ROOT / "verified"


def inspect():
    files = {}
    ctrl = WS / "src/ctrl"
    oc = ctrl / "ocs2_ros2"
    ri = oc / "robotics/ocs2_ros_interfaces/src"
    mobile = oc / "basic examples/ocs2_mobile_manipulator"
    src = ctrl / "go2_x5_ocs2"
    legacy = next(
        Path("/mnt/d/Users/NUS-courses/agentic_robotics").glob(
            "go2-arx5-*/scripts/pi0294/native_receiver.py"
        )
    )
    for path, ref in [
        (src / "src/go2_x5_ocs2_node.cpp", "257-290"),
        (src / "src/WbcBridgeCore.cpp", "90-110,174-189"),
        (src / "include/wbc_bridge/ee_observation_publisher.hpp", "24-50"),
        (ri / "mrt/MRT_ROS_Interface.cpp", "56-73"),
        (ri / "mpc/MPC_ROS_Interface.cpp", "52-75,221-223,231-255"),
        (ri / "synchronized_module/RosReferenceManager.cpp", "59-68"),
        (oc / "core/ocs2_oc/include/ocs2_oc/synchronized_module/ReferenceManager.h", "55-59"),
        (oc / "core/ocs2_oc/src/synchronized_module/ReferenceManager.cpp", "38-41"),
        (mobile / "src/MobileManipulatorInterface.cpp", "239-269"),
        (mobile / "include/ocs2_mobile_manipulator/cost/FloatingBaseTrackingCost.h", "38-89"),
        (
            WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory_node.py",
            "38-47,93-141,286-317",
        ),
        (legacy, "57-97"),
        (TASK, "27,132,297-318"),
        (URDF, "installed"),
        (MPC, "installed"),
        (Path("/opt/ros/jazzy/lib/python3.12/site-packages/rclpy/executors.py"), "475-491"),
    ]:
        files[str(path)] = dict(lines=ref, hash=sha(path))
    return files


def guards():
    require(
        not git(
            "diff",
            BASE,
            "--",
            *FIXED,
            "scripts/r16*.py",
            "scripts/r14_score.py",
            "src/rua/harness/continuous.py",
        ),
        "frozen",
    )
    frozen_installation()
    for f in [FIRST / "G1", OUT / "G1", OUT / "G2"]:
        require(
            index(f) == read(f.parent / (f.name + ".seal"))
            and not read(f / "after.json")["processes"],
            "sealed trial",
        )
    require(
        not read(FIRST / "G1/verdict.json")["qualified"]
        and read(OUT / "G1/verdict.json")["qualified"]
        and not read(OUT / "G2/verdict.json")["qualified"],
        "run outcome",
    )
    for k in ["G1", "G2"]:
        p = runpath(OUT / k)
        require(
            sha(MPC) == read(p / "loaded.json")["mobile_manipulator_mpc_node"]["sha"]
            and str(TASK) in (p / "wbc.log").read_text()
            and sha(TASK) == sha(WS / "install/share/go2_x5_ocs2/config/task_floating.info"),
            "runtime",
        )
        require(
            not any(e[1] in ("send", "hand_sent") for e in lines(p / "ros.jsonl")), "unregistered"
        )
    for tag in TAGS:
        folder = FIRST / ("r17_mpc-" + tag)
        require(
            read(folder / "inputs.json")["inputs"][str(MPC)] == sha(MPC)
            and lines(folder / "events.jsonl")[-1]["rc"] == 0,
            "MPC",
        )
    require(not ownership()["processes"], "residue")


def table():
    for campaign, folder, slots in [
        ("R17", FIRST, ("G1", "G2", "I1", "H1", "H2", "CE1", "V1")),
        ("R17.1", OUT, ("G1", "G2")),
    ]:
        for k in slots:
            f = folder / k
            ran = f.exists()
            p = runpath(f) if ran else None
            v = read(f / "verdict.json") if ran else {}
            status = "VERIFIED" if v.get("qualified") else "FAILED" if ran else "NOT_RUN"
            why = "normal load standing only" if status == "VERIFIED" else "group closed"
            if k == "G1" and folder == FIRST:
                why = "adapter missing binary before simulator spawn"
            if k == "G2" and folder == OUT:
                why = "watch tripped before callback caught up"
            if k == "I1":
                why = "G incomplete, no early lease and no safe cancellation receipt"
            yield dict(
                campaign=campaign,
                slot=k,
                run=p.name if ran else "NA",
                attempted=int(ran),
                simulator=int(bool(p and (p / "sim.bin").exists())),
                status=status,
                reason=why,
                motion_dispatch=0,
                reference_installed="NOT_RUN",
                motion_adopted="NOT_RUN",
                physical_reach="NA",
                cancel="NOT_RUN",
                allow_next=False,
                retry=False,
                build=read(f / "admission.json")["revision"] if ran else "NA",
            )


def record():
    guards()
    rows(RESULT / "trials.csv", table())
    write(RESULT / "source_map.json", inspect())
    end = []
    for k in ("G1", "G2"):
        folder = ROOT / "studio" / k
        frames = lines(folder / "frames.jsonl")
        r = read(folder / "physical.json")
        last = next(f for f in frames if f["wall"] == r["measured_end"])
        end.append(dict(run=k, v1={"B_hold": {"final": dict(**last, arm=last["q"][19:25])}}))
    write(
        RESULT / "restart_diagnostic.json",
        dict(
            scope="last sample of first 4 wall seconds; G2 failed; cannot qualify",
            eligible=False,
            comparison=restarts(end),
        ),
    )
    g2 = runpath(OUT / "G2")
    events = lines(g2 / "supervision.jsonl")
    trip = next(r for r in events if r["event"] == "TRIP")
    delay = next(r for r in events if r["event"] == "COMMIT" and r["ns"] > trip["ns"])
    stop = read(g2 / "metrics.json")["chain"]
    require(
        stop["late_apply"] == 0 and delay["source"] < trip["ns"] < delay["take"],
        "stop and delayed evidence",
    )
    write(
        RESULT / "stop.json",
        dict(
            trip=trip,
            chain=stop,
            late_callback=delay,
            receive_to_callback_ms=(
                delay["wall"] - delay["received"] + delay["callback"] - delay["lo"]
            )
            / 1e6,
            ack_after_trip_ms=stop["ack"] * 1000 - trip["ns"] / 1e6,
        ),
    )

    def policy(k):
        return read(FIRST / ("r17_mpc-" + k) / "policy.json")[0]

    r, s, d = [policy(k) for k in TAGS[:3]]
    require(
        all(r[k] == s[k] for k in ("state_trajectory", "input_trajectory", "time_trajectory")),
        "same nominal",
    )
    delta = np.subtract(d["input_trajectory"][0]["value"], s["input_trajectory"][0]["value"])
    write(
        RESULT / "static.json",
        dict(
            reset_equals_7d=True,
            first_input_14_minus_7=delta.tolist(),
            input_delta_norm=np.linalg.norm(delta),
            hardware=False,
        ),
    )
    print("R17 records", len(list(table())), len(TAGS))


def verify():
    sealed = index(ROOT)
    require(sealed.pop("seal.json") and sealed == read(ROOT / "seal.json"), "all files")
    guards()
    require(inspect() == read(RESULT / "source_map.json"), "changed sources")
    require(
        records(RESULT / "trials.csv") == [{k: str(v) for k, v in r.items()} for r in table()],
        "trial table",
    )
    print("verified", len(sealed), sha(ROOT / "seal.json"))


if __name__ == "__main__":
    if sys.argv[1] == "record":
        record()
    elif sys.argv[1] == "seal":
        require(not git("status", "--porcelain"), "dirty")
        guards()
        write(ROOT / "seal.json", index(ROOT))
    elif sys.argv[1] == "verify":
        verify()
    else:
        raise ValueError("offline only")
