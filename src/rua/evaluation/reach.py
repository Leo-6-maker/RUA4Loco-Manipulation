"""Independent no-contact scorer. Inputs are measured samples, never predictions."""

from math import dist, isfinite, sqrt

from rua.evaluation.rr import delta, ordered, require


def score(samples, goal, direction, angle_limit):
    ordered([s["sim"] for s in samples])
    require(len(samples) > 1 and abs(dist(direction, (0,) * 3) - 1) < 1e-8, "direction")
    require(isfinite(angle_limit) and angle_limit > 0, "orientation")
    errors = []
    since = None
    ids = set()
    last = None
    start = samples[0]["tcp"]
    for s in samples:
        t = s["sim"]
        if last is not None:
            require(t - last <= 0.020000001, "gap")
        last = t
        require(s["supported"] and not s["contact"] and not s["safety"], "unsafe")
        require(isinstance(s["applied"], int) and 0 <= s["applied"] <= len(ids) + 1, "sequence")
        if ids:
            require(s["applied"] >= max(ids), "lost application")
        if s["applied"]:
            require(s["received"] and s["matched"] and s["integrated"], "adoption")
            ids.add(s["applied"])
        error = delta(s["tcp"], s["task"])
        require(error["rad"] <= angle_limit, "orientation")
        errors.append(error["m"])
        g = delta(s["tcp"], goal)
        if g["m"] <= 0.004 and g["rad"] <= angle_limit:
            if since is None:
                since = t
        else:
            since = None
    progress = sum(direction[j] * (samples[-1]["tcp"][j] - start[j]) for j in range(3))
    rms = sqrt(sum(x * x for x in errors) / len(errors))
    dwell = 0 if since is None else last - since
    passed = (
        len(ids) >= 2
        and dist(goal[:3], start[:3]) > 0.004
        and dwell >= 1
        and isfinite(rms)
        and rms <= 0.010
        and max(errors) <= 0.020
        and progress >= 0.004
    )
    return dict(
        passed=passed, decisions=len(ids), rms=rms, peak=max(errors), progress=progress, dwell=dwell
    )


def same_time(old, new, t0, t1):
    """Only compare queries bracketed by proven samples on a single linear interval."""

    def query(series, t):
        for a, b in zip(series, series[1:], strict=False):
            if a[0] <= t <= b[0] and (a[1] == b[1] or t in (a[0], b[0])):
                f = (t - a[0]) / (b[0] - a[0])
                return a[2] + f * (b[2] - a[2])
        return next((v for u, _, v in series if u == t), None)

    return query(old, t0), query(old, t1), query(new, t1)
