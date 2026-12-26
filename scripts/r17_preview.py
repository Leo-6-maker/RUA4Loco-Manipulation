"""Bounded isolated test of a read-only preview worker with the interrupted snapshot."""

import json
import time
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from r8_life import isolated
from r17_feed import Guard, clock, listen, provenance, writers

from rua.evaluation.r1_request import preview, request


def work(snapshot):
    isolated()
    ee, obs = snapshot
    start = clock()
    result = preview(request("C2"), ee[1], obs[1], obs[0])
    return start, clock(), result


def produce(topics, done, grant):
    isolated()
    import rclpy
    from std_msgs.msg import Float32MultiArray
    from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

    rclpy.init()
    node = rclpy.create_node("fixture_only")
    a = node.create_publisher(JointTrajectory, topics["ac"], 10)
    b = node.create_publisher(Float32MultiArray, topics["bc"], 10)
    try:
        limit = clock() + 3000000000
        while not (a.get_subscription_count() == b.get_subscription_count() == 1):
            if clock() > limit:
                raise RuntimeError("missing isolated subscriber")
            time.sleep(0.003)
        if not grant.wait(4):
            raise RuntimeError("not identified")
        i = 0
        while not done.is_set() and i < 500:
            i += 1
            m = JointTrajectory(points=[JointTrajectoryPoint(positions=[float(i)] * 6)])
            m.header.stamp = node.get_clock().now().to_msg()
            a.publish(m)
            b.publish(Float32MultiArray(data=[float(i)] * 6))
            time.sleep(0.005)
    finally:
        node.destroy_node()
        rclpy.shutdown()


def test(pool, split, snap, expected, scenario=None):
    import rclpy
    from std_msgs.msg import Float32MultiArray
    from trajectory_msgs.msg import JointTrajectory

    topics = {k: f"/r17/shadow{int(split)}/{k}" for k in ("ac", "bc")}
    ctx = get_context("spawn")
    stop = ctx.Event()
    grant = ctx.Event()
    child = ctx.Process(target=produce, args=(topics, stop, grant))
    sink = rclpy.create_node("shadow_reader")
    child.start()
    ack = []

    def alive():
        return child.is_alive() and (scenario is None or pool.is_alive())

    guard = Guard("test", lambda: ack.append(clock()), alive)
    try:
        with listen() as observed:

            def receive(k, msg):
                at = clock()
                g = writers(sink, topics, "fixture_only")
                record = provenance(msg, *observed.pop(id(msg)), at, g[k])
                guard.commit(k, record)

            for k, t in (("ac", JointTrajectory), ("bc", Float32MultiArray)):
                sink.create_subscription(t, topics[k], lambda m, key=k: receive(key, m), 10)

            def pump(done):
                limit = clock() + 4000000000
                while not done():
                    if clock() > limit or not child.is_alive():
                        raise RuntimeError("no coverage")
                    rclpy.spin_once(sink, timeout_sec=0.002)

            pump(
                lambda: all(
                    [q.node_name for q in sink.get_publishers_info_by_topic(t)] == ["fixture_only"]
                    for t in topics.values()
                )
            )
            writers(sink, topics, "fixture_only")
            grant.set()
            pump(lambda: len(guard.rows) >= 12)
            guard.arm(writers(sink, topics, "fixture_only"))
            if scenario is not None:
                return scenario(pool, snap, expected, guard, pump, ack)
            if split:
                task = pool.submit(work, snap)
                pump(task.done)
                start, end, result = task.result()
            else:
                start, end, result = work(snap)
            assert result == expected
            until = clock() + 25000000
            pump(lambda: clock() >= until)
    finally:
        guard.end()
        stop.set()
        child.join(3)
        sink.destroy_node()
        Path(f"guard-{split}.json").write_text(json.dumps(guard.rows))
        assert child.exitcode == 0
    return dict(
        split=split,
        cost_ms=(end - start) * 1e-6,
        peak_ms=guard.watch.peak * 1e-6,
        commits_during=sum(r["event"] == "COMMIT" and start <= r["ns"] <= end for r in guard.rows),
        identical=True,
        stop=ack,
    )


def main():
    isolated()
    import rclpy

    (src,) = Path("../../c02/G2/runs").glob("*/ros.jsonl")
    data = [json.loads(line) for line in src.read_text().splitlines()]
    stamp = next(t for t, k, v in data if k == "precheck")
    snap = [next(v for t, k, v in reversed(data) if k == ch and t <= stamp) for ch in ("ee", "obs")]
    expected = next(v for t, k, v in data if k == "sys0_preview")
    rclpy.init()
    try:
        with ProcessPoolExecutor(1, mp_context=get_context("spawn")) as pool:
            assert pool.submit(work, snap).result()[2] == work(snap)[2] == expected
            results = [test(pool, b, snap, expected) for b in (False, True)]
        Path("summary.json").write_text(json.dumps(results))
    finally:
        rclpy.shutdown()


if __name__ == "__main__":
    main()
