"""Read measured second-up timing and clearance on the archived original trajectories.

No rollout, state mutation or alternative continuation. The event clock census is
descriptive across methods. Only the locked C2 subset enters the geometry study.
"""

import math
import sys
from pathlib import Path

import numpy as np

from research.r36_j1_results import measure
from research.r36b.runtime import effective
from research.r37 import retreat
from research.r37.records import check, csvfile, rows

from .cohort import population
from .design import REPORT
from .diagnosis import frames


def census(key, folder, rec, c):
    # Stay inside the first B release even when another release occurs.
    phases = rec["policy"]["trace"]
    released = [int(k) for k, phase in phases if phase == "RELEASE"]
    if not released:
        return dict(key, reason="no_release")
    stop = next(
        (int(k) for k, phase in phases if k > released[0] and phase not in ("RETRACT", "RELEASE")),
        4200,
    )
    commands = [
        p
        for p in rec["proposals"]
        if released[0] <= p["tick"] < stop
        and p["phase"] == "RETRACT"
        and p["packet"][0] == 1
        and p["packet"][5] > 0
    ]
    opening = next((q for q in commands if q["state"] == "sent"), None)
    if opening is None:
        return dict(key, reason="no_up_sent")
    event = rows(folder / "events.csv")
    cid = int(opening["packet"][1])
    written = rec["sent"][str(cid)]
    a = next((v for v in event if int(v["id"]) == cid), None)
    if not a or a["event"] != "submit":
        return dict(key, reason="first_up_not_accepted")
    rx = int(a["tick"])
    feed = np.fromfile(folder / "feed.bin", dtype="<f8").reshape(-1, 53)
    check(int(feed[rx, 0]) == rx and rx >= written["latest_tick"], "first up ordering")
    active = next(
        (t for t in range(rx + 1, min(stop, len(feed))) if feed[t, 6] == cid and feed[t, 7]), None
    )
    idle = next(
        (
            t
            for t in range(active or rx, min(stop, len(feed)))
            if feed[t, 6] == cid and not feed[t, 7]
        ),
        None,
    )
    first = dict(
        key,
        up=cid,
        proposal=opening["tick"],
        gate=written["latest_tick"],
        rx=rx,
        publish_to_submit_ns=int(a["mono_ns"]) - int(feed[rx, 3]),
        active=active,
        free=idle,
    )
    second = [q for q in commands if q["tick"] > opening["tick"]]
    if not second:
        return dict(first, reason="no_second")
    q = second[0]
    j = q["tick"]
    nxt = next((u for u in second if u["state"] == "sent"), None)
    k = int(q["packet"][1])
    v = feed[j]
    check(int(v[0]) == j, "second proposal ordering")
    by_id = {int(e["id"]): e for e in event if int(e["id"])}
    accepted = next(
        (b for b in second if by_id.get(int(b["packet"][1]), {}).get("event") == "submit"),
        None,
    )
    e = by_id.get(k)

    post = measure.states(folder)[c["origin_step"] :]

    def true_error(t):
        goal = np.array(effective(c, t)[0])
        if feed[t, 1] - feed[t, 2] > 1e-6:
            return None
        check(np.array_equal(post[5 * t, 49:51], feed[t, 30:32]), "pre-noise object sample")
        return float(np.linalg.norm(post[5 * t, 49:51] - goal) * 1000)

    return dict(
        first,
        reason="second",
        event=e["event"] if e else None,
        event_tick=int(e["tick"]) if e else None,
        accepted_proposal=accepted["tick"] if accepted else None,
        accepted_rx=int(by_id[int(accepted["packet"][1])]["tick"]) if accepted else None,
        offer_xy_mm=true_error(j),
        free_xy_mm=true_error(idle) if idle is not None else None,
        first_up_busy_samples=int(np.count_nonzero(feed[rx:idle, 7])),
        first_up_dz_mm=float(a["dz"]) * 1000,
        first_up_duration_s=float(a["dur"]),
        second=k,
        t=j,
        t_minus_rx=j - rx,
        t_minus_idle=None if idle is None else j - idle,
        before_confirmation=bool(active is None or j < active),
        seen_cid=int(v[6]),
        seen_busy=bool(v[7]),
        age_ms=1000 * (v[1] - v[2]),
        disposition=q["state"],
        veto=q["reason"],
        has_event=any(int(e["id"]) == k for e in event),
        subsequent_sent_proposal=nxt["tick"] if nxt else None,
    )


def norm(d):
    return np.linalg.norm(d, axis=1)


def measured(key, f, c, x, sched):
    """Compare recorded columns, and a one-step site alignment as a sensitivity check."""
    cut = int(x["t"])
    serial = int(x["serial_tick"])
    accepted = int(x["second_rx"])
    check(
        cut == sched["t"]
        and int(x["first_up_cid"]) == sched["up"]
        and cut <= accepted < serial
        and int(x["second_sent_proposal"]) == sched["subsequent_sent_proposal"],
        "original chronology",
    )
    z = measure.states(f)[c["origin_step"] :]
    t, rx, end = 5 * cut, 5 * accepted, 5 * serial
    goal = np.asarray(effective(c, cut)[0])
    check(np.array_equal(goal, effective(c, serial)[0]), "moving goal within exposure")
    # 25 samples ending at the cut. The registered diagnostic used same-row TCP and cube.
    a = z[t - 24 : t + 1]
    d = 1000 * (a[:, 15:18] - a[:, 49:52])
    length = norm(d)
    i = int(np.argmin(length))
    aligned = 1000 * (z[t - 23 : t + 2, 15:18] - a[:, 49:52])
    check(abs(length[i] - float(x["true_near"])) < 1e-6, "3D distance")
    # Pure decomposition of the measured distance. No virtual object poses.
    above = d[:, 2]
    xy = norm(d[:, :2])
    req = np.sqrt(np.maximum(0, 80**2 - above**2))
    path = z[t : end + 1]
    drift = norm(path[:, 49:51] - z[t, 49:51]) * 1000
    err = norm(path[:, 49:51] - goal) * 1000
    speed = norm(path[:, 56:59]) * 1000
    st = (path[:, 59] == 0) & ((path[:, 61].astype(int) & 4) != 0) & (speed < 15) & (err > 15)
    actual = path[rx - t :]
    shift = norm(actual[:, 15:18] - actual[0, 15:18]) * 1000
    # Distinguish work already done from a theoretical time saving.
    return dict(
        key,
        tick=cut,
        original_at42=x["physical"],
        shadow=x["P11"],
        trend=x["trend"],
        early_active=x["active"],
        off200=x["off_200ms"],
        exit50=x["true_exit_50ms"],
        true_xy_mm=float(err[0]),
        nearest_ms=2 * (t - 24 + i),
        distance_mm=float(length[i]),
        distance_aligned_mm=float(norm(aligned).min()),
        horizontal_mm=float(xy[i]),
        signed_height_mm=float(above[i]),
        horizontal_needed_mm=float(req[i]),
        min_horizontal_margin_mm=float(np.min(xy - req)),
        peak_vertical_mm=float(abs(above).max()),
        through_serial_outside=bool(st.all()),
        max_xy_drift_mm=float(drift.max()),
        peak_speed_mm_s=float(speed.max()),
        active_to_offer_ms=10 * (cut - sched["active"]),
        idle_to_offer_ms=10 * (cut - sched["free"]),
        offer_to_rx_ms=(rx - t) * 2,
        rx_to_serial_ms=(end - rx) * 2,
        serial_xy_mm=float(err[-1]),
        serial=x["serial"],
        second_up_tcp_arc_mm=float(norm(np.diff(actual[:, 15:18], axis=0)).sum() * 1000),
        second_up_gain_z_mm=float(1000 * (z[end, 17] - z[rx, 17])),
        second_up_peak_shift_mm=float(shift.max()),
        second_rx_wrist_mm=float(retreat.wrist(z[rx : rx + 1])[0]),
        serial_wrist_mm=float(retreat.wrist(z[end : end + 1])[0]),
    )


def phases(key, r, record):
    p = record["tick"]
    end = p + (record["offer_to_rx_ms"] + record["rx_to_serial_ms"]) // 10
    first = p + record["offer_to_rx_ms"] // 10
    trace = r["policy"]["trace"]
    verify = next(t for t, n in trace if p <= t <= end and n == "VERIFY_TERMINAL")
    sent = [
        (q["tick"], q["packet"][6])
        for q in r["proposals"]
        if p <= q["tick"] < end
        and q["phase"] == "RETRACT"
        and q["packet"][0] == 1
        and q["state"] == "sent"
    ]
    check(sent and sent[0][0] <= first <= verify <= end, "missing up or verify")
    return dict(
        key,
        original=r["policy"]["final_phase"],
        tick=p,
        shadow=record["shadow"],
        proposal_to_accepted_ms=10 * (first - p),
        actual_up_commands=len(sent),
        first_duration_ms=1000 * sent[0][1],
        second_rx_to_verify_ms=10 * (verify - first),
        verify_start_ms=10 * verify,
        verify_to_serial_ms=10 * (end - verify),
        serial_ms=10 * end,
    )


def route(key, f, r, c, record):
    # Log the observed body-frame factors at the first cut and the actual D1 decisions.
    # The object is the target for regrasp. The station goal is the target after relift.
    start = record["tick"]
    d = [
        u
        for u in r["policy"]["decisions"]
        if u["tick"] >= start
        and u["point"] in ("D1_station_b", "D1_recover_b", "refusal", "D3_recover_b", "verify")
    ]
    pts = [dict(tick=start, point="cut")]
    accepted = start + record["offer_to_rx_ms"] // 10
    if accepted - start > 100:
        pts.append(dict(tick=start - record["idle_to_offer_ms"] // 10, point="later_idle"))
    pts.extend(d)
    views = frames(f, c, r, max(x["tick"] for x in pts))
    for q in pts:
        t = q["tick"]
        v = views[t]
        row = v.row
        cs, sn = math.cos(row[42]), math.sin(row[42])

        def body(pt, cs=cs, sn=sn, row=row):
            dx, dy = pt[0] - row[15], pt[1] - row[16]
            return 1000 * (dx * cs + dy * sn), 1000 * (dy * cs - dx * sn)

        g = effective(c, t)[0]
        dx, dy = body(row[30:32])
        gx, gy = body(g)
        if q["point"].startswith("D1_"):
            a, b = (dx, dy) if q["point"] == "D1_recover_b" else (gx, gy)
            check(
                abs(1000 * q["dy_m"] - abs(b)) < 0.051 and abs(1000 * q["dx_m"] - a) < 0.051,
                "body target",
            )
        yield dict(
            key,
            tick=t,
            point=q["point"],
            decision=q.get("choice"),
            reason=q.get("reason"),
            source=v.source_tick,
            remaining_ms=42000 - 10 * t,
            need_ms=round(1000 * q["t_need"]) if "t_need" in q else None,
            observed_obj_y_mm=1000 * row[31],
            goal_y_mm=1000 * g[1],
            base_y_mm=1000 * row[16],
            heading_deg=math.degrees(row[42]),
            observed_obj_dx_mm=dx,
            observed_obj_dy_mm=dy,
            target_dx_mm=gx,
            target_dy_mm=gy,
            recorded_walk_destination=next(
                (
                    b["dest"]
                    for b in r["policy"]["decisions"]
                    if b["tick"] == t and b["point"].startswith("walk:")
                ),
                None,
            ),
        )


def run(out):
    obs = {x["run_id"]: x for x in rows(REPORT / "monitor/opportunities.csv") if x["t"] != "NA"}
    clock, cut, parts, legs = [], [], [], []
    for key, f, c, r, _ in population():
        try:
            case = census(key, f, r, c)
            clock.append(case)
            if key["run_id"] in obs:
                sample = measured(key, f, c, obs[key["run_id"]], case)
                cut.append(sample)
                parts.append(phases(key, r, sample))
                if key["group"] == "39G0":
                    legs.extend(route(key, f, r, c, sample))
        except Exception as ex:
            raise RuntimeError((key["group"], key["order"])) from ex
    check(len(clock) == 98 and len(cut) == len(obs) == 27, "missing cases")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    csvfile(out / "timing.csv", clock)
    csvfile(out / "geometry.csv", cut)
    csvfile(out / "segments.csv", parts)
    csvfile(out / "routes.csv", legs)


if __name__ == "__main__":
    run(sys.argv[1])
