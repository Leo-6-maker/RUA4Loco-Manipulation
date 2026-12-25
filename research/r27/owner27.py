"""Private, actuator-free solver study. No change to the installed manager or MPC."""

import json
import math
import os
from pathlib import Path

from frozen import digest, main, note, win


def instrument(parent):
    return parent


def trial(m, node, proc, snap, ee, ob, send, msg, exclusive, pump, tick, windows):
    from go2_x5_planning.ee_trajectory import Pose, TaskTrajectory
    from r16_path import world
    from rclpy.duration import Duration
    from std_msgs.msg import String

    data = json.loads(Path("../inputs/exact.json").read_text())
    original = os.environ["CELL"].startswith("original")
    path = Path("inspection.json")
    expected = win(m._message([snap["ee"][0]], [Pose.from_state(snap["ee"][1])]))
    tick(0, expected)
    t0 = snap["ee"][0]
    previous = expected[1][-1]
    claims = []
    epoch = 1

    def accept(seq, generation, desired):
        if generation != epoch:
            note("veto", version=generation, current=epoch)
            return False
        assert exclusive() and m.reference_enabled and not m.trajectory_started
        assert not m.has_goal() and not m.target_has_base and m.mode == "marker"
        assert desired[1][0] == previous and len(desired[1]) == 51
        assert all(a < b for a, b in zip(desired[0], desired[0][1:], strict=False))
        assert (
            desired[0][0] > expected[0][-1] and math.dist(previous[:3], desired[1][-1][:3]) <= 0.010
        )
        ref = m._message(desired[0], [Pose.from_state(v) for v in desired[1]])
        note("adapter_send", intent=seq, version=epoch, packet=digest(win(ref)))
        m._send(ref)
        return True

    for _idx, entry in enumerate(data["points"]):
        state = entry["obs"]
        t = state[0]
        assert t > t0
        snap["obs"] = state
        if not entry.get("intent"):
            tick(t - t0, expected)
            continue
        seq = entry["intent"]
        meas = entry["ee"]
        ee.publish(msg(meas, meas[0] - t0))
        pump(lambda meas=meas: m.ee_time == meas[0] and m.reference_enabled)
        ob.publish(msg(state, t - t0))
        pump(lambda t=t: m.observation and m.observation.time == t)
        assert exclusive()
        cmd = data["increments"][seq - 1]
        doc = world(previous, meas[1])
        for j, pt in enumerate(doc["ee"]["waypoints"]):
            u = j / 50
            pt["position"] = [
                x + du * 0.001 * u**3 * (10 - 15 * u + 6 * u**2)
                for x, du in zip(previous[:3], cmd, strict=True)
            ]
            pt["quaternion_xyzw"] = previous[3:]
        raw = json.dumps(doc)
        ts = [t + j * 0.05 for j in range(51)]
        poses = [pt["position"] + pt["quaternion_xyzw"] for pt in doc["ee"]["waypoints"]]
        candidate = [ts, poses, [[0.0] * 12 for _ in ts]]
        loaded = TaskTrajectory.from_json(raw)
        bound = loaded.bind(m.ee_state, None, t)
        first = bound.window(t, 2, 0.05)
        installed = [x.as_state() for x in first[1]]

        def gap(a, b):
            return 1000 * math.dist(a[:3], b[:3])

        info = dict(
            seq=seq,
            t=t,
            source=meas,
            old=previous,
            command=cmd,
            legacy_start=gap(installed[0], previous),
            legacy_jump=gap(installed[0], installed[1]),
            legacy_first=installed[:2],
            new_jump=gap(poses[0], poses[1]),
            start=gap(poses[0], previous),
            adjacent=max(gap(a, b) for a, b in zip(poses, poses[1:], strict=False)),
            angle=0,
            window=candidate,
        )
        assert info["legacy_start"] > 10 and info["start"] == 0
        old_count = len(windows)
        if original:
            m.on_trajectory_json(String(data=raw))
            assert m.trajectory_started
            m.publish_trajectory()
        else:
            # Withdraw a queued envelope at the executor, then admit the current epoch.
            epoch += 1
            assert not accept(seq, epoch - 1, candidate)
            assert len(windows) == old_count
            assert accept(seq, epoch, candidate)
        pump(lambda old_count=old_count: len(windows) > old_count, receiver=False)
        assert m.target_pub.wait_for_all_acked(Duration(seconds=0.25))
        expected = windows[-1]
        if original:
            assert gap(expected[1][0], meas[1]) < 0.0001
        else:
            assert expected[0] == candidate[0]
            assert max(gap(a, b) for a, b in zip(candidate[1], expected[1], strict=True)) < 0.0001
        info.update(
            published=expected,
            wire_start=gap(expected[1][0], previous),
            wire_jump=gap(*expected[1][:2]),
        )
        claims.append(info)
        path.write_text(json.dumps(claims))
        tick(t - t0, expected)
        info["carried"] = True
        path.write_text(json.dumps(claims))
        previous = expected[1][-1]
        if original:
            break
        if seq == 2:
            epoch += 1
            at = len(windows)
            assert not accept(seq, epoch - 1, candidate)
            assert len(windows) == at
            note("retained_until_replaced", digest=digest(expected))
    assert exclusive()
    if not original:
        assert len(windows) == 2 and len(claims) == 2


if __name__ == "__main__":
    main(trial)
