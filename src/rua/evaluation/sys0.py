"""Offline physical evidence only. A command, contact or label alone cannot pass."""

from math import dist, isfinite


def task_score(rows, cfg):
    longest = stable = height = slip = 0.0
    previous = holding = placed = None
    required = (
        "t",
        "feet",
        "left",
        "right",
        "support",
        "height_gain",
        "relative",
        "speed",
        "target_error",
        "retracted",
        "safety",
        "authority",
    )
    if not rows:
        return {"status": "UNKNOWN"}
    for v in rows:
        if any(v.get(k) is None for k in required):
            return {"status": "UNKNOWN"}
        t = v["t"]
        if not all(
            map(isfinite, [t, v["height_gain"], *v["relative"], v["target_error"], v["speed"]])
        ) or (previous is not None and not 0 < t - previous <= cfg["max_gap_s"] + 1e-9):
            return {"status": "UNKNOWN"}
        previous = t
        if v["feet"] != 4 or v["safety"] or not v["authority"]:
            return {"status": "FAIL", "stop_s": t}
        height = max(height, v["height_gain"])
        if v["left"] and v["right"] and not v["support"] and v["height_gain"] >= cfg["lift_m"]:
            if holding is None:
                holding = (t, v["relative"])
            slip = max(slip, dist(holding[1], v["relative"]))
            longest = max(longest, t - holding[0])
        else:
            holding = None
        if (
            longest >= cfg["hold_s"]
            and v["retracted"]
            and not v["left"]
            and not v["right"]
            and v["support"]
            and v["target_error"] <= cfg["destination_radius_m"]
            and v["speed"] <= cfg["max_speed_m_s"]
        ):
            placed = t if placed is None else placed
            stable = t - placed
        else:
            placed = None
            stable = 0.0
    held = longest >= cfg["hold_s"] and slip <= cfg["slip_m"]
    return dict(
        status="PASS" if held and stable >= cfg["release_s"] else "FAIL",
        held=held,
        hold_s=longest,
        release_s=stable,
        height_m=height,
        slip_m=slip,
    )


def matched_prefix(arms):
    if set(arms) != {"H0", "H1", "H2"}:
        return False
    a, b, c = [arms[k] for k in ("H0", "H1", "H2")]
    return (
        all(
            a.get(k) is not None and a[k] == b.get(k) == c.get(k)
            for k in (
                "model",
                "controller",
                "skills",
                "prefix",
                "budget",
                "owner",
                "initial",
                "scorer",
                "perturbation",
            )
        )
        and a["owner"] == 1
        and not a.get("extra")
        and not b.get("extra")
        and c.get("extra", 0) in (0, 1)
    )
