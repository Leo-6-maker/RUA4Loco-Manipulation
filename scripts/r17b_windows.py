"""One private ROS comparison of rebinding, dimension drop and a late old JSON."""

import copy
import hashlib
import json
import math
from pathlib import Path

from r8_life import isolated
from r17_mpc import digest, events, main, note, ns

from rua.harness.continuous import angle
from rua.harness.handoff_window import Evidence, Requests, Scope


def compare(manager, node, proc, snapshot, ee, ob, send, msg, exclusive, pump, tick, windows):
    from go2_x5_planning.ee_trajectory import Pose, multiply
    from r16_path import encode, world
    from rclpy.duration import Duration
    from std_msgs.msg import String

    start, measured, _ = snapshot["ee"]
    mount = Pose.from_base_state(snapshot["obs"][1]).as_state()
    full = world(measured, measured)
    full["base"] = world(mount, mount, "M0")["ee"]
    packet = encode(full)
    suffix = copy.deepcopy(full)
    for part in ("ee", "base"):
        points = suffix[part]["waypoints"][10:]
        for pt in points:
            pt["time"] -= 0.5
        suffix[part]["waypoints"] = points
    single = {"version": 1, "ee": suffix["ee"]}
    perturbed = list(measured)
    perturbed[0] -= 0.001
    perturbed[3:] = multiply([0.0, 0.0, math.sin(0.015), math.cos(0.015)], measured[3:])
    Path("wire.json").write_text(
        json.dumps(dict(full=full, suffix=suffix, single=single, ee=measured, perturbed=perturbed))
    )
    records = []
    boot = str(proc.pid)

    def state(dt, pose, mode):
        ob.publish(msg(snapshot["obs"], dt))
        ee.publish(msg([start, pose, mode], dt))
        pump(
            lambda: (
                manager.observation is not None
                and manager.observation.time == start + dt
                and manager.ee_time == start + dt
                and manager.reference_enabled == bool(mode)
            )
        )
        note(
            "inputs_visible",
            ee_time=manager.ee_time,
            obs_time=manager.observation.time,
            ee=manager.ee_state.as_state(),
            enabled=bool(mode),
        )

    def put(key, blob, late=False):
        assert exclusive()
        before = len(events)

        def deliver(value):
            note(
                "synthetic_late" if late else "submit",
                key=key,
                sha=hashlib.sha256(value).hexdigest(),
            )
            send.publish(String(data=value.decode()))

        if late:
            deliver(blob)
        else:
            scope = Scope(boot, "private-enabled", "monotonic", str(manager.ee_time))
            session = Requests(scope)
            at = ns()

            def inspect():
                if (
                    not manager.reference_enabled
                    or manager.ee_time != manager.observation.time
                    or not exclusive()
                ):
                    return {}
                # These are frozen inputs in a disconnected, observation-driven test.
                # Scope ends at local issue deadline. Never claim live sample freshness.
                done = next(x["ns"] for x in events if x["event"] == "server_done")
                seen = next(x["ns"] for x in reversed(events) if x["event"] == "inputs_visible")
                marks = dict(owner=at, reset=done, ee=seen, obs=seen, preflight=ns())
                note("shadow_snapshot", marks=marks, expires=at + 50_000_000, native=False)
                return {k: Evidence(scope, v, at + 50_000_000) for k, v in marks.items()}

            assert session.submit(key, blob, inspect, ns, deliver) == "SENT"
            assert session.submit(key, blob, inspect, ns, deliver) == "QUERY"
            session.revoke()
            assert session.submit(key + "-new", blob, inspect, ns, deliver) == "REJECT"
        pump(lambda: any(e["event"] == "queue" for e in events[before:]))
        assert manager.trajectory_started and manager.bound_start is None
        note("armed", key=key, enabled=manager.reference_enabled, origin=manager.bound_start)

    def sample(key, dt, expected_origin, width, solver_dt):
        n = len(windows)
        pump(
            lambda: (
                len(windows) > n
                and windows[-1][0][0] == start + dt
                and len(windows[-1][1][0]) == width
                and manager.bound_start == expected_origin
            )
        )
        assert manager.target_pub.wait_for_all_acked(Duration(seconds=0.25))
        w = windows[-1]
        assert all(len(row) == width for row in w[1])
        item = dict(
            key=key,
            obs=manager.observation.time,
            ee=manager.ee_time,
            origin=manager.bound_start,
            dim=width,
            n=len(w[0]),
            hash=digest(w),
            measured=manager.ee_state.as_state(),
            solver_time=start + solver_dt,
            window=w,
            armed=manager.trajectory_started,
        )
        tick(solver_dt, w)
        records.append(item)
        note("verified_target", key=key, digest=item["hash"], dim=width, armed=item["armed"])
        Path("samples.json").write_text(json.dumps(records))
        return w

    state(0, measured, 1)
    put("initial14", packet)
    first = sample("initial14", 0, start, 14, 0)
    state(0.5, perturbed, 1)
    roll = sample("rolling", 0.5, start, 14, 0.5)
    put("suffix14", encode(suffix))
    rebound = sample("suffix14", 0.5, start + 0.5, 14, 0.51)
    put("suffix7", encode(single))
    seven = sample("suffix7", 0.5, start + 0.5, 7, 0.52)
    assert len(roll[0]) == len(rebound[0]) == len(seven[0])
    assert all(a[:7] == b for a, b in zip(rebound[1], seven[1], strict=True))
    assert (
        math.dist(roll[1][0][:3], rebound[1][0][:3]) > 0.00099
        and angle(roll[1][0][3:7], rebound[1][0][3:7]) > 0.029
    )
    assert first[0][0] < roll[0][0]
    state(0.6, perturbed, 0)
    sample("disable", 0.6, None, 7, 0.6)
    assert not manager.trajectory_started
    state(0.7, perturbed, 1)
    # Require a real disabled -> enabled edge and two timer periods for the negative control.
    until = ns() + 2 * manager.timer.timer_period_ns + 30_000_000
    i = len(events)
    pump(lambda: ns() >= until)
    assert not manager.trajectory_started and not any(
        e["event"] == "publish_begin" for e in events[i:]
    )
    note("idle_control", armed=False)
    state(0.8, perturbed, 0)
    sample("disable_again", 0.8, None, 7, 0.8)
    put("old14", packet, True)
    state(0.9, perturbed, 0)
    sample("disabled_late", 0.9, None, 7, 0.9)
    state(1.0, perturbed, 1)
    sample("revived", 1.0, start + 1.0, 14, 1.0)
    note("rejected_by_local_epoch", allow_next=False)
    state(1.1, perturbed, 0)
    sample("final_hold", 1.1, None, 7, 1.1)
    assert not manager.trajectory_started and exclusive()
    Path("loaded.txt").write_text(Path(f"/proc/{proc.pid}/maps").read_text())


if __name__ == "__main__":
    isolated()
    main(compare)
