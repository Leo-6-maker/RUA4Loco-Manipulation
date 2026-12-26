"""Synthetic predicate checks only. Never update a simulator or infer contact from aperture."""

import math
from dataclasses import dataclass

from r7_common import require, rows


def grasp(left, right, normal_dot, speed, fingers):
    """Reduced sufficient statistics of opposing pad/object pairs from task_state.update."""
    if any(x is None for x in (left, right, normal_dot, speed, fingers)):
        return None
    if len(fingers) != 2 or not all(
        math.isfinite(x) for x in (left, right, normal_dot, speed, *fingers)
    ):
        return None
    return (
        left >= 0.05
        and right >= 0.05
        and -1 <= normal_dot <= -0.5
        and 0 <= speed <= 0.02
        and all(0 <= x <= 0.044 for x in fingers)
    )


@dataclass
class Hold:
    previous: int | None = None
    since: int | None = None
    missing: bool = False
    passed: bool = False

    def observe(self, step, valid, rise):
        if self.previous is not None:
            require(step > self.previous, "non-increasing sample clock")
            if step - self.previous != 25:
                self.since = None
                self.missing = True
        self.previous = step
        if valid is None or rise is None or not math.isfinite(rise):
            self.missing = True
            self.since = None
        elif valid and rise >= 0.020:
            if self.since is None:
                self.since = step
            self.passed |= step - self.since >= 500
        else:
            self.since = None
        return "PASS" if self.passed else "UNKNOWN" if self.missing else "FAIL"


def effects(out, a, fixture):
    import numpy as np

    data = []
    m = np.eye(4)

    def teacher(family="F1", mode="M_FREE"):
        return a.BudgetTeacher(dict(tcp=m, object_pose=m), dict(family=family, mode=mode))

    def sample(tcp, cube=m, hold=False, step=5703):
        return dict(tcp=tcp, object_pose=cube, native_grasp=hold, native_step=step)

    for near, expected in zip(
        fixture["pregrasp_distance_mm"], fixture["expected_next"], strict=True
    ):
        t = teacher()
        tcp = m.copy()
        tcp[:3, 3] = [near / 1000, -0.0017, 0.08]
        t.goal(sample(tcp))
        require(t.stage == expected, "approach threshold")
        data.append(dict(case=f"pregrasp_{near}", observed=t.stage, expected=expected))
    base = teacher().grasp_goal()
    for name, mode, offset in [("F1", "M_FREE", 0), ("F2", "M_ASSIST", 0), ("F2", "M_FREE", 8)]:
        t = teacher(name, mode)
        dr = t.grasp_goal() - base
        require(np.allclose(dr, [0, 0, offset * 0.001]), "raise")
        data.append(dict(case=name + "_" + mode, observed=float(dr[2] * 1000), expected=offset))
    for label, forces, dot, speed, q, expected in [
        ("close_empty", (0, 0), 0, 0, 0.002, "CLOSE"),
        ("one_finger", (0.12, 0), -1, 0, 0.014, "CLOSE"),
        ("two_parallel", (0.12, 0.11), 0.3, 0, 0.014, "CLOSE"),
        ("slip", (0.12, 0.11), -0.7, 0.021, 0.014, "CLOSE"),
        ("opposed", (0.05, 0.05), -0.5, 0.020, 0.014, "LIFT"),
    ]:
        t = teacher()
        tcp = m.copy()
        tcp[:3, 3] = [0, -0.0017, 0.080]
        t.goal(sample(tcp))
        tcp[:3, 3] = t.grasp_goal()
        t.goal(sample(tcp))
        ok = grasp(*forces, dot, speed, (q, q))
        target = t.goal(sample(tcp, hold=ok, step=6703))
        require(
            t.stage == expected and (not ok or abs(target[2] - tcp[2, 3] - 0.026) < 1e-12), label
        )
        data.append(
            dict(
                case=label,
                observed=t.stage,
                expected=expected,
                grasp=ok,
                lift_target_m=float(target[2] - tcp[2, 3]),
            )
        )
    for label, expected in [
        ("19mm", "FAIL"),
        ("held", "PASS"),
        ("drop", "FAIL"),
        ("missing", "UNKNOWN"),
    ]:
        clock = Hold()
        for k in range(21):
            if label == "missing" and k == 10:
                continue
            actual = clock.observe(
                5703 + 25 * k,
                not (label == "drop" and k == 10),
                0.019 if label == "19mm" else 0.020,
            )
        require(actual == expected, label)
        data.append(dict(case=label, observed=actual, expected=expected))
    rows(out / "stages.csv", [dict(**item, source="SYNTHETIC", native_score="NA") for item in data])
    return data
