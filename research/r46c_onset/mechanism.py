"""C7 event scorer, also usable on historical V. Inputs are immutable recorded rows.

Clock zero is supplied by the caller twice when WALK and SL disagree. 2 ms samples.
Position in mm, linear velocity in mm/s. No synthesized missing contacts.
"""

import math
from itertools import product
from statistics import median

from research.r46c.archives import require
from research.r46c.motion import rotation, terms


def first(w, pred):
    return next((i for i, r in enumerate(w) if pred(r)), None)


def angular(a, b):
    dot = abs(sum(x * y for x, y in zip(a[52:56], b[52:56], strict=True)))
    return math.degrees(2 * math.acos(min(1, dot)))


def mx(r):
    return 1000 * r[49] - 390


def land(r):
    """World X projection of the oriented cuboid. This does not give a contact point."""
    rot = rotation(r[52:56])
    vertices = []
    for corner in product((-18, 18), (-18, 18), (-22, 22)):
        vertices.append(
            [
                r[49 + i] * 1000 + sum(x * y for x, y in zip(axis, corner, strict=True))
                for i, axis in enumerate(rot)
            ]
        )
    return dict(
        near_tip=min(x for x, _, _ in vertices) - 390,
        far_tip=max(x for x, _, _ in vertices) - 390,
        corners_out=sum(x < 390 for x, _, _ in vertices),
        lowest_z=min(z for _, _, z in vertices),
        tilt_deg=math.degrees(math.acos(max(-1, min(1, rot[2][2])))),
    )


def spread(w, i, value):
    """±1 sample, and temporal midpoint interpolation, centered on marked row."""
    if i is None or i == 0 or i + 1 >= len(w):
        return None, None
    a, b, c = (value(w[j]) for j in (i - 1, i, i + 1))
    return max(abs(b - a), abs(c - b)), abs((a + c) / 2 - b)


def local(w, sl=True):
    """Up to two seconds from the supplied event. Inclusive 420 ms is pre-step."""
    require(w and len(w) <= 1001, "window")
    for i, r in enumerate(w):
        require(
            len(r) == 64
            and all(map(math.isfinite, r))
            and r[0] == w[0][0] + i
            and abs(r[1] * 500 - r[0]) < 0.0001
            and r[59] in range(4)
            and r[61] in range(8),
            "bad clock or sample",
        )
    if sl:
        require(w[0][59] == 3 and w[0][51] > 0.54, "SL qualification")
        for j, r in enumerate(w[:246]):
            require(
                bool(int(r[7]) & 4) == (1 <= j < 210) and bool(int(r[7]) & 1) == (210 <= j < 245),
                "SL timing",
            )
    off = first(w, lambda r: r[59] == 0)
    tap = first(w, lambda r: int(r[61]) & 1)
    floor = first(w, lambda r: int(r[61]) & 2)
    loss = first(w, lambda r: r[59] != 3)
    support = first(w, lambda r: r[61])

    def ms(i):
        return 2 * i if i is not None else None

    def state(i, key):
        if i is None:
            return ("censored_" if len(w) < 1001 else "no_") + key
        return ("already_" if not i else "seen_") + key

    out = dict(
        n=len(w),
        first_loss_ms=ms(loss),
        off_status=state(off, "off"),
        off_ms=ms(off),
        tap_status=state(tap, "A"),
        tap_ms=ms(tap),
        floor_2s_ms=ms(floor),
        initial_pad=int(w[0][59]),
        x0_mx=mx(w[0]),
    )
    if off is not None:

        def vx(r):
            return 1000 * r[56]

        a = w[off]
        step, mid = spread(w, off, vx)
        # Independent position-based central difference. A contact switch can make this disagree.
        fd = (w[off + 1][49] - w[off - 1][49]) * 250000 if step is not None else None
        out.update(
            off_mx=mx(a),
            off_vx=vx(a),
            vx_step=step,
            vx_mid=mid,
            vx_fd_err=(abs(fd - vx(a)) if fd is not None else None),
        )
    if tap is not None:
        b = w[tap]
        step, mid = spread(w, tap, mx)
        out.update(
            tap_mx=mx(b),
            tap_y=1000 * b[50],
            tap_vx=1000 * b[56],
            mx_step=step,
            mx_mid=mid,
            **land(b),
        )
    if off is not None and tap is not None:
        out["ordered"] = int(0 < off < tap and support == tap)
        out["pad_return"] = int(any(r[59] for r in w[off : tap + 1])) if off < tap else None
        if out["ordered"] and not out["pad_return"] and tap < 210:
            flight = (tap - off) * 0.002
            out.update(
                flight_ms=ms(tap - off),
                transport=flight * vx(a),
                residual=mx(b) - mx(a) - flight * vx(a),
                rotation_deg=angular(a, b),
            )
    if len(w) > 210:
        out.update(x420_mx=mx(w[210]), vx420=1000 * w[210][56], A420=int(w[210][61]) & 1)
    if tap is not None and tap < 210 and len(w) > 210:
        out.update(
            after_tap=mx(w[210]) - mx(b),
            support_steps=sum(bool(int(r[61]) & 1) for r in w[tap:210]),
        )
    for t in (50, 100, 140, 420):
        i = t // 2
        if i + 1 >= len(w):
            continue
        raw = terms(w[0], w[i], w[0], w[i])
        aligned = terms(w[0], w[i], w[1], w[i + 1])
        out.update({f"t{t}_{key}": x * 1000 for key, x in raw.items()})
        out.update({f"t{t}_{key}_sync": aligned[key] * 1000 for key in ("tcp", "arm", "relative")})
        out[f"t{t}_pad"] = int(w[i][59])
        out[f"t{t}_vx"] = 1000 * w[i][56]
    return {k: round(v, 8) if isinstance(v, float) else v for k, v in out.items()}


def scale(rows):
    """Historical sensitivity envelope per metric. Compare pair with sum of radii."""

    def radius(r, k):
        names = {"vx": ["vx_step", "vx_mid", "vx_fd_err"], "mx": ["mx_step", "mx_mid"]}[k]
        return max(float(r[x]) for x in names)

    out = []
    for k in ("vx", "mx"):
        a = sorted(radius(r, k) for r in rows if r.get(k + "_step") not in ("", None))
        require(a, "calibration")
        out.append(
            dict(
                metric=k,
                n=len(a),
                median=median(a),
                p95=a[math.ceil(0.95 * len(a)) - 1],
                maximum=a[-1],
                pair_limit=math.ceil(2 * a[-1] * 1000) / 1000,
            )
        )
    return out
