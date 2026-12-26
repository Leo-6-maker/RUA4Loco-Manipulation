"""Reference validation shared with the isolated system Python. No ROS import."""

import math


def request(condition):
    def curve(axis, step):
        points = []
        for i in range(51):
            u = i / 50
            p = [0.0, 0.0, 0.0]
            p[axis] = step * u**3 * (10 - 15 * u + 6 * u * u)
            points.append(dict(time=2.5 * u, position=p, quaternion_xyzw=[0.0, 0.0, 0.0, 1.0]))
        return dict(frame="world_offset", waypoints=points)

    doc = dict(
        version=1,
        ee=curve(2, {"M0": 0, "C2": 0.01, "E2": -0.01, "G0": 0, "G+": 0, "G-": 0}[condition]),
    )
    if condition.startswith("G"):
        doc["base"] = curve(0, {"G0": 0, "G+": 0.01, "G-": -0.01}[condition])
    return doc


def path_at(doc, origin, elapsed):
    out = []
    for part, j in (("ee", 0), ("base", 7)):
        if part not in doc:
            continue
        path = doc[part]
        pts = path["waypoints"]
        u = max(0, min(50, elapsed * 20))
        i = min(49, int(u))
        a, b = pts[i : i + 2]
        p = [x + (u - i) * (y - x) for x, y in zip(a["position"], b["position"], strict=True)]
        if path["frame"] == "world_offset":
            out.extend([p[k] + origin[j + k] for k in range(3)] + origin[j + 3 : j + 7])
        elif path["frame"] == "world":
            out.extend(p + a["quaternion_xyzw"])
        else:
            raise ValueError("Unsupported frame")
    return out


def validates(win, doc, epoch, origin):
    times, values = win
    dim = 14 if "base" in doc else 7
    if len(times) != len(values) or len(times) < 2 or len(origin) != dim:
        return False
    if not all(math.isfinite(t) for t in times) or times[0] < epoch or times[0] > epoch + 2.5:
        return False
    if any(t >= u for t, u in zip(times, times[1:], strict=False)):
        return False
    if abs(times[-1] - times[0] - 2) > 1e-6:
        return False
    for t, v in zip(times, values, strict=True):
        if len(v) != dim or not all(map(math.isfinite, v)):
            return False
        expected = origin if t == epoch else path_at(doc, origin, t - epoch)
        if max(abs(x - y) for x, y in zip(v, expected, strict=True)) > 2e-6:
            return False
    return True


def match(events, doc, prior):
    """Exact, ordered solver carry-through, once per unique planner window."""
    epoch = origin = None
    targets = {}
    matched = {}
    rejected = []
    for t, k, w in events:
        if k not in ("target_window", "policy_window") or len(w[0]) < 2:
            continue
        if k == "target_window":
            if epoch is None:
                epoch = w[0][0]
                origin = w[1][0]
            if epoch < prior or w[0][0] in targets or not validates(w, doc, epoch, origin):
                rejected.append(t)
                continue
            targets[w[0][0]] = (t, w)
        else:
            x = w[0][0]
            if x not in targets or x in matched or targets[x][1] != w:
                rejected.append(t)
                continue
            matched[x] = t
    return targets, matched, rejected


def preview(doc, ee, base, stamp):
    """Exercise the installed trajectory binding and all nominal rolling windows."""
    from go2_x5_planning.ee_trajectory import Pose, TaskTrajectory

    obj = TaskTrajectory.from_dict(doc).bind(Pose.from_state(ee), Pose.from_base_state(base), stamp)
    windows = []
    for k in range(26):
        ts, a, b = obj.window(stamp + k * 0.1, 2.0, 0.05)
        values = [p.as_state() + (b[i].as_state() if b else []) for i, p in enumerate(a)]
        windows.append((ts, values))
    start = windows[0][1][0]

    def excursion(j):
        return max(math.dist(v[j : j + 3], start[j : j + 3]) for _, vs in windows for v in vs)

    return dict(
        first_mm=1000 * math.dist(start[:3], windows[0][1][1][:3]),
        ee_m=excursion(0),
        base_m=excursion(7),
        end=windows[-1][1][-1],
        windows=len(windows),
        first=start,
        second=windows[0][1][1],
        shape=all(validates(w, doc, stamp, start) for w in windows)
        if not doc["ee"].get("lead_in")
        else None,
    )
