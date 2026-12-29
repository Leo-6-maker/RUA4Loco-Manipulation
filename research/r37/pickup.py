"""First-grasp safety audit. Reads immutable trajectories, never integrates.

This is an additional post-stop diagnostic, outside the registered endpoint.
No table-B thresholds are applied to a grip. Production policy and adjudication
modules receive none of the measured contact or reference values.
"""

import argparse
import math
import os
import struct
from pathlib import Path

import numpy as np

from research.r36_j1_results.review.geometry import Geometry, dr, rot, seg
from research.r36b.vision import VisionStream

from . import island
from .records import REPORT, ROOT, check, csvfile, data, rows, save, sha
from .retreat import SCENE, SCENE_DIGEST
from .trace import splines


def sources():
    assets = ("states.bin", "events.csv", "targets.csv", "ticks.bin", "markers.csv")
    for stage in ("V", "D", "J1", "R34"):
        if stage == "R34":
            root = Path(os.environ["R34"]) / "confirm34_deployable"
            index = data(REPORT / "retrospective/r34_inputs.json")
            ref = ROOT / "research/r34/results/confirm34_deployable_ledger.csv"
            check(
                index["ledger.csv"]
                == sha(root / "ledger.csv")
                == "079516885b9ad43fa897af0dacd94e6bfc21c30fbed36d1f6d93933a09d692e8"
                and sha(ref) == "946b3bc33468b1b60ff31315e3581ddffdce219f9a2e4a74180cd72e5f9c71a5"
                and (root / "ledger.csv").read_bytes().replace(b"\r\n", b"\n") == ref.read_bytes(),
                "R34 source",
            )
            for h in rows(REPORT / "retrospective/r34.csv"):
                name = h["name"]
                p = root / name
                check(
                    all(
                        sha(p / f) == index[name + "/" + f]
                        for f in [*assets, "agent_report.json", "scenario.json"]
                    ),
                    "R34 provenance",
                )
                scenario = data(p / "scenario.json")
                yield (
                    dict(
                        cohort=stage,
                        name=name,
                        arm="H1",
                        template=h["family"],
                        shift=scenario["shift"],
                    ),
                    p,
                    None,
                    data(p / "agent_report.json")["trace"],
                )
            continue
        if stage == "J1":
            root = Path(os.environ["RAW"])
            n = 22
            expect = "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182"
        else:
            root = island.target(stage)
            meta = data(REPORT / stage / "stage.json")
            n = meta["started"]
            expect = meta["batch"]
        check(sha(root / "batch-seal.json") == expect, "unsealed stage")
        source = data(root / "batch-seal.json")
        files = source if stage == "J1" else source["files"]
        check(sha(root / "assigned.json") == files["assigned.json"], "wrong high-level source")
        for c in data(root / "assigned.json")[:n]:
            q = c["order"]
            p = root / c["run_id"]
            if stage == "J1":
                key = f"checked-{q:03d}.json"
                check(sha(root / key) == files[key], "J1 prefix")
                expected = data(root / key)["files"]
            else:
                expected = {
                    f: files[p.name + "/" + f] for f in [*assets, "record.json", "feed.bin"]
                }
            check(
                all(sha(p / f) == expected[f] for f in [*assets, "record.json", "feed.bin"]),
                "different measured pack",
            )
            raw = data(p / "record.json")
            label = dict(
                cohort=stage,
                name=f"{stage}-{q:02d}",
                block_id=c["block_id"],
                arm=c["arm"],
                template=c["template"],
                shift=c["shift"],
                delay_ms=c["delay_ms"],
            )
            yield label, p, (c, raw), raw["policy"]["trace"]


def gap(g, x, table="a"):
    """Vectorized capsule-to-A distance; independent cross-check uses exact breakpoints."""
    a, b, radius = g.capsules[6]
    r = x[:, 18:27].reshape(-1, 3, 3)
    start = x[:, 15:18] + r @ (a - g.site)
    axis = r @ (b - a)
    lo, hi = np.zeros((len(x), 1)), np.ones((len(x), 1))
    box = g.tables[table]
    for _ in range(34):
        t = (lo + hi) * 0.5
        p = start + t * axis
        left = ((p - np.clip(p, *box)) * axis).sum(1, keepdims=True) < 0
        lo, hi = np.where(left, t, lo), np.where(left, hi, t)
    return 1000 * (np.linalg.norm(p - np.clip(p, *box), axis=1) - radius)


def inspect_frame(g, s, k):
    """Check the row time offset of the frozen recorder; no extrapolation."""
    p = s[k, 15:18]
    a = s[k, 18:27].reshape(3, 3)
    poses = g.fk(s[k - 1, 8:15], s[k, 27:33])
    o, r = poses[-1]
    check(
        np.linalg.norm(o + r @ g.site - p) < 1e-10 and np.linalg.norm(r - a) < 1e-10,
        "inconsistent joint and TCP clocks",
    )
    box = g.tables["a"]
    d = {}
    for link, (a, b, rad) in sorted(g.capsules.items()):
        pos, u = poses[link]
        sep, t = seg(pos + u @ a, pos + u @ b, box)
        d[f"link{link}_mm"] = 1000 * (sep - rad)
        if link == 6:
            centre = pos + u @ (a + (b - a) * t)
            d["fraction"] = t
            d["closest_x_mm"], d["closest_y_mm"], d["closest_z_mm"] = np.clip(centre, *box) * 1000
    for j, (v, axis, h) in enumerate(g.pads):
        center = p + r @ (v + axis * s[k - 2, 45 + j])
        vertex = center - r @ (np.sign(r[2]) * h)
        # Vertical gap at the lowest vertex. Not a contact label.
        d[f"pad{j + 1}_z_mm"] = 1000 * (vertex[2] - box[1][2])
        d[f"pad{j + 1}_over_A"] = bool(np.all(dr(vertex, box)[:2] == 0))
    return d


def through(folder, bundle, until):
    """Only frames observed up to and including the archived transition."""
    c, r = bundle
    v = VisionStream(c["vision_seed"])
    out = {}
    for x, obs in zip(
        struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes()), r["vision"], strict=True
    ):
        frame = v.push(x[:-1], x[-1], obs["visible_ns"])
        check(frame.audit() == obs, "early observation")
        if frame.protected:
            break
        out[frame.tick] = frame.row
        if frame.tick >= until:
            break
    return out


def submitted(s, raw, views, start, enter, bind, opening, descending, events):
    """Confirm the common G1 public target and independent XYZ reconstruction."""
    p0 = next(
        a
        for a in raw["proposals"]
        if int(a["packet"][1]) == int(opening["id"]) and a["state"] == "sent"
    )
    y = views[p0["tick"]]
    z = y[32] + (0.011 if abs(rot(np.array(y[48:52]))[2, 2]) < 0.55 else 0.009)
    target = np.array([*y[30:32], min(0.538, max(0.530, z))])
    rows_ = []
    estimate = last = None
    for move in descending:
        cid = int(move["id"])
        a = next(x for x in raw["proposals"] if int(x["packet"][1]) == cid and x["state"] == "sent")
        t = a["tick"]
        v = views[t]
        err = target - np.array(v[8:11])
        c, sn = math.cos(v[42]), math.sin(v[42])
        ex = err[0] * c + err[1] * sn
        ey = err[1] * c - err[0] * sn
        dx = ex * (2.8 if ex >= 0 else 1.8)
        dy = ey * 2.65
        vec = np.array([c * dx - sn * dy, sn * dx + c * dy, err[2] * 1.45])
        vec *= 0.14 / max(0.14, np.linalg.norm(vec))
        check(np.max(abs(vec - np.array(a["packet"][3:6]))) < 1e-10, "different G1 target or delta")
        k, z0, z1 = bind[cid]
        check(
            abs(s[start + 5 * t, 17] - v[10]) < 1e-10 and k >= start + 5 * t, "proposal chronology"
        )
        if estimate is None:
            estimate = 1000 * v[10]
        estimate += vec[2] * 1000
        rows_.append(
            dict(
                cid=cid,
                proposed_tick=t,
                bind_ms=2 * (k - start),
                issued_dz_mm=vec[2] * 1000,
                proposed_z_mm=1000 * v[10],
                received_z_mm=s[k, 17] * 1000,
                visible_drop_mm=None if last is None else last - 1000 * v[10],
                estimated_end_mm=estimate,
                reference_start_mm=z0,
                reference_end_mm=z1,
                duration_ms=1000 * a["packet"][6],
                site_to_endpoint_mm=1000 * s[k, 17] - z1,
            )
        )
        last = 1000 * v[10]
    extra = dict(
        acquire_tick=p0["tick"],
        target_x_mm=1000 * target[0],
        target_y_mm=1000 * target[1],
        target_z_mm=1000 * target[2],
    )
    if enter is not None:
        f = views[enter]
        active = {
            int(a["packet"][1])
            for a in raw["proposals"]
            if a["tick"] < enter
            and a["phase"] == "DESCEND_GRASP"
            and a["packet"][0] == 1
            and a["state"] == "sent"
        }
        accepted = {int(m["id"]) for m in descending}
        busy = {int(e["id"]) for e in events if e["event"] == "busy" and int(e["id"]) in active}
        check(
            active == accepted | busy and not accepted & busy and len(active) <= 6,
            "first grasp submission lifecycle",
        )
        extra.update(sent_motion_count=len(active), busy_count=len(busy))
        error = 1000 * np.linalg.norm(target - np.array(f[8:11]))
        extra.update(
            transition_error_mm=error,
            arm_busy=int(f[7]),
            nonbusy_met_tolerance=bool(not f[7] and error <= 6),
            transition_cause="within_tol" if error <= 6 else "iteration_cap",
        )
        check(not f[7] and (error <= 6 or len(active) == 6), "unexplained CLOSE_GRIP entry")
    return rows_, extra


def dissect(g, label, p, bundle, trace):
    stops = [z for z in rows(p / "markers.csv") if z["event"].startswith("SAFETY_STOP:")]
    ori = [int(z["step"]) for z in rows(p / "markers.csv") if z["event"] == "origin"]
    if not ori:
        check(
            len(stops) == 1
            and stops[0]["event"] == "SAFETY_STOP:overdue_solve"
            and not rows(p / "events.csv"),
            "unobserved task origin",
        )
        return dict(label, entered=False, alarm_before_origin=stops[0]["event"]), [], [], None
    (origin,) = ori
    s, bind = splines(p)
    events = rows(p / "events.csv")
    first = next(t for t, name in trace if name == "DESCEND_GRASP")
    opened = next(e for e in events if e["event"] == "grip" and float(e["grip"]) >= 0.035)
    enter = next((t for t, name in trace if name == "CLOSE_GRIP"), None)
    closed = next((e for e in events if e["event"] == "grip" and float(e["grip"]) < 0.020), None)
    check((closed is None) == (enter is None), "first close mismatch")
    close = None if not closed else int(closed["step"])
    onset = None if enter is None else origin + enter * 5
    after = next(
        (
            int(e["step"])
            for e in events
            if close and int(e["step"]) > close and e["event"] == "submit"
        ),
        len(s),
    )
    descending = [
        e
        for e in events
        if e["event"] == "submit" and int(e["tick"]) >= first and int(e["step"]) < (close or len(s))
    ]
    start = int(descending[0]["step"])
    end = int(descending[-1]["step"])
    last = after - 1
    pre = bind[int(descending[0]["id"])][1]
    tail = bind[int(descending[-1]["id"])][2]
    expected = 1000 * sum(float(e["dz"]) for e in descending)
    check(start <= end <= last and abs(tail - pre - expected) < 1e-7, "interrupted anchor sequence")
    stop = next((e for e in stops if int(e["step"]) == after), None)
    if stop:
        check(
            stop["event"] == "SAFETY_STOP:table_collision"
            and after == len(s)
            and int(events[-1]["step"]) == after
            and events[-1]["event"] == "safety_stop:table_collision",
            "non-table stop",
        )
    arr = gap(g, s[start - 10 : after])
    smallest = start + int(np.argmin(arr[10:]))

    def wrist(k):
        check(start - 10 <= k < after, "outside mobile trace")
        return float(arr[k - start + 10])

    for k in {start, end, smallest, last, close, onset} - {None}:
        calc = inspect_frame(g, s, k)
        check(abs(calc["link6_mm"] - wrist(k)) < 1e-7, "wrist cross-check")
    a, b = g.tables["a"]
    check(
        np.all(s[start:last, 49:51] >= a[:2]) and np.all(s[start:last, 49:51] <= b[:2]), "not on A"
    )
    dual = np.flatnonzero(s[start:after, 59] == 3)

    def relative(k):
        return None if k is None else 2 * (int(k) - origin)

    row = dict(
        label,
        entered=True,
        t_probe_ms=relative(start),
        n_descent=len(descending),
        anchor_mm=pre,
        net_command_down_mm=pre - tail,
        absolute_down_mm=-1000 * sum(min(0, float(e["dz"])) for e in descending),
        start_tcp_mm=1000 * s[start, 17],
        last_bind_ms=relative(end),
        last_dz_mm=1000 * float(descending[-1]["dz"]),
        last_end_ms=relative(end) + round(1000 * float(descending[-1]["dur"])),
        ref_end_mm=tail,
        last_bind_tcp_mm=1000 * s[end, 17],
        last_bind_wrist_mm=wrist(end),
        max_descent_debt_mm=max(
            1000 * s[k, 17] - q for k, _, q in [bind[int(e["id"])] for e in descending]
        ),
        close_transition_ms=relative(onset),
        close_rx_ms=relative(close),
        first_dual_ms=None if len(dual) == 0 else relative(start + dual[0]),
        min_wrist_mm=wrist(smallest),
        min_wrist_ms=relative(smallest),
        last_ms=relative(last),
        last_tcp_z_mm=1000 * s[last, 17],
        last_wrist_mm=wrist(last),
        last_pad=int(s[last, 59]),
        last_support=int(s[last, 61]),
        last_mean_slide_mm=500 * sum(s[last, 45:47]),
        first_lift_rx_ms=relative(after) if after < len(s) else None,
        stop=bool(stop),
        stop_ms=relative(after) if stop else None,
    )
    proposals = []
    if bundle:
        views = through(p, bundle, enter if enter is not None else (last - origin) // 5)
        ps, extra = submitted(s, bundle[1], views, origin, enter, bind, opened, descending, events)
        row.update(extra)
        proposals = [dict(label, **x) for x in ps]
    if onset is not None:
        check(end <= onset <= close <= last, "handoff chronology")
        row.update(
            wrist_at_decision_mm=wrist(onset),
            tcp_at_decision_mm=s[onset, 17] * 1000,
            clearance_loss_prev_20ms=wrist(onset - 10) - wrist(onset),
            tcp_down_prev_20ms=1000 * (s[onset - 10, 17] - s[onset, 17]),
            clearance_loss_prev_10ms=wrist(onset - 5) - wrist(onset),
            tcp_down_prev_10ms=1000 * (s[onset - 5, 17] - s[onset, 17]),
            clearance_loss_next_48ms=wrist(onset) - wrist(onset + 24)
            if onset + 24 <= last
            else None,
            wrist_at_close_mm=wrist(close),
            tcp_at_close_mm=1000 * s[close, 17],
            drop_after_rx_48ms=1000 * (s[close, 17] - s[close + 24, 17])
            if close + 24 <= last
            else None,
            wrist_after_rx_48ms=wrist(close + 24) if close + 24 <= last else None,
            min_wrist_after_rx_mm=min(wrist(k) for k in range(close, last + 1)),
            min_wrist_after_decision_mm=min(wrist(k) for k in range(onset, last + 1)),
            min_tcp_after_decision_mm=1000 * min(s[onset:after, 17]),
        )
    # At the alarm the recorder omits qpos and the contact IDs. The FK bounds
    # use the last recorded base sample (pre-integration of the previous step).
    alarm = None
    if stop:
        obs = inspect_frame(g, s, last)
        bounds = g.envelope(s[last, 8:15])
        alarm = dict(
            label,
            **obs,
            step=last,
            alarm=after,
            relative_ms=relative(after),
            body_id=None,
            B_bound_mm=bounds["b"],
            A_coarse_bound_mm=bounds["a"],
            nearest_ID_unknown=True,
            adhoc_prediction=False,
        )
    # Preserve a small event-centred series, not a full robot trajectory.
    timepoints = {
        start,
        end,
        smallest,
        last,
        close,
        onset,
        *[int(e["step"]) for e in descending],
    } - {None}
    late = onset if onset is not None else last
    for j in range(max(start, late - 50), min(late + 101, last + 1), 5):
        timepoints.add(j)
    if stop:
        timepoints.update(range(max(start, last - 60), last + 1))
    series = []
    for q in sorted(timepoints):
        series.append(
            dict(
                label,
                time_ms=relative(q),
                from_decision_ms=2 * (q - onset) if onset is not None else None,
                tcp_z_mm=s[q, 17] * 1000,
                base_z_mm=s[q - 1, 10] * 1000,
                wrist_mm=wrist(q),
                pad_mask=int(s[q, 59]),
                support_mask=int(s[q, 61]),
                slide_mm=(s[q - 2, 45] + s[q - 2, 46]) * 500,
                normal_N=s[q, 60],
                object_z_mm=s[q, 51] * 1000,
            )
        )
    return row, proposals, series, alarm


def audit(dest):
    check(sha(SCENE) == SCENE_DIGEST, "wrong scene")
    g = Geometry(SCENE)
    stats, actions, short, alarms = [], [], [], []
    for label, p, bundle, t in sources():
        try:
            summary, commands, samples, notice = dissect(g, label, p, bundle, t)
        except Exception as exc:
            raise RuntimeError(label["name"]) from exc
        stats.append(summary)
        actions.extend(commands)
        short.extend(samples)
        if notice is not None:
            alarms.append(notice)
        if len(stats) % 10 == 0:
            print("checked", len(stats), flush=True)
    check(len(stats) == 32 + 17 + 22 + 48, "omitted assignment")
    dest.mkdir(parents=True, exist_ok=False)
    csvfile(dest / "first_pick.csv", stats)
    csvfile(dest / "commands.csv", actions)
    csvfile(dest / "samples.csv", short)
    save(dest / "alarms.json", alarms)
    print(len(stats), len(actions), len(short), len(alarms))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("dest", type=Path)
    audit(ap.parse_args().dest)
