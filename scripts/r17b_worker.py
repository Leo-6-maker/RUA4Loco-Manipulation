"""A prewarmed snapshot-only worker in an actuator-free R17 receiver test."""

import hashlib
import json
import os
from multiprocessing import get_context
from pathlib import Path

from r8_life import isolated
from r17_preview import clock, test, work

from rua.harness.handoff_window import Scope, Snapshot


def worker(channel):
    isolated()
    while True:
        task = channel.recv()
        if task is None:
            # Synthetic required-process exit. No ROS instance in this worker.
            raise SystemExit(11)
        begin, end, result = work(json.loads(task.packet))
        channel.send((task, begin, end, result))


def compare(child, data, expected, guard, pump, ack):
    channel, packet, scope = data
    at = clock()
    task = Snapshot(scope, packet, at, at + 100_000_000)
    channel.send(task)
    pump(channel.poll)
    reply, first, last, result = channel.recv()
    now = clock()
    assert (
        result == expected
        and guard.read("VERIFY")
        and task.accept(reply, scope, now, alive=child.is_alive(), stopped=not guard.active)
    )

    def expired(other, when):
        return not task.accept(reply, other, when, alive=child.is_alive(), stopped=not guard.active)

    changed = Scope(scope.boot, scope.mode + "next", scope.clock, scope.version)
    assert expired(changed, now) and expired(scope, task.deadline)
    # Expiry is tested with a synthetic timestamp, never changing ROS message time.
    commits = [r for r in guard.rows if r["event"] == "COMMIT" and first <= r["ns"] <= last]
    channels = {k: sum(c["key"] == k for c in commits) for k in ("ac", "bc")}
    until = clock() + 25_000_000
    pump(lambda: clock() >= until)
    assert not guard.failure and not ack
    death = clock()
    channel.send(None)
    pump(lambda: bool(ack))
    child.join(1)
    guard.end()
    assert child.exitcode == 11 and not guard.active and guard.failure
    assert len(ack) == 1 and guard.watch.stopped_at is None
    assert not task.accept(reply, scope, clock(), alive=child.is_alive(), stopped=True)
    return dict(
        scope="R17 G2 replay and private ROS publishers",
        snapshot=scope.version,
        first=first,
        last=last,
        read_at=now,
        source_deadline=task.deadline,
        accepted_preview_only=True,
        native=False,
        commits=channels,
        identical=True,
        peak_ms=guard.watch.peak * 1e-6,
        cost_ms=(last - first) * 1e-6,
        rejected_old=True,
        rejected_expired=True,
        exit_injected_ns=death,
        injected_exit=child.exitcode,
        local_interlock_ns=ack,
        physical_stop="NOT_RUN",
        command_sends=0,
        allow_next=False,
    )


def main():
    isolated()
    import rclpy

    data = [json.loads(row) for row in Path(os.environ["R17_G2"]).read_text().splitlines()]
    stamp = next(t for t, k, v in data if k == "precheck")
    packet = json.dumps(
        [next(v for t, k, v in reversed(data) if k == key and t <= stamp) for key in ("ee", "obs")],
        allow_nan=False,
    ).encode()
    expected = next(v for t, k, v in data if k == "sys0_preview")
    scope = Scope("F-private", "snapshot", "monotonic", hashlib.sha256(packet).hexdigest())
    ctx = get_context("spawn")
    channel, other = ctx.Pipe()
    child = ctx.Process(target=worker, args=(other,))
    child.start()
    other.close()
    try:
        mark = clock()
        channel.send(Snapshot(scope, packet, mark, mark + 5_000_000_000))
        assert channel.poll(5) and channel.recv()[-1] == expected
        rclpy.init()
        try:
            result = test(child, True, (channel, packet, scope), expected, compare)
            Path("summary.json").write_text(json.dumps(result))
        finally:
            rclpy.shutdown()
    finally:
        channel.close()
        child.join(2)
        if child.is_alive():
            child.terminate()
            child.join(2)
            raise RuntimeError("private worker failed to drain")


if __name__ == "__main__":
    main()
