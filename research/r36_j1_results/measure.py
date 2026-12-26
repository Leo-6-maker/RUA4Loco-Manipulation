"""Independent physical readout. No policy, treatment, grade or receipt input.

Time indices below are task-relative 2 ms frame numbers. The terminal check uses
direct slices, not the online judge's valid-interval algorithm. Geometric state
is pre-integration. Finger encoders at columns 45:47 have already advanced.
"""

from __future__ import annotations

import math

import numpy as np

from .audit_io import check, read_csv

END = 21000
SPAN = 100


def goals(template):
    if template == "F4":
        return [(0, (0.425, 1.180)), (5300, (0.425, 0.740))]
    return [(0, (0.425, 1.120 if template == "SL" else 0.900))]


def first(mask, a=0, b=None):
    if a is None:
        return None
    cut = mask[a:b]
    return a + int(np.argmax(cut)) if cut.any() else None


def ms(k):
    return 2 * k if k is not None else None


def intervals(condition):
    x = np.r_[0, condition.astype(np.int8), 0]
    edges = np.diff(x)
    return [
        [int(a), int(b)]
        for a, b in zip(np.where(edges == 1)[0], np.where(edges == -1)[0], strict=True)
    ]


def states(folder):
    file = folder / "states.bin"
    check(file.stat().st_size % 512 == 0 and not file.is_symlink(), "fragmented state frame")
    return np.memmap(file, dtype="<f8", mode="r").reshape(-1, 64)


def extract(folder, origin):
    raw = states(folder)
    ix = np.arange(raw.shape[0])
    check(
        len(raw) > origin
        and np.array_equal(ix, raw[:, 0])
        and np.isfinite(raw).all()
        and np.max(np.abs(raw[:, 1] - ix / 500)) < 1e-8,
        "frame/time continuity",
    )
    for col, bits in ((4, 4), (7, 4), (59, 2), (61, 3)):
        vals = raw[:, col]
        check(
            (vals == vals.astype(int)).all() and 0 <= vals.min() and vals.max() < 2**bits,
            f"invalid mask column {col}",
        )
    markers = read_csv(folder / "markers.csv")
    ev = read_csv(folder / "events.csv")
    check(
        [(int(m["step"]), int(m["cycle"])) for m in markers if m["event"] == "origin"]
        == [(origin, origin * 2 // 5)],
        "origin mismatch",
    )
    ended = [i for i, m in enumerate(markers) if m["step"] == "END"]
    check(
        not ended or (ended == [len(markers) - 1] and markers[-1]["event"] == "simulation_end"),
        "malformed END",
    )
    stops = set()
    for m in (*markers, *ev):
        if m["event"].lower().startswith("safety_stop"):
            stops.add((int(m["step"]) - origin, m["event"].partition(":")[2]))
    check(all(k >= 0 for k, _ in stops), "pre-origin safety")
    for e in ev:
        k = int(e["step"])
        # The guard samples every 2 ms, independently of the 10 ms command grid.
        if e["event"].startswith("safety_stop:"):
            check(
                int(e["id"]) == 0
                and k == len(raw)
                and (k - origin) // 5 == int(e["tick"])
                and (k - origin, e["event"].partition(":")[2]) in stops
                and abs(float(e["sim_time"]) - k / 500) < 1e-8,
                "bad protective event",
            )
        else:
            check(
                k >= origin
                and k < len(raw)
                and k == origin + int(e["tick"]) * 5
                and abs(float(e["sim_time"]) - k / 500) < 1e-8,
                "off-clock receiver",
            )
    check(
        [int(e["step"]) for e in ev] == sorted(int(e["step"]) for e in ev), "reversed event order"
    )
    return raw[origin:], ev, markers, bool(ended), sorted(stops)


def safety(post, stops, ended, exit_code):
    collision = (post[:, 5:7] > 0).any(axis=1)
    floor = post[:, 61].astype(int) & 2 != 0
    bad_feet = (post[:, 4] != 15) & (post[:, 7].astype(int) & 8 == 0)
    bad = (
        collision
        | floor
        | bad_feet
        | (post[:, 10] <= 0.16)
        | (post[:, 10] >= 0.50)
        | (post[:, 62] > 28)
        | (post[:, 63] > 100)
    )
    first_bad = min([k for k, _ in stops] + [first(bad) if bad.any() else len(post) + 1])
    certain = bool(ended and len(post) >= END)
    protective = bool(stops or exit_code == 2)
    unsafe = bool(bad.any() or protective)

    def seen(event):
        return True if event else (False if certain else None)

    return dict(
        violation_step=first_bad if first_bad <= len(post) else None,
        safety_stop=seen(protective),
        violation=seen(unsafe),
        collision=seen(
            collision.any() or any(r in ("self_collision", "table_collision") for _, r in stops)
        ),
        floor_drop=seen(floor.any()),
        safety_reasons=[r for _, r in stops],
        floor_ms=ms(first(floor)),
        foot_loss_frames=int(bad_feet.sum()),
        max_tilt_deg=float(post[:, 62].max()),
        max_solve_ms=float(post[:, 63].max()),
        safe=False if unsafe else True if certain else None,
    )


def episodes(ev, last):
    """A new close cancels every earlier chain, including an otherwise good placement."""
    runs = []
    previous = -1
    for e in ev:
        if e["event"] != "grip":
            continue
        index = 5 * int(e["tick"])
        width = float(e["grip"])
        check(index > previous and 0 <= width <= 0.044, "bad jaw record")
        previous = index
        if index >= last:
            continue
        if width < 0.020 and (not runs or runs[-1][1] is not None):
            runs.append([index, None])
        elif width >= 0.035 and runs and runs[-1][1] is None:
            runs[-1][1] = index
    return [(c, o, runs[i + 1][0] if i + 1 < len(runs) else last) for i, (c, o) in enumerate(runs)]


def stage_metrics(s, events, dist):
    """Measure all attempts and truncation-aware passive recontacts."""
    pad = s[:, 59]
    contact = pad > 0
    support = s[:, 61].astype(int)
    a = support & 1 != 0
    b = support & 4 != 0
    lifted = (pad == 3) & (support == 0) & (s[:, 51] >= 0.580)
    locomotion = (s[:, 7].astype(int) & 8) != 0
    within = (s[:, 49] >= 0.39) & (s[:, 49] <= 0.75) & (s[:, 50] >= 0.68) & (s[:, 50] <= 1.26)
    ups = [5 * int(e["tick"]) for e in events if e["event"] == "submit" and float(e["dz"]) > 0]
    down = [5 * int(e["tick"]) for e in events if e["event"] == "submit" and float(e["dz"]) < 0]
    walk = [5 * int(e["tick"]) for e in events if e["event"] == "walk"]
    chain = np.zeros(len(s), dtype=bool)
    attempts = []
    for i, (c, o, z) in enumerate(episodes(events, len(s))):
        stop = o if o is not None else z
        lift = first(lifted, c, stop)
        dual = first(pad == 3, c, stop)
        last_lift = stop - 1 - int(np.argmax(lifted[c:stop][::-1])) if lift is not None else None
        gap = first(~contact, last_lift, stop)
        lost = first(~contact, lift, stop)
        detached = first(~contact, o + 1, z) if o is not None and contact[o] else None
        retouch = first(contact, detached, z)
        rises = 0
        if detached is not None:
            rises = int(np.count_nonzero(contact[detached + 1 : z] & ~contact[detached : z - 1]))
        valid = lift is not None and gap is None and detached is not None
        if valid:
            chain[detached:z] = True
        transport = cross = base_peak = walk_start = None
        if a[c] and lift is not None:
            cutoff = lost if lost is not None else stop
            base = np.linalg.norm(s[lift:cutoff, 8:10] - s[lift, 8:10], axis=1)
            base_peak = float(base.max())
            active = locomotion[lift:cutoff]
            travel = (base >= 0.2) & within[lift:cutoff] & np.maximum.accumulate(active)
            if travel.any():
                transport = lift + int(np.argmax(travel))
            cross = first(s[:, 50] > 0.45, lift, cutoff)
            walk_start = next((k for k in walk if lift <= k < cutoff), None)
        before = [k for k in down if lift is not None and lift <= k < stop]
        retract = next((k for k in ups if o is not None and o < k < z), None)
        # Do not borrow the first contact of a subsequent regrasp.
        clear = None
        if detached is not None and not contact[z - 1]:
            clear = z - int(np.argmax(contact[o:z][::-1]))
        attempts.append(
            dict(
                attempt=i + 1,
                station="B" if b[c] else "A" if a[c] else "other",
                close_ms=ms(c),
                dual_ms=ms(dual),
                lift_ms=ms(lift),
                dual_lift_duration_ms=2 * int(lifted[c:stop].sum()),
                last_lift_ms=ms(last_lift),
                contact_loss_held_ms=ms(lost),
                last_lift_loss_ms=ms(gap),
                walk_start_ms=ms(walk_start),
                cross_ms=ms(cross),
                carry_ms=ms(transport),
                base_peak_before_loss_m=base_peak,
                last_descent_ms=ms(before[-1]) if before else None,
                b_support_ms=ms(first(b, lift, z)),
                open_ms=ms(o),
                b_at_open=bool(b[o]) if o is not None else None,
                pad_at_open=int(pad[o]) if o is not None else None,
                open_xy_mm=float(dist[o]) * 1000 if o is not None else None,
                open_z_mm=float(s[o, 51]) * 1000 if o is not None else None,
                force_open_N=float(s[o, 60]) if o is not None else None,
                detach_ms=ms(detached),
                retouch_ms=ms(retouch),
                passive_rises=rises,
                passive_ms=2 * int(contact[detached:z].sum()) if detached is not None else 0,
                final_clear_ms=ms(clear),
                retract_command_ms=ms(retract),
                valid_release=valid,
                cutoff_ms=ms(z),
                peak_object_z_mm=1000 * float(s[c:stop, 51].max()),
                pad_normal_Ns=float(s[c:stop, 60].sum()) * 0.002,
                after_release_normal_Ns=float(s[detached:z, 60].sum()) * 0.002
                if detached is not None
                else None,
            )
        )
    return attempts, chain


def pass_windows(mask, schedule):
    """All possible exclusive window ends, including the budget endpoint."""
    prefix = np.r_[0, np.cumsum(mask)]
    valid = np.zeros(len(prefix), dtype=bool)
    valid[SPAN:] = (prefix[SPAN:] - prefix[:-SPAN]) == SPAN
    for k, _ in schedule[1:]:
        valid[k : k + SPAN] = False
    return valid


def endpoint(post, events, schedule, stops=(), ended=True, exit_code=0):
    check(len(post) > 0 and schedule[0][0] == 0, "no measured frames or active goal")
    x = post[:END]
    goal = np.empty((len(x), 2))
    for k, xy in schedule:
        goal[k:] = xy
    err = np.linalg.norm(x[:, 49:51] - goal, axis=1)
    speed = np.linalg.norm(x[:, 56:59], axis=1)
    attempts, chain = stage_metrics(x, events, err)
    pad = x[:, 59]
    support = (x[:, 61].astype(int) & 4) != 0
    settled = support & (pad == 0) & (err <= 0.015) & (speed < 0.015)
    windows = pass_windows(settled & chain, schedule)
    full = len(x) == END
    final = bool(chain[-SPAN:].all() and settled[-SPAN:].all()) if full else None
    check(not full or final == bool(windows[END]), "direct and rolling endpoints disagree")
    flags = safety(post, stops, ended, exit_code)
    success = False if flags["violation"] is True else final if flags["safe"] else None
    path = np.linalg.norm(np.diff(x[:, 8:10], axis=0), axis=1)
    hand = np.linalg.norm(np.diff(x[:, 15:18], axis=0), axis=1)

    def any_step(key):
        return next((a[key] for a in attempts if a[key] is not None), None)

    def count(key):
        return sum(a[key] is not None for a in attempts)

    def occurrence(status):
        return True if status else False if full and ended else None

    def peak(values):
        return float(values[-SPAN:].max() * 1000) if full else None

    def miss(condition):
        return int(np.count_nonzero(~condition[-SPAN:])) if full else None

    step = first(windows)
    final_a = attempts[-1] if attempts else {}
    w = (x[:, 7].astype(int) & 1) != 0
    slip = (x[:, 7].astype(int) & 4) != 0
    facts = dict(
        **flags,
        observed=len(x),
        drain_steps=len(post) - len(x),
        clean_end=ended,
        full_window=full,
        at42=success,
        physical_window_42=final,
        goal_y_m=float(goal[-1, 1]),
        grasp=occurrence(count("dual_ms")),
        lift=occurrence(count("lift_ms")),
        carry=occurrence(count("carry_ms")),
        cross=occurrence(count("cross_ms")),
        b_support=occurrence(support.any()),
        grasp_ms=any_step("dual_ms"),
        lift_ms=any_step("lift_ms"),
        carry_ms=any_step("carry_ms"),
        cross_ms=any_step("cross_ms"),
        carried_with_walk=occurrence(
            any(a["walk_start_ms"] is not None and a["carry_ms"] is not None for a in attempts)
        ),
        regrasp=max(len(attempts) - 1, 0),
        b_regrasp=sum(a["station"] == "B" for a in attempts[1:]),
        b_relift=sum(a["station"] == "B" and a["lift_ms"] is not None for a in attempts[1:]),
        recontacts=sum(a["passive_rises"] for a in attempts),
        retouch=occurrence(count("retouch_ms")),
        lost_held=occurrence(count("contact_loss_held_ms")),
        opens=count("open_ms"),
        closes=len(attempts),
        releases=sum(a["valid_release"] for a in attempts),
        last_chain=final_a.get("valid_release", False),
        last_open_ms=final_a.get("open_ms"),
        last_detach_ms=final_a.get("detach_ms"),
        last_retract_ms=final_a.get("retract_command_ms"),
        first_window_ms=ms(step),
        last_clear_ms=final_a.get("final_clear_ms"),
        path_m=float(path.sum()),
        tcp_path_m=float(hand.sum()),
        max_xy_mm=peak(err),
        max_speed_mm_s=peak(speed),
        final_xy_mm=float(err[-1] * 1000),
        bad_support=miss(support),
        bad_pad=miss(pad == 0),
        bad_speed=miss(speed < 0.015),
        bad_position=miss(err <= 0.015),
        bad_chain=miss(chain),
        wrench_ms=ms(first(w)),
        slip_ms=ms(first(slip)),
        wrench_steps=int(w.sum()),
        slip_steps=int(slip.sum()),
        observed_pass_windows=int(windows.sum()),
    )
    return facts, attempts, windows


def calculate(folder, template, origin, code):
    post, events, markers, ended, stops = extract(folder, origin)
    facts, attempts, windows = endpoint(post, events, goals(template), stops, ended, code)
    return facts, attempts, windows, events, markers


def at_claim(facts, windows, tick, template):
    if tick is None:
        return None, False
    check(type(tick) is int and 0 <= tick <= 4200, "bad claim tick")
    k = tick * 5
    violation = facts["violation_step"]
    passed = (
        None if k >= len(windows) else bool(windows[k] and (violation is None or violation >= k))
    )
    active = max(t for t, _ in goals(template) if t < facts["observed"])
    return passed, False if k < active else passed


def compare(facts, attempts, windows, p, origin):
    check(p["origin_step"] == origin, "origin")
    for key, field in {
        "at42": "at42",
        "full_window": "full_window",
        "observed": "observed_steps",
        "physical_window_42": "physical_window_42",
        "safe": "safe",
        "safety_stop": "safety_stop",
        "collision": "collision",
        "floor_drop": "floor_drop",
        "clean_end": "clean_end",
        "regrasp": "recoveries",
        "b_regrasp": "b_regrasp_closes",
        "last_chain": "final_chain",
        "first_window_ms": "first_window_end_ms",
        "foot_loss_frames": "foot_loss_steps",
    }.items():
        check(facts[key] == p[field], f"physics mismatch {key}")
    for key, field in (
        ("path_m", "task_path_m"),
        ("max_xy_mm", "max_xy_mm"),
        ("max_speed_mm_s", "max_speed_mm_s"),
    ):
        check(
            facts[key] is None
            and p[field] is None
            or math.isclose(facts[key], p[field], abs_tol=1e-9),
            f"measurement mismatch {key}",
        )
    check(
        intervals(windows) == [[lo - origin, hi - origin] for lo, hi in p["windows"]],
        "placement windows",
    )

    def rel(k):
        return None if k is None else 2 * (k - origin)

    for a, b in zip(attempts, p["attempts"], strict=True):
        check(
            all(a[k + "_ms"] == rel(b[k + "_step"]) for k in ("dual", "lift", "close", "open"))
            and a["station"] == b["station"]
            and a["valid_release"] == b["valid_release"],
            "grasp chain",
        )
    for a, b in zip([a for a in attempts if a["open_ms"] is not None], p["releases"], strict=True):
        check(
            a["detach_ms"] == rel(b["pad_loss_step"])
            and a["retouch_ms"] == rel(b["recontact_step"])
            and a["final_clear_ms"] == rel(b["final_clear_step"]),
            "release evidence",
        )
