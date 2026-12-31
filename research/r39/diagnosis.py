"""Post-stop observation audit, independent of the online monitor.

Read original publications and accepted motions. No evaluation of alternative
physical outcomes. The 200 ms deviation and counter-cut clocks are exploratory.
"""

import math
from pathlib import Path
from statistics import median

import numpy as np

from research.r35b.b13_evidence import restore
from research.r36_j1_results import measure
from research.r36b.runtime import effective
from research.r36b.vision import VisionStream
from research.r37 import retreat
from research.r37.design import request_for
from research.r37.records import check, csvfile, data, save, sha
from research.r38.camera import reconstruction
from rua.harness.mobile import standing

from .cuts import inputs, sources
from .prefix import compare


def frames(f, c, r, until):
    s = restore(f, r)
    if c.get("campaign"):
        _, cam = reconstruction(c, request_for(c), r, s)
    else:
        cam = VisionStream(c["vision_seed"])
    out = {}
    for (row, ns), vis, b in zip(s.rows, s.visibility_ns, r["vision"], strict=True):
        v = cam.push(row, ns, vis)
        if v.tick > until or v.protected:
            break
        if v.row:
            check(v.audit() == b, "published row drift")
            out[v.tick] = v
    return out


def current(v):
    return (
        not (v.dropped or v.missing or v.gap)
        and v.lag_ticks == 3
        and 0 <= v.vision_age_ms <= 30.000001
    )


def vote(views, t, xy):
    vv = [v for i in range(t - 9, t + 1) if (v := views.get(i)) and current(v)][-5:]
    if len(vv) != 5:
        return None
    check(len({v.source_tick for v in vv}) == 5, "repeated sample")
    err = [1000 * math.dist(v.row[30:32], xy) for v in vv]
    speed = [1000 * math.hypot(*v.row[33:36]) for v in vv]
    outside = min(err[-2:]) > 15 and median(err) > 18
    stable = max(speed[-1], median(speed)) < 15
    empty = all(v.row[36] == 0 and v.row[37] == 4 for v in vv)
    return dict(
        n_sources=len(vv),
        e4=err[-2],
        e5=err[-1],
        med=median(err),
        v5=speed[-1],
        median_speed=median(speed),
        trend=bool(stable and outside and empty),
        current=vv[-1].tick == t,
    )


def geometry(views, t, active, post):
    if active is None or t - 5 < active:
        return dict(geo=False)
    vs = [views[i] for i in range(t - 5, t + 1)]
    heights = [z.row[10] for z in vs]
    rise = 1000 * (min(heights) - views[active].row[10])
    # Exact box-capsule distance from independently aligned 500 Hz TCP matrices.
    # Confirm the original 31-sample conservative online bound separately.
    m = post[(t - 5) * 5 : t * 5 + 1 : 5]
    check(
        len(m) == 6 and np.allclose(m[:, 15:18], [z.row[8:11] for z in vs], rtol=0, atol=1e-9),
        "TCP clocks",
    )
    R = m[:, 18:27].reshape(-1, 3, 3)
    pts = (
        m[:, None, 15:18] * 1000
        + R[:, None, :, 0] * (np.arange(0, 91, 3) - 142.4)[None, :, None]
        - R[:, None, :, 2] * 0.1057
    )
    proxy = float(
        np.linalg.norm(pts - pts.clip([390, 680, 0], [750, 1260, 500]), axis=2).min() - 31.5
    )
    exact = float(retreat.wrist(m).min())
    check(proxy <= exact + 1e-6 and exact - proxy <= 1.50001, "wrist bound")
    distances = [math.dist(z.row[8:11], z.row[30:33]) * 1000 for z in vs if current(z)]
    geo = bool(
        rise >= 40
        and proxy >= 20
        and all(z.row[36] == 0 for z in vs)
        and len(distances) >= 2
        and min(distances) >= 80
    )
    return dict(
        geo=geo,
        rise=rise,
        wrist=proxy,
        wrist_exact=exact,
        near=min(distances, default=None),
        fresh_in_six=len(distances),
    )


def actual(post, goals, first, limit):
    n = len(post)
    goal = np.empty((n, 2))
    for k, g in goals:
        goal[k:] = g
    err = np.linalg.norm(post[:, 49:51] - goal, axis=1) * 1000
    speed = np.linalg.norm(post[:, 56:59], axis=1) * 1000
    clear = (post[:, 59] == 0) & ((post[:, 61].astype(int) & 4) != 0) & (speed < 15)
    time = np.arange(n)
    bad = measure.pass_windows(clear & (err > 15) & (time >= first) & (time < limit), goals)
    good = measure.pass_windows(clear & (err <= 15) & (time >= first) & (time < limit), goals)
    return err, speed, bad, good


def at_cut(c, r, post, by_time, first, t, err, speed, bad, good):
    xy = effective(c, t)[0]
    s = r["sent"][str(int(first["packet"][1]))]
    active = next(
        (
            i
            for i in range(s["latest_tick"] + 1, t + 1)
            if i in by_time
            and by_time[i].row[6] == first["packet"][1]
            and by_time[i].row[4] == 2
            and by_time[i].row[5] == first["packet"][2]
            and 0 <= by_time[i].proprio_age_ms <= 25
            and min(by_time[i].arrival_ns, by_time[i].row[3]) >= s["send_ns"]
        ),
        None,
    )
    v = by_time[t]
    trend = vote(by_time, t, xy) or dict(trend=False, current=current(v))
    geo = geometry(by_time, t, active, post)
    vis = next(
        (
            i
            for i in range(first["tick"], t + 1)
            if (a := vote(by_time, i, xy)) and a["trend"] and a["current"]
        ),
        None,
    )
    y = v.row
    cs, sn = math.cos(y[42]), math.sin(y[42])
    dx, dy = y[30] - y[15], y[31] - y[16]
    x, yb = dx * cs + dy * sn, dy * cs - dx * sn
    base = abs(yb) > 0.165 or not 0.36 <= x <= 0.46
    d1 = (
        base
        or abs(math.atan2(sn, cs)) > 0.35
        or (4200 - t >= 2200 and not (0.375 <= x <= 0.445 and abs(yb) <= 0.095))
    )
    k = t * 5
    z = post[k - 24 : k + 1]
    # Same continuous evidence checked again from real 2 ms positions, independent
    # of online noise. Relative to the active readback, not the final-score anchor.
    rise = None if active is None else float(1000 * (z[:, 17].min() - post[active * 5, 17]))
    near = float(1000 * np.linalg.norm(z[:, 15:18] - z[:, 49:52], axis=1).min())
    wrist = float(retreat.wrist(z).min())
    clear = bool(
        rise is not None and rise >= 40 and near >= 80 and wrist >= 20 and not np.any(z[:, 59])
    )
    return dict(
        t=t,
        seen=v.source_tick,
        active=active,
        busy=bool(y[7]),
        standing=standing(y),
        left=4200 - t,
        need=1550 if base else 1080,
        d1_base=bool(d1),
        dx=1000 * x,
        dy=1000 * yb,
        trend_first_by_t=vis,
        **trend,
        **geo,
        at_error_mm=float(err[k]),
        at_speed_mm_s=float(speed[k]),
        true_exit_50ms=clear,
        true_rise=rise,
        true_near=near,
        true_wrist=wrist,
        off_200ms=bool(bad[k]),
        inside_200ms=bool(good[k]),
        off_200ms_first_end=measure.ms(measure.first(bad)),
        inside_200ms_first_end=measure.ms(measure.first(good)),
    )


def inspect(item):
    p, c, r = sources((item["stage"], item["order"]))
    key = {k: item[k] for k in ("stage", "order", "block", "template", "delay", "arm", "run_id")}
    check(
        sha(p / "record.json") == item["source"] and item["alternate_at42"] is None,
        "source mismatch",
    )
    ori = c["origin_step"]
    z, events, _, ended, stops = measure.extract(p, ori)
    goals = measure.goals(c["template"])
    facts, attempts, windows = measure.endpoint(
        z, events, goals, stops, ended, data(p / "termination.json")["exit_code"]
    )
    measure.compare(facts, attempts, windows, data(p / "physical.json"), ori)
    x = retreat.evaluate(z, events, facts)
    claim = r["online"]["claim_tick"]
    base = dict(
        **key,
        physical=facts["at42"],
        original_exit=x["delivered_exit42"],
        eligible_cut=item["overlap"] is not None,
        original_claim=claim,
        alternate_delivery=None,
        **{a: y["decision"] for a, y in item["checks"].items()},
    )
    if not item["overlap"]:
        return base, None, None
    w = item["overlap"]
    t = w["tick"]
    ups = [
        a
        for a in r["proposals"]
        if a["phase"] == "RETRACT"
        and a["packet"][0] == 1
        and a["packet"][5] > 0
        and a["tick"] > w["release"]
    ]
    first = next(a for a in ups if int(a["packet"][1]) == w["up"][0])
    second = next(a for a in ups if a["tick"] > first["tick"])
    sent = next(a for a in ups if a["tick"] > first["tick"] and a["state"] == "sent")
    check(
        first["state"] == "sent" and t == second["tick"] and w["base_packet"] == second["packet"],
        "different second candidate",
    )
    original = next(
        a
        for a in r["policy"]["decisions"]
        if a["tick"] > t and a["point"] in ("refusal", "verify", "D3_recover_b")
    )
    v = original["tick"]
    kind = {"refusal": "REFUSE", "D3_recover_b": "RECOVER", "verify": "PASS"}[original["point"]]
    observed = frames(p, c, r, v)
    opening = next(
        a for a in attempts if a["open_ms"] is not None and a["open_ms"] >= 10 * w["release"]
    )
    control = next(a for a in events if int(a["id"]) == sent["packet"][1])
    check(control["event"] == "submit", "second not accepted")
    limit = opening["cutoff_ms"] // 2
    post = z[:21000]
    err, speed, bad, good = actual(post, goals, opening["detach_ms"] // 2, limit)
    h = at_cut(c, r, post, observed, first, t, err, speed, bad, good)
    check(
        h["geo"] == w["clearance"]["clear"]
        and h["trend"] == w["vote"]["trend"]
        and h["current"] == w["vote"]["fresh"]
        and h["need"] == round(100 * w["fields"]["need"])
        and ("BASE" if h["d1_base"] else "ARM") == w["fields"]["route"]
        and h["active"] == (w["active"][0] if w["active"] else None),
        "independent audit failed",
    )
    for a, b in (("dx", "dx_mm"), ("dy", "dy_mm")):
        check(abs(h[a] - w["fields"][b]) < 1e-6, "geometry")
    if w["clearance"]["continuous"]:
        for a, b in (("rise", "min_rise_mm"), ("wrist", "wrist_mm"), ("near", "min_distance_mm")):
            check(abs(h[a] - w["clearance"][b]) < 1e-5, "sensor geometry")
    rec = next((a for a in attempts if a["close_ms"] >= v * 10), {})
    drive = next(
        (a for a in events if a["event"] in ("submit", "walk") and int(a["tick"]) >= v), None
    )
    onset = motion = None
    if drive:
        k = int(drive["step"]) - ori
        offset = 15 if drive["event"] == "submit" else 8
        onset = 2 * k
        d = np.linalg.norm(
            post[k : k + 150, offset : offset + 3] - post[k, offset : offset + 3], axis=1
        )
        j = measure.first(d >= 0.001)
        motion = None if j is None else 2 * (k + j)
    confirm = measure.ms(measure.first(windows, v * 5 + 1)) if kind == "RECOVER" else None
    if confirm is not None and (
        not rec or rec["detach_ms"] is None or confirm < rec["detach_ms"] + 200
    ):
        confirm = (
            measure.ms(measure.first(windows, rec["detach_ms"] // 2 + 100))
            if rec and rec["detach_ms"]
            else None
        )
    branch = next(
        (
            d["choice"]
            for d in r["policy"]["decisions"]
            if d["point"] == "D1_recover_b" and d["tick"] == v
        ),
        None,
    )
    code = "ARM" if branch == "arm_only" else "BASE" if branch else None
    active = next((i for i in range(w["up"][2] + 1, v) if observed[i].row[6] == w["up"][0]), None)
    base.update(h)
    base.update(
        opportunity_ms=t * 10,
        first_open_ms=opening["open_ms"],
        detached_ms=opening["detach_ms"],
        retouch_ms=opening["retouch_ms"],
        first_up_cid=w["up"][0],
        first_up_active=active,
        second_proposal_state=second["state"],
        second_proposal_reason=second["reason"],
        second_sent_proposal=sent["tick"],
        second_rx=int(control["tick"]),
        serial_tick=v,
        serial=kind,
        serial_route=code,
        serial_visible_mm=1000 * math.dist(observed[v].row[30:32], effective(c, v)[0]),
        serial_true_mm=float(err[5 * v]),
        serial_remaining=4200 - v,
        lead_to_serial_ms=(v - t) * 10,
        original_recovery_move_rx_ms=onset,
        displacement_1mm_ms=motion,
        original_close_ms=rec.get("close_ms"),
        original_dual_ms=rec.get("dual_ms"),
        original_lift_ms=rec.get("lift_ms"),
        original_open_ms=rec.get("open_ms"),
        original_detach_ms=rec.get("detach_ms"),
        original_stable_ms=confirm,
        original_exit_ms=x["exit_confirmed_ms"],
        ready=w["ready"],
        allowed=w["allowed"],
        exception=w["exception"],
    )
    if kind == "REFUSE":
        # Original serial inputs only, independent of the P11 prefix cut.
        serial = compare(c, p, r, "P01", through=v)
        a = serial["divergence"]
        base.update(
            serial_REC_variant=(a["alternate"]["reason"] if a else "same_refusal"),
            serial_REC_fork=(a["tick"] if a else None),
        )
    late = None
    if sent["tick"] > t:
        later = at_cut(c, r, post, observed, first, sent["tick"], err, speed, bad, good)
        late = dict(
            **key,
            initial=h,
            withdrawal=second["reason"],
            later=later,
            note="Outside the single opportunity. Descriptive measurements only.",
        )
    # Independently describe the first real misplacement after the initial opening.
    times = dict(
        **key,
        first_open=opening["open_ms"],
        first_detach=opening["detach_ms"],
        first_inside_end=h["inside_200ms_first_end"],
        first_outside_end=h["off_200ms_first_end"],
        visible_trend_ms=None if h["trend_first_by_t"] is None else h["trend_first_by_t"] * 10,
        offer_ms=t * 10,
        serial_ms=v * 10,
        serial=kind,
        last_motion_rx=onset,
        motion_1mm=motion,
        reclose=rec.get("close_ms"),
        dual=rec.get("dual_ms"),
        lift=rec.get("lift_ms"),
        reopen=rec.get("open_ms"),
        stable=confirm,
        exit=x["exit_confirmed_ms"],
        claim=10 * claim if claim is not None else None,
        at42=facts["at42"],
    )
    return base, late, times


def main(cuts, dest):
    seq = data(cuts)
    check([(x["stage"], x["order"]) for x in seq] == inputs(), "all 28 prefixes")
    allrows, late, time = [], [], []
    for u in seq:
        a, b, c = inspect(u)
        allrows.append(a)
        if b:
            late.append(b)
        if c:
            time.append(c)
        print(
            u["block"], u["order"], a["P11"], a["physical"], a.get("serial_REC_variant"), flush=True
        )
    out = Path(dest)
    out.mkdir(parents=True, exist_ok=False)
    csvfile(out / "opportunities.csv", allrows)
    csvfile(out / "timing.csv", time)
    save(out / "late_proposal.json", late)
    save(out / "cuts.json", seq)


if __name__ == "__main__":
    import sys

    main(*sys.argv[1:])
