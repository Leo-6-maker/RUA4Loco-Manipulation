"""Forensics on the exit boundary. Do not retry a failing process tree."""

import fcntl
import re
import sqlite3
from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path

import numpy as np
from r7_common import (
    BASE,
    R6,
    WS,
    finish,
    lines,
    read,
    require,
    rows,
    sha,
    source,
    stage_dir,
    write,
)
from review_sys0 import hand

from rua.evaluation.exit_review import Shutdown, classify_exit
from rua.evaluation.r2 import hold_chain
from rua.studio.feed import RESOURCE

PLANNING = WS / "install/lib/python3.12/site-packages/go2_x5_planning"


def ownership():
    locks = [RESOURCE, WS / "local-logs/launcher.lock", BASE / "outputs/.native.lock"]
    with ExitStack() as stack:
        for path in locks:
            f = stack.enter_context(path.open("rb"))
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        foreign = []
        for p in Path("/proc").glob("[0-9]*/exe"):
            try:
                name = p.resolve(strict=True).name
                cmd = (p.parent / "cmdline").read_bytes().split(b"\x00")
            except OSError:
                continue
            if name in {
                "fixed",
                "legacy",
                "rl_sim_mujoco",
                "go2_x5_ocs2_node",
                "mobile_manipulator_mpc_node",
            } or any(Path(v.decode(errors="ignore")).name == "ee_trajectory_node" for v in cmd[:3]):
                foreign.append([p.parent.name, name])
    return dict(released_after_check=len(locks), processes=foreign)


def examine(event):
    slot = event["slot"]
    folder = R6 / "runs" / event["run"]
    sd = R6 / "slots" / slot
    m = read(folder / "metrics.json")
    spec = read(folder / "manifest.json")
    ev = lines(folder / "ros.jsonl")
    phy = hand(folder)
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    require(len(sim) == len(phy) and np.array_equal(phy[:, 1], sim[:, 1]), "sample identity")
    chain = hold_chain(folder, ev)
    require(chain == m["chain"], "hold chain repeat")
    clock = [v for t, k, v in ev if k == "clock"]
    offsets = [(v["unix_ns"] - v["mono_ns"]) * 1e-9 for v in clock]
    end = next(t for t, k, v in ev if k == "phase" and v == "end")
    launcher = next((folder / "logs").glob("20*/launch.log"))
    log = launcher.read_text().splitlines()
    body = (folder / "wbc.log").read_text(errors="replace")
    simulator = (folder / "sim.log").read_text(errors="replace")

    def moments(fragment):
        return [float(line.split()[0]) - offsets[-1] for line in log if fragment in line]

    signals = moments("user interrupted")
    manager = moments("sending signal 'SIGINT' to process[ee_trajectory_node")
    failure = moments("process has died")
    clean = moments("process has finished cleanly")
    require(signals and manager and len(clock) == 2, "missing clock anchor")
    path = sd / "api/requests.db"
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        pending = db.execute(
            "SELECT count(*) FROM calls WHERE result IS NULL OR pending=1"
        ).fetchone()[0]
    finally:
        db.close()
    controls = [v for _, k, v in ev if k == "key"]
    requests = [v for _, k, v in ev if k == "hand_sent"]
    pending += int(
        len(requests) != sum(k == "hand_effect" for _, k, _ in ev)
        or len(requests) != phy[-1, 4]
        or any(k == "send" for _, k, _ in ev)
    )
    abort = [v for _, k, v in ev if k in ("abort_cause", "error")]
    termination = read(folder / "exit.json")
    root_exits = [(t, v) for t, k, v in ev if k == "exit"]
    pids = {v["role"]: v["pid"] for _, k, v in ev if k == "child"}
    processes = {}
    for name in ["mobile_manipulator_mpc_node", "ee_trajectory_node", "go2_x5_ocs2_node"]:
        match = next(
            re.search(r"started with pid \[(\d+)\]", ln)
            for ln in log
            if name in ln and "started with pid" in ln
        )
        pid = int(match[1])
        ended = next((ln for ln in log if f"pid {pid}" in ln), None)
        code = re.search(r"exit code (-?\d+)", ended or "")
        processes[name] = dict(
            pid=pid,
            exit=int(code[1]) if code else (0 if ended and "finished cleanly" in ended else None),
            signal=moments("sending signal 'SIGINT' to process[" + name),
            finished=(float(ended.split()[0]) - offsets[-1] if ended else None),
        )
    x = Shutdown(
        roots=tuple(v for _, v in root_exits),
        launcher=termination["returncode"],
        signals=tuple(len(d["signal"]) for d in processes.values()),
        hold_calls=controls.count("2"),
        ack=chain["class"] == "PASS" and m["hold"]["strict"] == "PASS",
        late=chain["late_apply"],
        pending=pending,
        protection=bool(abort or "requesting HOLD" in body),
        halt_before_signal=chain["last_apply"]
        < chain["change"]
        <= chain["ack"]
        < end
        <= signals[0],
        clean_nodes=len(clean),
        failure_after_signal=bool(failure and min(failure) > manager[0]),
        error="[ERROR]" in body,
        traceback="Traceback" in body,
        sim_end="RL_Sim exit" in simulator,
        order_ok=(
            len(signals) == 1
            and len(root_exits) == 2
            and max(clean + failure, default=float("inf")) < root_exits[-1][0] < termination["mono"]
            and controls == ["0", "1", "3", "5", "2"]
            and len(set(p["pid"] for p in processes.values())) == 3
        ),
    )
    return dict(
        slot=slot,
        run=folder.name,
        git=spec["git_commit"],
        status=event["status"],
        evidence=sha(folder / "hashes.json"),
        processes=processes,
        roots=pids,
        key2_s=chain["publish"],
        last_apply_s=chain["last_apply"],
        ack_s=chain["ack"],
        change_s=chain["change"],
        hold_callbacks=chain["callbacks"],
        tail_rad=m["hold"]["last_s"]["arm_rad"],
        end_s=end,
        last_record_s=phy[-1, 0],
        last_record_sim_s=phy[-1, 1],
        last_integrator_step="unobserved between samples",
        message_abort=abort,
        receipt_signals=signals,
        shutdown_delay_ms=(signals[0] - end) * 1000,
        clock_offset_drift_us=(offsets[1] - offsets[0]) * 1e6,
        manager_failure_s=failure,
        clean_s=clean,
        wrapper_exits=root_exits,
        final=termination["mono"],
        protection_flags=len(m["v1"]["interventions"]),
        original_ready=m["ready"],
        exception_site="rclpy.executors._take_subscription/take_message"
        if "Unable to convert call argument" in body
        else None,
        signal_source="consistent with Trial.close -> ROS launch. No OS sender trace",
        aggregate=asdict(x),
        classification=classify_exit(x),
        clean_marker=(sd / "cleanup.json").exists(),
    )


def review():
    out = stage_dir("X0audit")
    require(read(source("A0") / "summary.json")["starts"] == 22, "A0")
    before = ownership()
    data = [examine(e) for e in lines(R6 / "events.jsonl") if e["kind"] == "finish"]
    write(out / "timeline.json", data)
    rows(
        out / "shutdown.csv",
        [
            dict(
                slot=d["slot"],
                run=d["run"],
                classification=d["classification"],
                status=d["status"],
                last_apply_s=d["last_apply_s"],
                hold_ack_s=d["ack_s"],
                end_s=d["end_s"],
                final_sample_s=d["last_record_s"],
                signal_s=d["receipt_signals"][0],
                trajectory_exit=d["processes"]["ee_trajectory_node"]["exit"],
                parent_exits=d["aggregate"]["roots"],
                pending=d["aggregate"]["pending"],
                late=d["aggregate"]["late"],
                in_motion_abort=d["aggregate"]["protection"],
                cleanup_marker=d["clean_marker"],
            )
            for d in data
        ],
    )
    tally = Counter(x["classification"] for x in data)
    print(tally)
    incident = next(x for x in data if x["slot"] == "R0-08")
    node = PLANNING / "ee_trajectory_node.py"
    rclpy = Path("/opt/ros/jazzy/lib/python3.12/site-packages/rclpy/executors.py")
    require(
        incident["status"] == "SAFETY_STOP"
        and incident["classification"] == "NODE_EXCEPTION_ON_EXIT",
        "unresolved incident",
    )
    require(
        incident["processes"]["ee_trajectory_node"]["exit"] == 1
        and incident["protection_flags"] == 1,
        "exit evidence",
    )
    require(
        "self.owners(legacy.REF) != [MANAGER]" in Path("scripts/native/r1_probe.py").read_text(),
        "same mandatory manager",
    )
    write(
        out / "boundary.json",
        dict(
            before=before,
            after=ownership(),
            planner=sha(node),
            executor_current_only=sha(rclpy),
            parent=sha(Path("scripts/native/ros_probe.py")),
            counts=tally,
            starts=0,
            incident=incident["run"],
            diagnosis="in-node exception after HOLD while ROS launch is closing",
            mechanism="unknown; no duplicate exit observed, no supported outer repair",
            applies_to="manager required in feedback for stand and fingers, including X0",
            native_permitted=False,
        ),
    )
    finish(
        "X0audit",
        out,
        "BLOCKED",
        "Required trajectory manager threw inside rclpy during shutdown. No outer repair established. Zero native probes.",
    )


if __name__ == "__main__":
    review()
