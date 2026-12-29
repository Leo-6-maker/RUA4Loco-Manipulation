"""Read-only negative controls for the reference-budget hypothesis.

The kinematic split is an identity on two measured poses. Its terms are not
separately actuated causal effects. No plant import, writes or integration.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import numpy as np

from research.r36_j1_results import measure
from research.r36_j1_results.review.geometry import Geometry, rot

from .records import REPORT, ROOT, check, csvfile, data, rows, save, sha
from .retreat import SCENE, SCENE_DIGEST, evaluate, wrist
from .trace import splines


def pose(geo, s, k):
    p = s[k, 15:18]
    R = s[k, 18:27].reshape(3, 3)
    b = s[k - 1, 8:15]
    fk, orientation = geo.fk(b, s[k, 27:33])[-1]
    check(
        np.linalg.norm(fk + orientation @ geo.site - p) < 1e-10
        and np.linalg.norm(orientation - R) < 1e-10,
        "historical encoder clock",
    )
    g, f = geo.wrist(p, R)
    return p, R, b, g, f


def partition(geo, s, j, k):
    """Vertical displacement of the *same* material centre at both times.

    The closest point need not be the same. The extra term is measured by
    evaluating the final segment parameter on the initial capsule as well.
    """
    p0, A, b0, g0, f0 = pose(geo, s, j)
    p1, B, b1, g1, f1 = pose(geo, s, k)
    a, b, r = geo.capsules[6]
    local = a + (b - a) * f1 - geo.site
    u = p0 + A @ local
    v = p1 + B @ local
    box = geo.tables["b"]
    start = (np.linalg.norm(u - np.clip(u, *box)) - r) * 1000
    P, Q = rot(b0[3:]), rot(b1[3:])
    u_rel = P.T @ (u - b0[:3])
    v_rel = Q.T @ (v - b1[:3])
    base = 1000 * (b1[2] - b0[2])
    turning = 500 * ((Q - P) @ (v_rel + u_rel))[2]
    arm = 500 * ((Q + P) @ (v_rel - u_rel))[2]
    slide = start - g0
    edge = g1 - start - 1000 * (v[2] - u[2])
    err = float(g1 - g0 - arm - base - turning - slide - edge)
    check(abs(err) < 1e-8 and slide >= -1e-7, "nonadditive clearance decomposition")
    return dict(
        wrist_start_mm=float(g0),
        wrist_mm=float(g1),
        t0_fraction=float(f0),
        min_fraction=float(f1),
        tcp_change_mm=1000 * float(p1[2] - p0[2]),
        base_height_mm=float(base),
        attitude_mm=float(turning),
        arm_relative_mm=float(arm),
        closest_point_mm=float(slide),
        edge_mm=float(edge),
        accounting_error_mm=err,
    )


def segment(geo, s, ev, start, end, origin, knot, info):
    # end is exclusive. No synthesized sample at the alarm.
    lo, first, last = knot
    check(lo == start and start < end <= len(s), "invalid drive span")
    x = s[start:end]
    gap = wrist(x)
    k = start + int(gap.argmin())
    split = partition(geo, s, start, k)
    check(abs(split["wrist_mm"] - float(gap.min())) < 1e-7, "capsule check")
    timing = 2 * (start - origin)
    alarm = next(
        (a["event"] for a in ev if int(a["step"]) == end and "safety_stop:" in a["event"]), None
    )
    row = dict(
        info,
        up_ms=timing,
        anchor_mm=first,
        endpoint_mm=last,
        margin_mm=last - 1000 * float(x[0, 17]),
        up_duration_seen_ms=2 * (end - start),
        min_after_ms=2 * (k - start),
        min_at_ms=2 * (k - origin),
        up_min_tcp_mm=1000 * float(x[:, 17].min()),
        open_contact_ms=2 * int((x[:, 59] != 0).sum()),
        alarm=alarm,
        **split,
    )
    if len(x) > 77:
        row.update(
            {"at154_" + key: value for key, value in partition(geo, s, start, start + 77).items()}
        )
    # Exact samples every 20 ms, plus decisive frames. No joint animation.
    trail = []
    for i in sorted({0, k - start, min(77, len(x) - 1), len(x) - 1, *range(0, len(x), 10)}):
        y = x[i]
        trail.append(
            dict(
                info,
                ms=2 * i,
                gap_mm=float(gap[i]),
                tcp_z_mm=1000 * float(y[17]),
                relative_ms=timing + 2 * i,
                base_z_mm=1000 * float(s[start + i - 1, 10]),
                pad=int(y[59]),
                b_support=bool(int(y[61]) & 4),
                normal_N=float(y[60]),
            )
        )
    return row, trail


def after(events, j, n):
    return min(
        [int(e["step"]) for e in events if int(e["step"]) > j and e["event"] != "busy"] + [n]
    )


def historical(geo):
    """Whole noisy H1 cohort. No cherry picking of successful long descents."""
    root = Path(os.environ["R34"]) / "confirm34_deployable"
    ref = ROOT / "research/r34/results/confirm34_deployable_ledger.csv"
    check(
        sha(ref) == "946b3bc33468b1b60ff31315e3581ddffdce219f9a2e4a74180cd72e5f9c71a5"
        and ref.read_text() == (root / "ledger.csv").read_text(),
        "different R34 ledger",
    )
    led = [r for r in rows(ref) if r["arm"] == "H1"]
    check(
        len(led) == 48 and all(r["skill"] == "G1" and r["obs_mode"] == "deployable" for r in led),
        "cohort mismatch",
    )
    index = {"ledger.csv": sha(root / "ledger.csv")}
    tall, series, recounts = [], [], []
    for r in led:
        name = r["id"]
        p = root / name
        for asset in (
            "events.csv",
            "markers.csv",
            "states.bin",
            "ticks.bin",
            "targets.csv",
            "agent_report.json",
            "scenario.json",
        ):
            index[name + "/" + asset] = sha(p / asset)
        scenario = data(p / "scenario.json")
        hist = data(p / "agent_report.json")
        tr = hist["trace"]
        family = r["family"][:2]
        public = scenario["public_task"]
        schedule = [(0, tuple(public["slot_b_xy"]))]
        if "slot_shift_tick" in public:
            schedule.append((5 * public["slot_shift_tick"], tuple(public["slot_shift_xy"])))
        check(
            scenario["id"] == name
            and schedule == measure.goals(family)
            and hist["claimed_success"] == (r["claimed_success"] == "True"),
            "R34 record mismatch",
        )
        markers = rows(p / "markers.csv")
        origins = [int(z["step"]) for z in markers if z["event"] == "origin"]
        if not origins:
            # Confirm pre-task protection from the physical markers, even if the
            # agent never received a frame. Do not manufacture the task clock.
            check(
                int(r["rc"]) == 2
                and not rows(p / "events.csv")
                and markers[-2]["event"] == r["stop_reason"] == "SAFETY_STOP:overdue_solve"
                and int(markers[-2]["step"]) == (p / "states.bin").stat().st_size // 512,
                "missing origin",
            )
            recounts.append(
                dict(
                    name=name,
                    family=family,
                    seed=int(r["seed_idx"]),
                    declared=hist["claimed_success"],
                    old_physical=r["physical_success"] == "True",
                    at42=False,
                    exit42=False,
                    both=False,
                    alarm=True,
                    last_phase=r["final_phase"],
                    pre_origin_stop=markers[-2]["event"],
                    end_steps=0,
                )
            )
            continue
        (origin,) = origins
        post, ev, _, ended, stops = measure.extract(p, origin)
        check(len(post) == int(r["n_post_steps"]), "R34 frame total")
        facts, _, _ = measure.endpoint(post, ev, schedule, stops, ended, int(r["rc"]))
        out = evaluate(post, ev, facts)
        things = dict(
            name=name,
            family=family,
            seed=int(r["seed_idx"]),
            declared=hist["claimed_success"],
            old_physical=r["physical_success"] == "True",
            at42=facts["at42"],
            exit42=out["measured_exit42"],
            both=out["delivered_exit42"],
            collision=facts["collision"],
            alarm=facts["safety_stop"],
            last_phase=r["final_phase"],
            end_steps=len(post),
            valid_release=facts["last_chain"],
            tail_xy_mm=facts["max_xy_mm"],
            tail_speed_mm_s=facts["max_speed_mm_s"],
            last_open_ms=facts["last_open_ms"],
            tail_gap_mm=out["tail_min_wrist_mm"],
            tail_tcp_mm=out["tail_min_tcp_object_mm"],
            tail_rise_mm=out["tail_min_rise_mm"],
            exit_confirmed_ms=out["exit_confirmed_ms"],
        )
        recounts.append(things)
        phase = [(origin + 5 * k, label) for k, label in tr]
        if not any(label == "DESCEND_PLACE" for _, label in phase):
            continue
        s, binding = splines(p)
        starts = [j for j, (_, label) in enumerate(phase) if label == "DESCEND_PLACE"]
        for ii, j in enumerate(starts):
            if j + 2 >= len(phase) or [t for _, t in phase[j + 1 : j + 3]] != [
                "RELEASE",
                "RETRACT",
            ]:
                continue
            k = phase[j + 2][0]
            z = next((t for t in binding if binding[t][0] >= k), None)
            stop = phase[j + 3][0] if j + 3 < len(phase) else len(s)
            if z is None or binding[z][0] >= stop:
                continue
            n = sum(phase[j][0] <= t < phase[j + 1][0] for t, _, _ in binding.values())
            up = binding[z][0]
            base = dict(cohort="R34", name=name, segment=ii + 1, cid=z, n_down=n)
            m, v = segment(geo, s, ev, up, after(ev, up, len(s)), origin, binding[z], base)
            tall.append(m)
            if n >= 5 or m["margin_mm"] <= 0 or m["alarm"]:
                series.extend(v)
    return index, tall, series, recounts


def earlier(geo):
    root = Path(os.environ["RAW"])
    cells = data(root / "assigned.json")
    seal = data(root / "batch-seal.json")
    check(
        sha(root / "batch-seal.json")
        == "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182",
        "foreign J1",
    )
    output, trail = [], []
    for row in rows(REPORT / "g0/placements.csv"):
        order = int(row["order"])
        c = cells[order - 1]
        folder = root / c["run_id"]
        files = data(root / f"checked-{order:03}.json")["files"]
        check(
            sha(root / f"checked-{order:03}.json") == seal[f"checked-{order:03}.json"]
            and all(
                sha(folder / key) == files[key]
                for key in ("events.csv", "states.bin", "ticks.bin", "targets.csv")
            ),
            "changed J1",
        )
        ev = rows(folder / "events.csv")
        raw, bind = splines(folder)
        cid = int(row["up_id"])
        j = bind[cid][0]
        base = dict(
            cohort="J1",
            name=f"J1-{order:02}",
            segment=int(row["attempt"]),
            cid=cid,
            n_down=int(row["n"]),
        )
        m, v = segment(geo, raw, ev, j, after(ev, j, len(raw)), c["origin_step"], bind[cid], base)
        check(
            abs(m["margin_mm"] - float(row["actual_margin_mm"])) < 1e-7
            and abs(m["wrist_mm"] - float(row["wrist_min_mm"])) < 1e-7,
            "G0 disagreement",
        )
        output.append(m)
        if order in (19, 21, 22, 13) or int(row["n"]) >= 5:
            trail.extend(v)
    return output, trail


def main(dest):
    check(sha(SCENE) == SCENE_DIGEST, "unregistered geometry")
    geo = Geometry(SCENE)
    assets, rows34, series34, tasks = historical(geo)
    rows36, series36 = earlier(geo)
    dest.mkdir(exist_ok=False)
    csvfile(dest / "r34.csv", tasks)
    csvfile(dest / "split.csv", rows34 + rows36)
    csvfile(dest / "selected.csv", series34 + series36)
    save(dest / "r34_inputs.json", assets)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    main(cli.parse_args().output)
