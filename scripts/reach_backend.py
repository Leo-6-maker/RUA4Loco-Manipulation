"""Bind in the installed local planner. This adapter has no publisher."""

import sys
from dataclasses import asdict
from pathlib import Path

from check_e005 import need, read, sha

from rua.evaluation.reach import score
from rua.evaluation.record import write_json
from rua.skills.feedback_reach import Feedback, FeedbackReach, at

WS = Path("../wbc_mujoco_minimal").resolve()
ROOT = Path("outputs/SYS0-R3")
R2 = Path("../rua-sys0-r2/outputs/SYS0-R2")
SPEC = read(Path("configs/experiments/SYS0_R3.json"))


def installed():
    for k, h in read(Path("configs/experiments/E003-R1.json"))["planner"].items():
        need(sha(WS / k) == h, "installed planner changed")
    sys.path.insert(0, str(WS / "install/lib/python3.12/site-packages"))
    from go2_x5_planning import ee_trajectory as ee

    need(
        Path(ee.__file__).resolve()
        == (WS / "install/lib/python3.12/site-packages/go2_x5_planning/ee_trajectory.py").resolve(),
        "unverified import",
    )
    return ee


def serialize(p):
    return dict(
        version=1,
        ee=dict(
            frame="world",
            waypoints=[
                dict(time=i * 0.05, position=list(v[:3]), quaternion_xyzw=list(v[3:]))
                for i, v in enumerate(p.candidate)
            ],
        ),
    )


def bind(ee, p, m):
    t = p.times[0]
    obj = ee.TaskTrajectory.from_dict(serialize(p)).bind(ee.Pose.from_state(m), None, t)
    times, arm, base = obj.window(t, 2.0, 0.05)
    need(base is None, "unexpected BASE")
    return times, [a.as_state() for a in arm]


def synthetic(out):
    """Deterministic lossy test double. No historical sample can enter this loop."""
    ee = installed()
    result = []
    for sign in [1, -1]:
        origin = (0.0, 0.0, 0.3, 0.0, 0.0, 0.0, 1.0)
        m = origin
        goal = (*origin[:2], origin[2] + sign * 0.010, *origin[3:])
        driver = FeedbackReach(
            goal,
            **SPEC["synthetic"],
            safe=lambda a, b: all(
                -0.01 <= v[0] <= 0.01 and -0.01 <= v[1] <= 0.01 and 0.28 <= v[2] <= 0.32
                for v in (a, b)
            ),
        )

        def sample(t, tcp, task, idx):
            return dict(
                sim=t,
                tcp=tcp,
                task=task,
                applied=idx,
                received=True,
                matched=True,
                integrated=True,
                supported=True,
                safety=False,
                contact=False,
            )

        samples = [sample(0.0, m, m, 0)]
        plans = []
        window = ((0.0, 2.0), (m, m))
        for i in range(2):
            t = 2.0 * i
            o = Feedback(
                t,
                m,
                window,
                t + 2.0,
                0.0,
                0.0,
                "fixture",
                1,
                "world/gripper_center/xyzw",
                True,
                False,
                False,
                i,
                t,
            )
            p = driver.decide(o, lambda a, b: bind(ee, a, b))
            need(p is not None, driver.stop)
            times, values = bind(ee, p, m)
            window = (times, values)
            plans.append(
                dict(
                    feedback=asdict(o),
                    proposal=asdict(p),
                    bound=window,
                    solver_target=None,
                    selected=None,
                )
            )
            for j in range(1, 201):
                stamp = t + j * 0.01
                ref = at(window, stamp)
                task = at((p.times, p.desired), stamp)
                # Imperfect synthetic response, accounting for measured binding at the next start.
                actual = (
                    *[m[k] + (1.0 if i == 0 else 0.8) * (ref[k] - m[k]) for k in range(3)],
                    *m[3:],
                )
                samples.append(sample(stamp, actual, task, i + 1))
            m = samples[-1]["tcp"]
        for j in range(101):
            stamp = 4.0 + j * 0.01
            if j:
                samples.append(sample(stamp, m, goal, 2))
            o = Feedback(
                stamp,
                m,
                window if not j else ((4.0, 6.0), (ref, ref)),
                6.0,
                0.0,
                0.0,
                "fixture",
                1,
                "world/gripper_center/xyzw",
                True,
                False,
                False,
                2,
                4.0,
            )
            need(driver.decide(o, lambda a, b: bind(ee, a, b)) is None, "unexpected send")
        need(driver.stop == "settled", driver.stop)
        report = score(samples, goal, (0.0, 0.0, sign), SPEC["synthetic"]["angle"])
        result.append(dict(sign=sign, **report))
        write_json(out / f"fixture{sign}.json", dict(plans=plans, samples=samples, score=report))
    return result


def guarded_probe(pre, selected, owner, generation, contact, goal, ee):
    """Use the SYS0 guarded precheck payload, never the last future policy waypoint."""
    t = pre["controller"]
    ts, values = pre["reference_window"]
    need(
        len(ts) == len(values) == 1 and ts[0] <= t and selected[6] <= t <= selected[7],
        "stationary entry",
    )
    need(selected[3] == t and selected[5] <= t, "clock skew")
    ages = pre["age"]
    o = Feedback(
        t,
        tuple(pre["actual"]),
        ((selected[6], selected[7]), (values[0], values[0])),
        selected[7],
        max(v for k, v in ages.items() if k != "policy"),
        max(ages["policy"], t - selected[5]),
        owner,
        generation,
        "world/gripper_center/xyzw",
        True,
        contact,
        False,
        0,
        t,
    )
    # No surveyed workspace, kinematic rate bounds, or contact corridor have been authorized.
    # Even perfect zero-gap feedback cannot release a request in this adapter.
    skill = FeedbackReach(
        goal,
        angle=SPEC["native_orientation_bound"],
        speed=None,
        acceleration=None,
        deadline=selected[7],
        actions=0,
        safe=lambda a, b: False,
    )
    need(skill.decide(o, lambda p, m: bind(ee, p, m)) is None, "unexpected release")
    return skill.stop
