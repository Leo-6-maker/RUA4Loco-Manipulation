"""Offline paired-reference measurements. SI, xyzw. No dispatch or controller dependencies."""

from math import atan2, dist, isfinite, sqrt


def pose(p):
    if len(p) != 7 or not all(map(isfinite, p)):
        raise ValueError("invalid world pose")
    n = sqrt(sum(x * x for x in p[3:]))
    if abs(n - 1) > 8 * 2**-23:
        raise ValueError("invalid xyzw norm")
    return [*p[:3], *[x / n for x in p[3:]]]


def delta(a, b):
    x, y, z, w = pose(a)[3:]
    i, j, k, scalar = pose(b)[3:]
    v = (
        w * i - x * scalar - y * k + z * j,
        w * j - y * scalar - z * i + x * k,
        w * k - z * scalar - x * j + y * i,
    )
    dot = w * scalar + x * i + y * j + z * k
    return dict(
        m=dist(a[:3], b[:3]), rad=2 * atan2(sqrt(sum(t * t for t in v)), abs(dot)), dz=b[2] - a[2]
    )


def require(ok, field):
    if not ok:
        raise ValueError(field)


def ordered(stamps):
    require(
        bool(stamps)
        and all(map(isfinite, stamps))
        and all(b > a for a, b in zip(stamps, stamps[1:], strict=False)),
        "missing or unordered time",
    )


def admissible(c, r, start, end):
    """Reject known violations. Missing historical ownership remains explicitly unresolved."""
    require(
        c["frame"] == "world" and c["tcp"] == "gripper_center" and c["order"] == "xyzw", "frame/TCP"
    )
    require(c["clock"] == c["target_clock"] == "controller_s", "clock")
    require(c["owner"] == c["next_owner"] and c["generation"] == c["next_generation"], "authority")
    require(c["support"] == c["next_support"] and c["mode"] == "WBC" and c["ready"], "support/mode")
    require(not c["cancelled"] and c["sequence"] > c["cancel_sequence"], "cancelled sequence")
    require(c["from"] <= start < end <= c["until"] and c["endpoint_hold"], "expiry")
    ordered(c["samples"])
    require(c["samples"][0] <= start and c["samples"][-1] >= end, "missing coverage")
    require(
        len(c["poses"]) == len(c["samples"]) and c["interpolation"] == "linear_shortest_slerp",
        "missing poses/interpolation",
    )
    for p in c["poses"]:
        d = delta(r, p)
        require(d["m"] == 0 and d["rad"] < 1e-14, "moving reference")
    require(c["velocity"] == [0.0] * 6, "nonstationary")
    return "UNVERIFIED" if c["generation"] is None or c["support"] is None else "PASS"


def equivalent(d, tol):
    return d["m"] <= tol["position_m"] and d["rad"] <= tol["angle_rad"]


def validate_windows(windows, grid):
    require(len(windows) == len(grid) > 0, "missing window")
    ordered([w["t"][0] for w in windows if w["t"]])
    for w, axis in zip(windows, grid, strict=True):
        require(set(w) == {"t", "p", "u"}, "unexpected fields")
        ordered(w["t"])
        require(w["t"] == axis and len(axis) == len(w["p"]) == len(w["u"]) >= 2, "time/length")
        for p, u in zip(w["p"], w["u"], strict=True):
            pose(p)
            require(u == [0.0] * 12, "nonpose input")


def check_request(x, y, n, arm, grid):
    require(y["states"][0] == n["states"][0], "initial clone")
    require(y["interpolation"] == "linear_shortest_slerp", "interpolation")
    require(
        all(
            s["enabled"] and s["mode"] == "marker" and not s["base"] and not s["goal"]
            for s in y["states"]
        ),
        "control context",
    )
    require(len(y["states"]) == 2 + len(x["ticks"]), "scheduled ticks")
    if arm == "N":
        require(
            y["request"] is None
            and not any(y[k] for k in ("windows", "binds", "preview"))
            and all(
                not s["started"] and s["bound"] is None and not s["source"] and s["count"] == 0
                for s in y["states"]
            ),
            "N activity",
        )
        return
    req = y["request"]
    require(
        req
        == dict(
            version=1,
            ee=dict(
                frame="world",
                waypoints=[
                    dict(time=i / 20, position=x["r"][:3], quaternion_xyzw=x["r"][3:])
                    for i in range(51)
                ],
            ),
        ),
        "request",
    )
    require(
        len(y["binds"]) == len(y["preview"]) == 1
        and y["states"][1]["started"]
        and y["states"][1]["source"]
        and y["states"][1]["virtual"] == x["send"],
        "no arm/rebind",
    )
    b = y["binds"][0]
    require(
        b["source"] == ("M" if arm == "RR-stock" else "R") and b["t"] == b["path_start"] == x["t0"],
        "source",
    )
    require(
        b["before"] == pose(x["m"])
        and b["after"] == b["at"] == pose(x["m"] if arm == "RR-stock" else x["r"]),
        "binding",
    )
    require(b["waypoints"] == [[i / 20, pose(x["r"])] for i in range(51)], "waypoints")
    validate_windows(y["windows"], grid)
    require(y["preview"][0]["p"][0] == b["at"] and y["preview"][0]["t"][0] == x["t0"], "preview")
    for i, s in enumerate(y["states"][2:-1]):
        require(
            s["started"]
            and s["bound"] == x["t0"]
            and s["deadline"] == x["t0"] + 2.5
            and s["count"] == i + 1
            and s["virtual"] == s["last_emit"] == x["ticks"][i]["receipt"]
            and s["enabled"]
            and not s["base"]
            and not s["goal"],
            "phase/deadline",
        )
    end = y["states"][-1]
    require(
        end["count"] == len(grid)
        and not end["started"]
        and end["bound"] is None
        and end["mode"] == "marker",
        "expiry action",
    )


def coverage(intervals, start, end):
    cursor = start
    gaps = []
    for lo, hi in intervals:
        if lo > cursor:
            gaps.append(min(end, lo) - cursor)
        cursor = max(cursor, min(hi, end))
        if cursor >= end:
            break
    gaps.append(end - cursor)
    return dict(fraction=1 - sum(gaps) / (end - start), largest_gap_s=max(gaps))


def between(a, b, u):
    """Linear and shortest-arc interpolation on the normalized emitted pose contract."""
    from math import cos, sin

    p, q = pose(a), pose(b)
    theta = delta(a, b)["rad"] / 2
    if sum(i * j for i, j in zip(p[3:], q[3:], strict=True)) < 0:
        q[3:] = [-i for i in q[3:]]
    v = [i + (j - i) * u for i, j in zip(p, q, strict=True)]
    if theta > 1e-12:
        v[3:] = [
            i * cos(theta * u) + (j - i * cos(theta)) * sin(theta * u) / sin(theta)
            for i, j in zip(p[3:], q[3:], strict=True)
        ]
    return pose(v)


def sample(window, t):
    from bisect import bisect_right

    times = window["t"]
    require(times[0] <= t <= times[-1], "outside emission")
    i = bisect_right(times, t) - 1
    if t == times[i]:
        return window["p"][i]
    return between(window["p"][i], window["p"][i + 1], (t - times[i]) / (times[i + 1] - times[i]))


def first_change(n, y):
    for a, b in zip(n["states"], y["states"], strict=True):
        for k in (
            "source",
            "started",
            "bound",
            "deadline",
            "mode",
            "enabled",
            "base",
            "goal",
            "marker_requires_move",
            "last_emit",
            "count",
        ):
            if a[k] != b[k]:
                return dict(
                    field=k, old=a[k], new=b[k], event=b["event"], virtual_wall=b["virtual"]
                )
    return None


def schedule(x):
    # Union of 41 regular knots and absolute request knots. No tolerance-based coalescing.
    grid = []
    for tick in x["ticks"][:-1]:
        t = tick["obs"][0]
        knots = {x["t0"] + i / 20 for i in range(51)}
        grid.append(
            sorted({t + i * 0.05 for i in range(41)} | {k for k in knots if t <= k <= t + 2})
        )
    require(
        grid[0][0] == x["t0"] and grid[-1][0] <= x["t0"] + 2.5 < x["ticks"][-1]["obs"][0],
        "tick span",
    )
    return grid


def geometry(r, m, wins, t0, end, tol):
    """All emitted horizons. No secant across a jump, no acceleration bound at a corner."""
    thresholds = {"m": tol["position_m"], "rad": tol["angle_rad"]}
    peak = {k: dict(value=0.0, t=t0) for k in thresholds}
    first = None
    speed = omega = acc_fd = alpha_fd = max_step = max_turn = from_m = 0.0
    min_dt = float("inf")
    jumps = []
    short = 0
    prev = None
    for w in wins:
        ts = w["t"]
        points = w["p"]
        if prev is not None:
            jumps.append(dict(t=ts[0], **delta(sample(prev, ts[0]), points[0])))
        prev = w
        last = None
        for i, (t, p) in enumerate(zip(ts, points, strict=True)):
            d = delta(r, p)
            from_m = max(from_m, dist(m[:3], p[:3]))
            # Every pair of lifts lies in the same convex spherical cap.
            require(d["rad"] < 1.5707963267948966, "no analytic cap certificate")
            for k, limit in thresholds.items():
                if d[k] > peak[k]["value"]:
                    peak[k] = dict(value=d[k], t=t)
                if d[k] > limit and (first is None or first["t"] > t):
                    first = dict(t=t, field="position" if k == "m" else "orientation")
            if not i:
                continue
            dt = t - ts[i - 1]
            min_dt = min(min_dt, dt)
            step = delta(points[i - 1], p)
            if dt < 1e-7:
                short += 1
                require(step["m"] == step["rad"] == 0, "ambiguous tiny interval")
            v = step["m"] / dt
            omega_i = step["rad"] / dt
            speed = max(speed, v)
            omega = max(omega, omega_i)
            max_step = max(max_step, step["m"])
            max_turn = max(max_turn, step["rad"])
            if last is not None:
                acc_fd = max(acc_fd, abs(last[0] - v) / dt)
                alpha_fd = max(alpha_fd, abs(last[1] - omega_i) / dt)
            last = v, omega_i
    first_win = wins[0]
    step = delta(*first_win["p"][:2])
    dt = first_win["t"][1] - t0
    step.update(dt=dt, v=step["m"] / dt, omega=step["rad"] / dt, interior_a=0.0, interior_alpha=0.0)
    cov = coverage([(w["t"][0], w["t"][-1]) for w in wins], t0, end)
    stationary = (
        speed <= tol["v_m_s"]
        and omega <= tol["omega_rad_s"]
        and acc_fd <= tol["a_m_s2"]
        and alpha_fd <= tol["alpha_rad_s2"]
    )
    return dict(
        peak=peak,
        first_geometry=first,
        first_segment=step,
        coverage=cov,
        segments=sum(len(w["t"]) - 1 for w in wins),
        tiny_identical=short,
        min_dt=min_dt,
        max_step=max_step,
        max_turn=max_turn,
        max_v=speed,
        max_omega=omega,
        speed_fd=acc_fd,
        omega_fd=alpha_fd,
        corner_unbounded=speed > 0 or omega > 0,
        max_from_measured=from_m,
        republish=jumps,
        stationary=stationary,
        equal=first is None
        and stationary
        and not cov["largest_gap_s"]
        and all(equivalent(d, tol) for d in jumps),
    )


def diagnostic(x, wins):
    from bisect import bisect_right

    starts = [w["t"][0] for w in wins]

    def at(t):
        i = bisect_right(starts, t) - 1
        return x["r"] if i < 0 else sample(wins[i], t)

    times = [t for t in x["control"] if x["t0"] - 0.05 <= t <= x["t0"] + 2.5]
    ordered(times)
    i = next(i for i, t in enumerate(times) if t >= x["t0"])
    require(i > 0, "missing pre-switch control")
    return dict(
        controls=[dict(t=t, **delta(x["r"], at(t))) for t in times],
        adjacent=dict(before=times[i - 1], after=times[i], **delta(at(times[i - 1]), at(times[i]))),
        shifted=dict(
            t=x["history"]["consumer_eval"], **delta(x["r"], at(x["history"]["consumer_eval"]))
        ),
    )


def evaluate(x, n, y, arm, config):
    from dataclasses import asdict

    from rua.harness.reference import ReferenceEvidence

    grid = schedule(x)
    check_request(x, n, n, "N", grid)
    check_request(x, y, n, arm, grid)
    require(not y["middleware"], "middleware")
    t0 = x["t0"]
    end = t0 + config["duration_s"]
    r = x["r"]
    m = x["m"]
    tol = config["tolerance"]
    limits = config["limits"]
    base = arm == "N"
    ctx = dict(
        frame=config["frame"],
        tcp=config["tcp"],
        order=config["quaternion"],
        clock=config["clock"],
        target_clock="controller_s",
        owner="WBC",
        next_owner="WBC",
        generation=None,
        next_generation=None,
        support=None,
        next_support=None,
        mode="WBC",
        ready=x["ticks"][0]["ee"][2] == 1,
        cancelled=x["history"]["cancel"] <= x["ticks"][-1]["receipt"],
        sequence=1,  # local event ordering, no online ID is inferred
        cancel_sequence=0,
        endpoint_hold=True,
        until=x["control"][-1],
        samples=[t0 - 0.05, end],
        poses=[r, r],
        interpolation=n["interpolation"],
        velocity=[0.0] * 6,
    )
    ctx["from"] = x["reference"]["stamps"][0]
    require(
        x["old"] == [[x["reference"]["at"]["bounds"][0]], [r]]
        and x["reference"]["at"]["selected"] == r,
        "old singleton",
    )
    valid = admissible(ctx, r, t0 - 0.05, end)
    wins = y["windows"]
    diag = diagnostic(x, wins)
    seam = delta(r, r if base else wins[0]["p"][0])
    change = first_change(n, y)
    seam_ok = equivalent(seam, tol)
    geom = None if base else geometry(r, m, wins, t0, end, tol)
    segment_ok = base or (
        equivalent(geom["first_segment"], tol)
        and geom["first_segment"]["v"] <= tol["v_m_s"]
        and geom["first_segment"]["omega"] <= tol["omega_rad_s"]
    )
    over = not base and (
        max(seam["m"], geom["max_step"]) > limits["m"]
        or geom["max_v"] > limits["v"]
        or geom["speed_fd"] > limits["a"]
    )
    unknown = (
        "historical input_trajectory not archived",
        "planner-local callback order/TTL and authority generation unlogged",
        "counterfactual support and policy state unobserved",
        "no approved angular envelope",
    )
    evidence = ReferenceEvidence(
        "pre-send applied payload -> MRT singleton",
        None,
        "gripper_center / x5_ee",
        "world",
        (t0 - 0.05, end),
        change,
        "conditional offline planner only",
        unknown,
    )
    checks = dict(
        replay_fidelity="UNVERIFIED",
        input_valid=valid,
        request_processed="PASS",
        seam="PASS" if seam_ok else "FAIL",
        first_segment="BLOCKED" if base else "PASS" if segment_ok else "FAIL",
        whole_window="PASS" if base or geom["equal"] else "FAIL",
        timing_semantics="FAIL" if change else "PASS",
        motion_bounds="BLOCKED"
        if base
        else "FAIL"
        if over or geom["max_from_measured"] > limits["m"]
        else "UNVERIFIED",
        evidence_level="UNVERIFIED",
    )
    return dict(
        id=x["id"],
        arm=arm,
        checks=checks,
        context=ctx,
        evidence=asdict(evidence),
        t0=t0,
        ts=t0,
        until=end,
        deadline=None if base else y["states"][2]["deadline"],
        old_epoch=x["old"][0][0],
        singleton=base,
        emitted=len(wins),
        last_horizon=None if base else wins[-1]["t"][-1],
        expiry_probe=x["ticks"][-1]["obs"][0],
        wire_seam=seam,
        binding=None
        if base
        else dict(at=delta(r, y["binds"][0]["at"]), right=delta(r, y["binds"][0]["right"])),
        geometry=geom,
        diagnostics=diag,
        change_budget="BLOCKED" if base else "FAIL" if over else "PASS",
        measured_budget="BLOCKED"
        if base
        else "FAIL"
        if geom["max_from_measured"] > limits["m"]
        else "PASS",
        angular_budget="UNVERIFIED",
        overall="FAIL" if "FAIL" in checks.values() else "UNVERIFIED",
    )
