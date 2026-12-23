"""Receiver starvation experiment on private, explicitly synthetic ROS topics only."""

import hashlib
import io
import json
import os
import resource
import sys
import threading
import time
from collections import Counter
from pathlib import Path

from r8_life import HERE, isolated

sys.path.insert(0, str(HERE / "native"))
from rua.harness.continuous import ChannelWatch

clock = time.monotonic_ns
CASES = (
    "busy",
    "arm_loss",
    "base_loss",
    "both_loss",
    "frozen",
    "reordered",
    "expired_burst",
    "catch_up",
)


def experiment(node, case, split, idx, events):
    import r1_probe
    import rclpy
    from std_msgs.msg import Float32MultiArray
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

    tag = f"/r16/f{idx}/"
    keys = ["ac", "bc"]
    pubs = {
        k: node.create_publisher(t, tag + k, 10)
        for k, t in zip(keys, [JointTrajectory, Float32MultiArray], strict=True)
    }
    origin = {}
    lock = threading.Lock()
    pending = threading.Event()
    done = threading.Event()
    start_busy = threading.Event()
    result = {
        "case": case,
        "split": split,
        "pid": os.getpid(),
        "scope": "fixture",
        "command_sends": 0,
    }
    probe = r1_probe.Trial.__new__(r1_probe.Trial)
    probe.recv = {}
    probe.windows = {}
    probe.phase = "isolated"
    probe.sent = None
    probe.last = {"mode": "NO_CONTROLLER"}
    probe.count = Counter()
    probe.stream = io.StringIO()
    probe.cfg2 = json.loads((HERE.parent / "configs/experiments/E003-R1.json").read_text())

    def note(kind, **fields):
        events.append(
            dict(
                case=case,
                split=split,
                kind=kind,
                mono=clock(),
                thread=threading.get_native_id(),
                **fields,
            )
        )

    def stop_sink():
        if pending.wait(0.6):
            result["stop_ack"] = clock()
            note("inert_sink_ack")

    def business():
        start_busy.wait(0.8)
        if case in ("busy", "catch_up"):
            result["busy_thread"] = threading.get_native_id()
            result["busy_begin"] = clock()
            time.sleep(0.103)
            result["busy_end"] = clock()

    def callback(k):
        def on_message(msg, info):
            received = clock()
            seq = int(msg.points[0].positions[0] if k == "ac" else msg.data[0])
            with lock:
                acquired = clock()
                source = origin[k, seq]
            unlocked = clock()
            probe.receive(k, msg)
            visible = clock()
            accepted = watch.offer(k, idx, seq, source, visible)
            note(
                "callback",
                key=k,
                seq=seq,
                source=source,
                callback=received,
                lock_wait_ns=acquired - received,
                lock_held_ns=unlocked - acquired,
                visible=visible,
                dds_source=info.get("source_timestamp"),
                dds_received=info.get("received_timestamp"),
                rmw_seq=info.get("publication_sequence_number"),
                accepted=accepted,
            )

        return on_message

    subs = [
        node.create_subscription(t, tag + k, callback(k), 10)
        for k, t in zip(keys, [JointTrajectory, Float32MultiArray], strict=True)
    ]
    limit = clock() + 2_000_000_000
    while any(p.get_subscription_count() != 1 for p in pubs.values()):
        if clock() > limit:
            raise RuntimeError("isolated subscribers")
        rclpy.spin_once(node, timeout_sec=0.002)

    def publish():
        backlog = {k: [] for k in keys}
        seq = 0
        while not done.is_set():
            seq += 1
            for k, p in pubs.items():
                drift = clock() - result.get("cut_ns", clock())
                off = drift >= 0 and (
                    case == "both_loss"
                    or case == "arm_loss"
                    and k == "ac"
                    or case == "base_loss"
                    and k == "bc"
                    or case == "catch_up"
                    and drift < 135_000_000
                )
                if off:
                    continue
                n = seq
                if drift >= 0 and case in ("frozen", "reordered"):
                    n = result["anchor"] if case == "frozen" else max(1, result["anchor"] - 1)
                with lock:
                    origin.setdefault((k, n), clock())
                backlog[k].append(n)
                if 0 <= drift < 115_000_000 and case == "expired_burst":
                    continue
                for n in backlog[k]:
                    m = (
                        JointTrajectory(points=[JointTrajectoryPoint(positions=[float(n)])])
                        if k == "ac"
                        else Float32MultiArray(data=[float(n)])
                    )
                    before = clock()
                    p.publish(m)
                    note("publish", seq=n, key=k, source=origin[k, n], begin=before)
                backlog[k].clear()
            done.wait(0.005)

    source = threading.Thread(target=publish)
    sink = threading.Thread(target=stop_sink)
    helper = threading.Thread(target=business)
    watch = ChannelWatch(idx, clock())
    source.start()
    sink.start()
    if split:
        helper.start()
    result["original_peak_ms"] = 0
    usage = resource.getrusage(resource.RUSAGE_THREAD)
    try:
        while clock() - watch.start < 300_000_000:
            rclpy.spin_once(node, timeout_sec=0.001)
            if min(probe.count[k] for k in keys) < 5:
                continue
            if "cut_ns" not in result:
                with lock:
                    result["anchor"] = min(watch.latest[k][0] for k in keys)
                    result["cut_ns"] = clock()
                start_busy.set()
                if not split:
                    business()
            now = clock()
            ok = watch.check(now)
            # Only evaluate the original age branch. A sentinel non-WBC mode
            # unconditionally fails the next guard, before any graph authorization.
            for k in ("ee", "arm", "odom", "obs", "policy"):
                probe.recv[k] = time.monotonic()
            age = max(time.monotonic() - probe.recv[k] for k in keys)
            result["original_peak_ms"] = max(result["original_peak_ms"], age * 1000)
            try:
                probe.feedback()
            except RuntimeError as e:
                stale = str(e).startswith("Stale feedback")
                if not stale and str(e) != "Incomplete feedback or wrong mode":
                    raise
            else:
                raise RuntimeError("no controller present")
            if stale and "original_due" not in result:
                result["original_due"] = int(min(probe.recv[k] for k in keys) * 1e9) + 100000001
            if stale:
                result.setdefault("original_stale", clock())
            if (stale or (split and not ok)) and "ban" not in result:
                result["ban"] = clock()
                result["stop_request"] = clock()
                pending.set()
            note(
                "check",
                old_stale=stale,
                new_valid=ok,
                latest=watch.latest.copy(),
                age_ms=age * 1000,
            )
            if now - result["cut_ns"] >= 180_000_000:
                break
    finally:
        done.set()
        start_busy.set()
        source.join()
        if split:
            helper.join()
        sink.join()
        for s in subs:
            node.destroy_subscription(s)
        for p in pubs.values():
            node.destroy_publisher(p)
    end = resource.getrusage(resource.RUSAGE_THREAD)
    result.update(
        peak_ms=watch.peak / 1e6,
        due=watch.due,
        detected=watch.stopped_at,
        stale_channels=watch.reason,
        gaps=watch.gaps,
        voluntary=end.ru_nvcsw - usage.ru_nvcsw,
        involuntary=end.ru_nivcsw - usage.ru_nivcsw,
    )
    if watch.due is not None:
        result["latency_ms"] = (watch.stopped_at - watch.due) / 1e6
    return result


def main():
    isolated()
    import r1_probe
    import rclpy

    rclpy.init()
    node = rclpy.create_node("r16_fixture", enable_rosout=False, start_parameter_services=False)
    events = []
    reports = []
    try:
        for case in CASES:
            for split in (False, True):
                r = experiment(node, case, split, len(reports), events)
                reports.append(r)
                print(
                    case,
                    split,
                    r.get("stale_channels"),
                    round(r["original_peak_ms"], 3),
                    round(r["peak_ms"], 3),
                )
    finally:
        node.destroy_node()
        rclpy.shutdown()
        for name, content in [("events", events), ("runs", reports)]:
            with Path(name + ".jsonl").open("x") as f:
                for x in content:
                    f.write(json.dumps(x) + "\n")
    for r in reports:
        if r["case"] in ("busy", "catch_up"):
            assert r["busy_end"] - r["busy_begin"] >= 103_000_000
            assert (r["busy_thread"] != threading.get_native_id()) == r["split"]
        if r["split"]:
            assert ("ban" in r) == (r["case"] != "busy")
            if "ban" in r:
                assert r["stop_ack"] >= r["stop_request"] >= r["ban"] >= r["detected"]
                if r["case"] == "catch_up":
                    assert r["stop_ack"] < r["busy_end"]
    Path("summary.json").write_text(
        json.dumps(
            dict(
                scope="isolated synthetic ROS",
                cases=len(reports),
                baseline_busy_protected="original_stale" in reports[0],
                controller=False,
                r1_probe=hashlib.sha256(Path(r1_probe.__file__).read_bytes()).hexdigest(),
            )
        )
    )


if __name__ == "__main__":
    main()
