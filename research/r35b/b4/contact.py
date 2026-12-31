"""B4.1 contact audit. Only archived frames and events. No simulator dependency."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import struct
from pathlib import Path

import numpy as np

from ..judge import _jaw, _pd_residual
from .clocks import verify_tree, windows

ORIGIN = 5750
END = 26750
GOAL = (0.425, 0.900)
DT = 0.002
REVIEW = "0b295488c3854f8d7f3ba8d8f112c91c9c0e485f"
CLOSE_SHA = "9864f0f317dc4ce2636c05ebd48f0c3980a0200fc2628ab29fea1c86e4a7f68e"
ROOT = Path(__file__).resolve().parents[3]
REPORT = ROOT / "reports/r35b/b4/contact"


def require(test, why):
    if not test:
        raise ValueError(why)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def table(path):
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def binary(path, n):
    rows = np.memmap(path, dtype="<f8", mode="r").reshape(-1, n)
    require(np.isfinite(rows).all(), "nonfinite stream")
    return rows


def states(folder):
    s = binary(folder / "states.bin", 64)
    require(
        len(s) > ORIGIN
        and np.array_equal(s[:, 0], np.arange(len(s)))
        and np.max(np.abs(s[:, 1] - s[:, 0] * DT)) < 1e-8,
        "state step or clock",
    )
    require(
        np.isin(s[:, 59], [0, 1, 2, 3]).all() and np.isin(s[:, 61], np.arange(8)).all(),
        "contact mask",
    )
    return s


def intervals(mask, lo, hi):
    """All true runs in the half-open clip, preserving short detachments."""
    edges = np.flatnonzero(np.diff(np.r_[False, mask[lo:hi], False])) + lo
    return edges.reshape(-1, 2).tolist()


def first(mask, lo, hi):
    idx = np.flatnonzero(mask[lo:hi])
    return int(lo + idx[0]) if len(idx) else None


def lift_mask(s):
    return (s[:, 59] == 3) & (s[:, 61] == 0) & (s[:, 51] >= 0.58)


def window(s, stop):
    if stop is None or stop > len(s) or stop - 100 < ORIGIN:
        return None
    tail = s[stop - 100 : stop]
    mxy = np.linalg.norm(tail[:, 49:51] - GOAL, axis=1).max()
    v = np.linalg.norm(tail[:, 56:59], axis=1).max()
    passed = bool(
        np.any(lift_mask(s[ORIGIN : stop - 100]))
        and np.all(tail[:, 59] == 0)
        and np.all(tail[:, 61].astype(int) & 4)
        and mxy <= 0.015
        and v < 0.015
    )
    return dict(
        start=stop - 100,
        end_exclusive=stop,
        xy_mm=float(1000 * mxy),
        speed_mm_s=float(1000 * v),
        passed=passed,
    )


def contact_steps(s, begin, end, close):
    """Search before the close and up to the first intentional reopening."""
    pad = s[:, 59]
    one = first((pad == 1) | (pad == 2), begin, end)
    dual = first(pad == 3, begin, end)
    first_air = first(s[:, 61] == 0, begin, end)
    lift = first(lift_mask(s), begin, end)
    # State[k,45:47] is the post-integration encoder pair. An effect
    # detectable in row k is a qpos observation at boundary k+1.
    shrink = None
    if close is not None:
        dq = np.diff(s[close - 1 : end, 45:47].sum(axis=1))
        ix = np.flatnonzero(dq < 0)
        if len(ix):
            shrink = close + int(ix[0]) + 1
    spans = intervals(pad == 3, begin, end)

    def elapsed(mask, step):
        loss = first(~mask, step, end) if step is not None else None
        return 2 * ((loss or end) - step) if step is not None else None

    return dict(
        first_single_step=one,
        dual_step=dual,
        first_air_step=first_air,
        first_lift_step=lift,
        shrink_step=shrink,
        dual_runs=spans,
        single_ms=elapsed((pad == 1) | (pad == 2), one),
        air_ms=elapsed(s[:, 61] == 0, first_air),
        simultaneous_lift_ms=elapsed(lift_mask(s), lift),
        preclose_contact=bool(close is not None and np.any(pad[begin:close] > 0)),
        no_pads_after_dual_before_open_step=first(pad == 0, dual, end)
        if dual is not None
        else None,
        release_pad_loss_step=first(pad == 0, end, len(s)) if end < len(s) else None,
    )


def grasp_goal(f):
    # OPEN_GRIP selects this 3-D policy goal once. Keep it distinct from
    # the 51-knot relative OCS2 reference and the moving cube centre.
    q = np.asarray(f[48:52])
    q = q / np.linalg.norm(q)
    side = abs(1 - 2 * (q[1] ** 2 + q[2] ** 2)) < 0.55
    return np.array([f[30], f[31], np.clip(f[32] + (0.011 if side else 0.009), 0.530, 0.538)])


def delta(f, tgt):
    ex, ey, ez = tgt - f[8:11]
    c, s = math.cos(f[42]), math.sin(f[42])
    x, y = c * ex + s * ey, -s * ex + c * ey
    x *= 2.80 if x >= 0 else 1.80
    y *= 2.65
    d = np.array([c * x - s * y, s * x + c * y, ez * 1.45])
    length = np.linalg.norm(d)
    if length > 0.14:
        d *= 0.14 / length
        length = 0.14
    return [*d, np.clip(length / 0.11, 0.45, 2.5)]


def _drive(s, drives, knots, intents, k, packet):
    t = s[k, 1]
    d = drives[k * 2 // 5]
    require(
        k in intents
        and d[0] == k
        and d[6] == 51
        and d[7] == d[5] == t
        and abs(d[8] - t - packet[6]) < 1e-8
        and _pd_residual(s[k], d[12:24]) < 1e-8,
        "unverified ARM drive",
    )
    starts = np.where(np.abs(knots[:, 0] - t) < 1e-8)[0]
    blocks = [
        knots[a : a + 51]
        for a in starts
        if a + 51 <= len(knots) and abs(knots[a + 50, 0] - d[8]) < 1e-8
    ]
    require(len(blocks) == 1, "missing or ambiguous spline")
    block = blocks[0]
    u = np.arange(51) / 50
    poly = u**3 * (10 + u * (-15 + 6 * u))
    require(
        np.allclose(block[:, 0], t + u * packet[6], atol=1e-9, rtol=0)
        and np.allclose(
            block[:, 1:4], block[0, 1:4] + poly[:, None] * packet[3:6], atol=1e-12, rtol=0
        )
        and np.array_equal(block[-1, 1:4], d[9:12]),
        "installed target differs",
    )
    return block[-1, 1:4]


def _arm_context(folder, s, events, close_id):
    feed = {
        int(r[0]): (np.array(r[:52]), r[-1])
        for r in struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes())
    }
    policy = binary(folder / "policy.bin", 12)
    drives = binary(folder / "ticks.bin", 24)
    knots = np.loadtxt(folder / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    intents = {int(x["step"]) for x in table(folder / "markers.csv") if x["event"] == "intent"}
    raw = {int(x["id"]): x for x in events if int(x["id"])}
    descent = []
    goal = close_tick = proposal_busy = None
    for meta, p in zip(table(folder / "decisions.csv"), policy, strict=True):
        if p[0] == 0:
            continue
        tick = int(meta["tick"])
        row, ns = feed[tick]
        require(int(meta["arrival_ns"]) == ns, "unmatched observation")
        cid = int(p[1])
        if p[0] == 3 and p[7] == 0.044 and meta["phase"] == "OPEN_GRIP":
            goal = grasp_goal(row)
        if p[0] == 3 and p[7] == 0 and cid == close_id:
            close_tick = tick
            proposal_busy = int(row[7])
            break
        if meta["phase"] == "DESCEND_GRASP" and p[0] == 1:
            require(
                goal is not None and np.allclose(delta(row, goal), p[3:7], atol=1e-12, rtol=0),
                "goal/packet mismatch",
            )
            ev = raw.get(cid)
            if ev is None:
                descent.append((cid, tick, None, None))
                continue
            k = int(ev["step"])
            require(
                ev["event"] in ("submit", "busy")
                and int(ev["epoch"]) == p[2]
                and k == ORIGIN + 5 * int(ev["tick"])
                and np.allclose(
                    [float(ev[k]) for k in ("dx", "dy", "dz", "dur")], p[3:7], rtol=0, atol=1e-11
                ),
                "receipt mismatch",
            )
            endpoint = _drive(s, drives, knots, intents, k, p) if ev["event"] == "submit" else None
            descent.append((cid, tick, k, endpoint))
    applied = [a for a in descent if a[-1] is not None]
    last = applied[-1] if applied else (None, None, None, None)
    if close_id:
        require(close_tick is not None, "unbound close")
    return dict(
        goal=goal,
        drives=drives,
        feed=feed,
        endpoint=last[3],
        drive=last[2],
        close_tick=close_tick,
        proposal_busy=proposal_busy,
        last_drive_id=last[0],
        last_drive_tick=last[1],
        desc_proposals=len(descent),
        desc_drive=len(applied),
        desc_rejected=sum(a[2] is not None and a[3] is None for a in descent),
        desc_no_event=sum(a[2] is None for a in descent),
        not_received=[a[0] for a in descent if a[2] is None],
    )


def vec(v):
    return (v * 1000).round(9).tolist() if v is not None else None


def snapshot(s, j, ctx):
    r = s[j]
    t = r[1]
    # Busy is emitted at 100 Hz before that step's socket drain. Between
    # releases evaluate the identical time predicate on the latest solve.
    dr = ctx["drives"]
    idx = int(np.searchsorted(dr[:, 0], j, side="left")) - 1
    prev = dr[idx]
    busy = int(r[2] == 2 and prev[6] > 1.5 and t < prev[8] - 1e-6)
    latest = ctx["feed"].get((j - ORIGIN) // 5) if (j - ORIGIN) % 5 == 0 else None
    if latest:
        require(int(latest[0][7]) == busy, "busy mismatch")
    tcp = r[15:18]
    obj = r[49:52]
    origin = s[ORIGIN, 49:52]
    v = (tcp - s[j - 1, 15:18]) / DT
    rel = v - r[56:59]
    # tcp[k] is geometry evaluated at q[k-1]. Use Euler's pre-existing
    # velocity over the SAME interval q[k-2] -> q[k-1] as its backward difference.
    old = s[j - 1]
    aligned = v - old[56:59]
    dq = (old[49:52] - s[j - 2, 49:52]) / DT
    agreement = math.dist(old[56:59], dq) * 1000
    goal = ctx["goal"]
    end = ctx["endpoint"]
    return dict(
        step=j,
        relative_ms=2 * (j - ORIGIN),
        busy=busy,
        feedback_busy=int(latest[0][7]) if latest else None,
        tcp_mm=vec(tcp),
        tcp_minus_goal_mm=vec(tcp - goal) if goal is not None else None,
        error_mm=math.dist(tcp, goal) * 1000 if goal is not None else None,
        final_desc_endpoint_error_mm=math.dist(tcp, end) * 1000 if end is not None else None,
        tcp_minus_cube_mm=vec(tcp - obj),
        cube_displacement_mm=vec(obj - origin),
        aligned_tcp_minus_cube_mm=vec(tcp - old[49:52]),
        aligned_aperture_mm=float(1.048 + 1000 * s[j - 2, 45:47].sum()),
        aligned_cube_v_mm_s=vec(old[56:59]),
        aligned_relative_v_mm_s=vec(aligned),
        aligned_relative_speed_mm_s=math.hypot(*aligned) * 1000,
        aligned_qvel_fd_diff_mm_s=agreement,
        tcp_v_mm_s=vec(v),
        tcp_speed_mm_s=math.hypot(*v) * 1000,
        relative_v_mm_s=vec(rel),
        relative_speed_mm_s=math.hypot(*rel) * 1000,
        cube_v_mm_s=vec(r[56:59]),
        aperture_mm=float(1.048 + 1000 * s[j - 1, 45:47].sum()),
        pad=int(r[59]),
        support=int(r[61]),
        total_pad_n=float(r[60]),
    )


def slip(s, k, end):
    # The stored site/contact geometry comes from the preceding mj_step
    # evaluation. Pair it with qpos[k-1], keep the native same-row result
    # as a separate sensitivity check.
    if k is None or end <= k:
        return None, None
    xyz = s[k:end, 15:18]
    rot = s[k:end, 18:27].reshape(-1, 3, 3)

    def excursion(cube):
        local = np.einsum("nji,nj->ni", rot, cube - xyz)
        return float(1000 * np.linalg.norm(local - local[0], axis=1).max())

    return excursion(s[k - 1 : end - 1, 49:52]), excursion(s[k:end, 49:52])


def score_contact(folder):
    """Return event-level diagnostics without reading identity, treatment or outcome."""
    folder = Path(folder)
    s = states(folder)
    events = table(folder / "events.csv")
    close = next((e for e in events if e["event"] == "grip" and float(e["grip"]) == 0), None)
    close_id = int(close["id"]) if close else None
    k = int(close["step"]) if close else None
    opening = next(
        (
            int(e["step"])
            for e in events
            if e["event"] == "grip"
            and k is not None
            and int(e["step"]) > k
            and float(e["grip"]) > 0.035
        ),
        None,
    )
    stop = opening if opening is not None else len(s)
    info = contact_steps(s, ORIGIN, stop, k)
    at42 = window(s, END)
    ctx = _arm_context(folder, s, events, close_id)
    arm = ctx["drive"]
    dt = ctx["close_tick"]
    dual = info["dual_step"]
    lift = info["first_lift_step"]
    first_dual_end = info["dual_runs"][0][1] if info["dual_runs"] else None
    drift, same_row = slip(s, dual, first_dual_end)
    drift_to_lift, _ = (
        slip(s, dual, min(first_dual_end, lift + 1))
        if dual is not None and lift is not None
        else (None, None)
    )
    # Store original records at each physical event, including any precontact.
    touch = first(s[:, 59] > 0, ORIGIN, stop)
    steps = dict(
        descent_drive=arm,
        close_proposed=ORIGIN + 5 * dt if dt is not None else None,
        close_rx=k,
        first_shrink=info["shrink_step"],
        pre_touch=touch - 1 if touch and touch > ORIGIN else None,
        first_single=info["first_single_step"],
        first_dual=dual,
        first_air=info["first_air_step"],
        first_lift=lift,
        lost_before_open=info["no_pads_after_dual_before_open_step"],
        open_rx=opening,
        released=info["release_pad_loss_step"],
    )
    sample = {key: snapshot(s, j, ctx) for key, j in steps.items() if j is not None and j < len(s)}
    start_busy = (
        next(
            (j for j in range(arm + 1, stop) if s[j, 1] < ctx["drives"][arm * 2 // 5, 8] - 1e-6),
            None,
        )
        if arm is not None
        else None
    )
    end_busy = (
        None
        if start_busy is None
        else int(np.searchsorted(s[:, 1], ctx["drives"][arm * 2 // 5, 8] - 1e-6))
    )
    primary = sample.get("first_dual", {})
    err = primary.get("error_mm")
    reason = (
        "missing_close"
        if k is None
        else "no_dual"
        if dual is None
        else "no_lift"
        if lift is None
        else "lift_observed"
    )
    return dict(
        outcome=reason,
        goal_mm=vec(ctx["goal"]),
        endpoint_mm=vec(ctx["endpoint"]),
        descent_drive_step=arm,
        close_id=close_id,
        close_tick=dt,
        close_step=k,
        close_interval_ms=2 * (k - arm) if k is not None and arm is not None else None,
        **{
            key: ctx[key]
            for key in (
                "proposal_busy",
                "last_drive_id",
                "last_drive_tick",
                "desc_proposals",
                "desc_drive",
                "desc_rejected",
                "desc_no_event",
                "not_received",
            )
        },
        **info,
        open_step=opening,
        first_dual_end_exclusive=first_dual_end,
        continuous_dual_ms=2 * (first_dual_end - dual) if dual is not None else None,
        dual_error_mm=err,
        over_6mm=err > 6 if err is not None else None,
        dual_busy=primary.get("busy"),
        pre_touch_20ms_net_mm=math.dist(s[touch - 1, 15:18], s[touch - 11, 15:18]) * 1000
        if touch is not None and touch - 11 >= ORIGIN
        else None,
        dual_tcp_speed_mm_s=primary.get("tcp_speed_mm_s"),
        dual_relative_speed_mm_s=primary.get("relative_speed_mm_s"),
        dual_aligned_relative_speed_mm_s=primary.get("aligned_relative_speed_mm_s"),
        last_arm_busy_start=start_busy,
        last_arm_busy_end_exclusive=end_busy,
        before_proposal_contact=bool(
            dt is not None and np.any(s[ORIGIN : ORIGIN + 5 * dt, 59] > 0)
        ),
        local_excursion_until_lift_mm=drift_to_lift,
        local_excursion_mm=drift,
        same_row_excursion_mm=same_row,
        at42=at42,
        samples=[dict(event=k, **v) for k, v in sample.items()],
    )


def read_json(path):
    return json.loads(path.read_bytes())


def trace_cell(run, hashes):
    return dict(
        cell_sha=run["seal"],
        **{
            name.replace(".", "_") + "_sha": hashes[name]
            for name in (
                "states.bin",
                "events.csv",
                "targets.csv",
                "ticks.bin",
                "feed.bin",
                "policy.bin",
                "decisions.csv",
                "markers.csv",
                "result.json",
            )
        },
    )


def rollup(folder, data, summary):
    """Join outcomes and compare each original review field only *after* frame scoring."""
    s = states(folder)
    logged = read_json(folder / "result.json")
    gate = read_json(folder / "gate_evidence.json")
    tick = logged["agent"]["done_tick"]
    claim = window(s, ORIGIN + 5 * tick)
    clock = windows(s)
    require(
        (clock["dual"], clock["lift"]) == (data["dual_step"], data["first_lift_step"])
        and logged["agent"]["claimed_success"]
        and tick == summary["claim_tick"]
        and data["at42"]["passed"] == summary["physical_window_42"]
        and logged["run_id"] == summary["run_id"] == folder.name,
        "physical alignment",
    )
    cid = data["close_id"]
    latest = gate["checks"][str(cid)]
    latest_tick = latest["latest_tick"]
    frames = dict(
        (int(x[0]), x) for x in struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes())
    )
    view = frames[latest_tick]
    require(
        (view[7], view[6], view[-1])
        == (latest["arm_busy"], latest["active_cmd"], latest["arrival_ns"]),
        "unmatched check",
    )
    evidence = next(x for x in logged["score"]["applications"] if x["id"] == cid)
    require(evidence["step"] == data["close_step"] and evidence["event"] == "grip", "wrong close")
    _, jaw_error = _jaw(s, ORIGIN, table(folder / "events.csv"))
    require(jaw_error < 1e-8, "jaw PD")
    withdrawn = sum(str(k) in logged["withdrawn"] for k in data["not_received"])
    require(withdrawn == data["desc_no_event"], "missing receipt")
    audit = dict(
        run_id=folder.name,
        **{key: data[key] for key in ("desc_proposals", "desc_drive", "desc_rejected")},
        desc_withdrawn=withdrawn,
        last_drive_id=data["last_drive_id"],
        last_drive_tick=data["last_drive_tick"],
        last_drive_rx=(data["descent_drive_step"] - ORIGIN) // 5,
        last_drive_step=data["descent_drive_step"],
        close_id=cid,
        close_tick=data["close_tick"],
        proposal_busy=data["proposal_busy"],
        latest_tick=latest_tick,
        latest_busy=int(view[7]),
        latest_active=int(view[6]),
        close_rx=(data["close_step"] - ORIGIN) // 5,
        rx_delta_ticks=data["close_interval_ms"] // 10,
        close_evidence=evidence["level"],
        lift_step=data["first_lift_step"],
        claim_tick=tick,
        settled=logged["task"]["status"],
    )
    more = dict(
        physical_window_end=clock["window_end"],
        at_claim=claim,
        jaw_pd_peak_n=jaw_error,
        trusted=summary["credible_on_time_claim"],
        full=summary["full_acceptance"],
    )
    return audit, more


def upward_drive(folder, s, events, close_step, phase):
    arm = next(e for e in events if e["event"] == "submit" and int(e["step"]) > close_step)
    k = int(arm["step"])
    p = binary(folder / "policy.bin", 12)
    (sel,) = np.flatnonzero(p[:, 1] == int(arm["id"]))
    packet = p[sel]
    require(
        table(folder / "decisions.csv")[sel]["phase"] == phase
        and packet[0] == 1
        and packet[2] == int(arm["epoch"])
        and packet[5] > 0
        and np.allclose(
            packet[3:7],
            [float(arm[name]) for name in ("dx", "dy", "dz", "dur")],
            atol=1e-11,
            rtol=0,
        ),
        "lift evidence",
    )
    _drive(
        s,
        binary(folder / "ticks.bin", 24),
        np.loadtxt(folder / "targets.csv", delimiter=",", skiprows=1, ndmin=2),
        {int(x["step"]) for x in table(folder / "markers.csv") if x["event"] == "intent"},
        k,
        packet,
    )
    return k, int(arm["id"])


def prelift(folder, data):
    """Exploratory: separate transient losses of support from transport."""
    s = states(folder)
    k, cid = upward_drive(folder, s, table(folder / "events.csv"), data["close_step"], "LIFT")
    a, b = data["dual_step"], data["first_lift_step"]
    require(a < k < b and np.all(s[a:b, 59] == 3), "unmatched prelift interval")
    unsupported = intervals(s[:, 61] == 0, a, k)
    returns = intervals(s[:, 61] > 0, data["first_air_step"], b)
    return dict(
        run_id=folder.name,
        dual_step=a,
        lift_arm_id=cid,
        lift_drive_step=k,
        frames=k - a,
        unsupported_frames=sum(y - x for x, y in unsupported),
        unsupported_runs=unsupported,
        min_z_mm=1000 * float(s[a:k, 51].min()),
        max_z_mm=1000 * float(s[a:k, 51].max()),
        support_returns_before_580=returns,
        air_through_lift_from=returns[-1][1] if returns else data["first_air_step"],
        first_lift_step=b,
    )


def regrasp(folder):
    """Evaluate second grasp using only the fixed crop, never the initial lift."""
    lo, hi = 19890, 22245
    s = states(folder)
    events = table(folder / "events.csv")
    grips = [e for e in events if e["event"] == "grip"]
    close = [e for e in grips if float(e["grip"]) == 0][1]
    opening = next(e for e in grips if int(e["step"]) > lo)
    require(
        int(close["step"]) == lo and int(opening["step"]) == hi and float(opening["grip"]) > 0.035,
        "wrong crop",
    )
    k, arm_id = upward_drive(folder, s, events, lo, "REGRASP_B_LIFT")
    require(k < hi, "lift outside clip")
    score = contact_steps(s, lo, hi, lo)
    sup = (s[:, 61].astype(int) & 4) > 0
    spans = intervals(lift_mask(s), lo, hi)

    def span(bounds):
        a, b = bounds
        return dict(
            start=a,
            end_exclusive=b,
            start_relative_ms=(a - ORIGIN) * 2,
            end_relative_ms=(b - ORIGIN) * 2,
            frames=b - a,
            duration_ms=2 * (b - a),
            min_z_m=float(s[a:b, 51].min()),
            max_z_m=float(s[a:b, 51].max()),
        )

    lost = first(s[:, 59] != 3, hi, len(s))
    points = dict(
        preclose=lo - 1,
        close=lo,
        shrink=score["shrink_step"],
        first_single=score["first_single_step"],
        first_dual=score["dual_step"],
        first_air=score["first_air_step"],
        lift_arm=k,
        first_lift=score["first_lift_step"],
        last_in_first=spans[0][1] - 1 if spans else None,
        after_first=spans[0][1] if spans else None,
        reopen=hi,
        dual_lost=lost,
        pads_lost=score["release_pad_loss_step"],
        b_support=first(sup, hi, len(s)),
    )

    def event(step):
        if step is None:
            return None
        return dict(
            step=step,
            relative_ms=(step - ORIGIN) * 2,
            relative_to_close_ms=(step - lo) * 2,
            pad=int(s[step, 59]),
            support=int(s[step, 61]),
            cube_mm=vec(s[step, 49:52]),
            aperture_mm=float(1.048 + 1000 * s[step - 1, 45:47].sum()),
        )

    return dict(
        clip=[lo, hi],
        clip_sha=hashlib.sha256(s[lo:hi].tobytes()).hexdigest(),
        close_id=int(close["id"]),
        open_id=int(opening["id"]),
        lift_arm_id=arm_id,
        events={label: event(j) for label, j in points.items()},
        lift_runs=spans,
        first=span(spans[0]) if spans else None,
        longest=span(max(spans, key=lambda r: r[1] - r[0])) if spans else None,
        contiguous_preclose_b_ms=2 * (lo - intervals(sup, ORIGIN, lo)[-1][0]) if sup[lo - 1] else 0,
        at42=window(s, END),
    )


def csv_bytes(rows):
    f = io.StringIO(newline="")
    w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
    w.writeheader()
    for row in rows:
        w.writerow(
            {
                k: json.dumps(v, separators=(",", ":"), allow_nan=False)
                if isinstance(v, (list, dict))
                else v
                for k, v in row.items()
            }
        )
    return f.getvalue().encode()


def audit_contacts(b3, g3):
    folders = verify_tree(b3.resolve(), "B3")
    group = verify_tree(g3.resolve(), "G3")
    scored = [score_contact(folder) for _, folder, _, _ in folders]
    selected = [(i, item) for i, item in enumerate(group) if item[0]["family"] == "F2"]
    found = [regrasp(item[1]) for _, item in selected]
    require(len(found) == 3, "F2 count")
    records = []
    samples = []
    checks = []
    sources = []
    secondary = []
    for i, ((case, folder, run, hashes), data) in enumerate(zip(folders, scored, strict=True)):
        check, more = rollup(folder, data, read_json(b3 / f"checked-{i:02}.json"))
        checks.append(check)
        secondary.append(prelift(folder, data))
        sources.append(dict(run_id=case["run_id"], **trace_cell(run, hashes)))
        samples.extend(dict(run_id=case["run_id"], **x) for x in data.pop("samples"))
        records.append({**case, **data, **check, **more})
    packet = csv_bytes(checks)
    if hashlib.sha256(packet).hexdigest() != CLOSE_SHA:
        raise ValueError(f"disagreement with {REVIEW}:reports/audit_r35/B3_CLOSE.csv")
    details = []
    for (i, (case, folder, run, hashes)), data in zip(selected, found, strict=True):
        original = read_json(g3 / f"checked-{i:02}.json")
        tick = read_json(folder / "result.json")["agent"]["done_tick"]
        claim = window(states(folder), ORIGIN + 5 * tick)
        require(
            tick == original["claim_tick"]
            and claim["passed"] == original["claim_window"]
            and data["at42"]["passed"] == original["at42"],
            "G3 windows",
        )
        details.append(
            dict(
                run_id=folder.name,
                transport=case["transport"],
                **data,
                at_claim=claim,
                claim_tick=tick,
            )
        )
        sources.append(dict(run_id=folder.name, **trace_cell(run, hashes)))
    return {
        "episodes.csv": csv_bytes(records),
        "samples.csv": csv_bytes(samples),
        "prelift.csv": csv_bytes(secondary),
        "sources.csv": csv_bytes(sources),
        "regrasp.json": (json.dumps(details, indent=2, allow_nan=False) + "\n").encode(),
        "close_recount.csv": packet,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("b3", type=Path)
    p.add_argument("g3", type=Path)
    p.add_argument("--write", action="store_true", help="Create missing audit files, never replace")
    args = p.parse_args()
    for name, raw in audit_contacts(args.b3, args.g3).items():
        path = REPORT / name
        if args.write and not path.exists():
            REPORT.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(raw)
        require(raw == path.read_bytes(), f"changed audit: {name}")
        print(f"{name} {hashlib.sha256(raw).hexdigest()}")


if __name__ == "__main__":
    main()
