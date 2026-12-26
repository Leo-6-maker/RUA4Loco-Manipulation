"""Read-only observation service and pre-dispatch denial. No reset or trajectory API."""

import bisect
import math
import os
import struct
import sys
from dataclasses import asdict, replace
from pathlib import Path

from check_e005 import need, read, sha

from rua.backends.telemetry import LiveTail, Replay
from rua.evaluation.r1_request import request
from rua.evaluation.record import write_json
from rua.harness.evidence import Journal, Request, agent, angle
from rua.harness.runtime import Runtime

WS = Path("../wbc_mujoco_minimal").resolve()


def preview(p, planner):
    """E003 C positional continuity, fixed measured attitude, untouched installed bind."""
    reference = p["reference_window"][1]
    need(len(reference) == 1, "nonstationary")
    r = reference[0]
    m = p["actual"]
    epoch = p["controller"]
    doc = request("C2")
    waypoints = doc["ee"]["waypoints"]
    for w in waypoints:
        w["position"] = [x + y for x, y in zip(r[:3], w["position"], strict=True)]
        w["quaternion_xyzw"] = m[3:]
    doc["ee"]["frame"] = "world"
    path = planner.TaskTrajectory.from_dict(doc).bind(planner.Pose.from_state(m), None, epoch)
    windows = []
    for i in range(26):
        t, s, _ = path.window(epoch + i * 0.1, 2.0, 0.05)
        windows.append([t, [v.as_state() for v in s]])

    def err(x):
        return math.dist(m[:3], x[:3])

    effective = [err(x) for _, a in windows for x in a]
    return dict(
        R=r,
        M=m,
        epoch=epoch,
        controller_origin=p["reference_window"][0][0],
        D=[*m[:2], m[2] + 0.010, *m[3:]],
        request=doc,
        effective=windows,
        offsets_m=[err(r), *effective[:2], max(effective)],
        rotation_rad=angle(r[3:], m[3:]),
        full_samples=len(effective),
        unknown=["angular permit", "selected policy ID", "active cancel"],
    )


def installed(spec):
    path = WS / "install/lib/python3.12/site-packages"
    sys.path.insert(0, str(path))
    try:
        from go2_x5_planning import ee_trajectory
    finally:
        sys.path.pop(0)
    p = Path(ee_trajectory.__file__)
    need(sha(p) == spec["inputs"][str(p.relative_to(WS))], "planner")
    return ee_trajectory


def sample(f, item):
    n, error = struct.unpack("<QQ", os.pread(f.fileno(), 16, 0))
    need(0 < n <= 65536 and not error, "counts")

    def row(i):
        return struct.unpack("<16d", os.pread(f.fileno(), 128, i * 224 * 8))

    wall = item[1]["ee"][0]
    i = bisect.bisect_right(range(1, n + 1), wall, key=lambda j: row(j)[0])
    need(i > 0, "clock")
    return row(i)


def interact(folder, out, role, done=None):
    out.mkdir(exist_ok=False)
    online = done is not None
    journal = Journal(out / "requests.db")
    try:
        spec = read(folder / "manifest.json")
        planner = installed(spec)
        path = folder / "ros.jsonl"
        if online:
            while not path.exists():
                if done.wait(0.005):
                    raise RuntimeError("missing ROS")
        with path.open() as stream:
            api = LiveTail(stream, folder.name, done) if online else Replay(stream, folder.name)
            need(api.poll(lambda row: row[1] == "precheck"), "no qualified observer prefix")
            x = api.prefix
            t, pre, n = x.trigger
            need(t - x.b_start >= 4 and pre["sim"][6] == 0 and x.states, "B evidence")
            begin = api.now()
            deadline = begin + 0.50
            with (folder / "hand.map").open("rb") as h:

                def event(item):
                    return x.observation(item, sample(h, item))

                first = event(x.states[-1])
                old = next((v for v in reversed(x.states) if v[1]["ee"][0] <= t - 0.35), None)
                chosen = event(old) if role["condition"] == "stale" else first

                def again():
                    if api.poll(lambda row: row[1] == "ee" and row[0] > t, deadline):
                        return event(x.states[-1])
                    return None

                api.read_again = again
                req = Request(
                    folder.name,
                    "status",
                    None,
                    "observe",
                    dict(target="current_supported_stance"),
                    str(chosen.sequence),
                    deadline,
                )
                result = Runtime.execute_evidenced(
                    journal, req, api, chosen, allow_reread=role["arm"] == "B"
                )
                write_json(
                    out / "receipts.json",
                    dict(
                        episode=folder.name,
                        opened=begin,
                        source_event=n,
                        initial=chosen.sequence,
                        reads=api.calls,
                    ),
                )
                payload = dict(
                    live=online,
                    request=req.record(),
                    result=asdict(result),
                    agent=agent(result),
                    started=begin,
                    trigger=t,
                    trigger_seq=n,
                    duration=result.decided - begin,
                    publishers=api.publishers,
                    steps=api.native_steps,
                )
                write_json(out / "observation.json", payload)
                if role["phase"] in ("W0", "history") and result.advance:
                    analysis = preview(pre, planner)
                    write_json(out / "path.json", analysis)
                    probe = replace(
                        first,
                        state=dict(
                            first.state, capability="BLOCKED", offsets_m=analysis["offsets_m"]
                        ),
                    )
                    task = Request(
                        folder.name,
                        "reach-Z",
                        "status",
                        "reach",
                        dict(axis="world_z", meters=0.01),
                        str(probe.sequence),
                        begin + 1.0,
                    )
                    decision = Runtime.execute_evidenced(journal, task, api, probe)
                    need(decision.dispatch == "NONE" and api.publishers == 0, "read only")
                    write_json(
                        out / "refusal.json",
                        dict(
                            request=task.record(),
                            result=asdict(decision),
                            agent=agent(decision),
                            active_motion=False,
                            original_goal_completed=False,
                        ),
                    )
                return result
    finally:
        journal.db.close()
