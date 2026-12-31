"""Audit physical evidence at every B decision and after each granted recovery."""

import json
import math
import statistics
import sys
from pathlib import Path

import numpy as np

from research.r35b.b13_evidence import restore
from research.r36_j1_results import measure
from research.r37.design import request_for
from research.r37.records import check, csvfile, data, rows, sha

from .camera import reconstruction
from .design import REPORT, matrix, target
from .recovery import TIME_REFUSAL, band


def observations(folder, c, r):
    s = restore(folder, r)
    _, cam = reconstruction(c, request_for(c), r, s)
    out = {}
    for (p, a), v, expected in zip(s.rows, s.visibility_ns, r["vision"], strict=True):
        f = cam.push(p, a, v)
        check(expected == f.audit(), "changed vision")
        if f.row and not f.protected:
            out[f.tick] = f
    return out


def restored(attempts, windows, row, trace, decisions, t, stop, post, cmds):
    """Attribute outcomes only up to the next verification, by receiver clock."""
    rx = [x for x in cmds if x["accepted"] == "1" and 10 * t <= int(x["rx_tick"]) * 10 < 10 * stop]
    a = next((x for x in attempts if 10 * t <= int(x["close_ms"]) < 10 * stop), None)

    def val(k):
        if a is None or a[k] in ("", "NA"):
            return None
        ms = int(a[k])
        return ms if ms <= 10 * stop else None

    close, dual, lift, opened, detached = map(
        val, ("close_ms", "dual_ms", "lift_ms", "open_ms", "detach_ms")
    )
    stable = next(
        (lo * 2 for lo, _ in windows if detached and detached <= lo * 2 <= 10 * stop), None
    )
    time = next((int(x["rx_tick"]) * 10 for x in rx if x["op"] in ("walk", "submit")), None)
    down = next(
        (
            int(x["rx_tick"]) * 10
            for x in rx
            if x["op"] == "submit" and json.loads(x["payload"])[2] < 0
        ),
        None,
    )
    first_walk = next((int(x["rx_tick"]) * 10 for x in rx if x["op"] == "walk"), None)
    shift = next(
        (
            x["tick"]
            for x in decisions
            if t < x["tick"] < stop
            and x["point"] == "D1_station_b"
            and x["choice"] == "base_reposition"
        ),
        None,
    )
    extra = next(
        (
            int(x["rx_tick"]) * 10
            for x in rx
            if shift and x["op"] == "walk" and int(x["rx_tick"]) >= shift
        ),
        None,
    )
    at_end = bool(stop == 4200 and len(post) >= 21000)
    holding = bool(at_end and post[20999, 59] != 0)
    name = next((p for j, p in reversed(trace) if j < stop), None)
    confirmed = row["exit_confirmed_ms"]
    exit = (
        int(confirmed)
        if confirmed not in ("", "NA") and detached and detached < int(confirmed) <= 10 * stop
        else None
    )
    return dict(
        stop_tick=stop,
        phase_before_stop=name,
        move_ms=time,
        walk_ms=first_walk,
        down_ms=down,
        close_ms=close,
        dual_ms=dual,
        relift_ms=lift,
        realign_request=shift,
        realign_walk_ms=extra,
        open_ms=opened,
        detach_ms=detached,
        stable_ms=stable,
        retreat_ms=exit,
        late_grasp=bool(at_end and close and not opened and holding),
        held_end=holding if at_end else None,
        at42_pad=int(post[20999, 59]) if at_end else None,
        to_settled_s=None if not stable else (stable - 10 * t) / 1000,
        to_exit_s=None if not exit else (exit - 10 * t) / 1000,
    )


def inspect(c, rw, dec, attempts, cmds):
    root = target(c["stage"])
    folder = root / c["run_id"]
    checks = root / f"checked-{c['order']:03d}.json"
    check(sha(checks) == rw["checked_sha"], "seal")
    files = data(checks)["files"]
    for key in ("record.json", "states.bin", "feed.bin"):
        check(files[key] == sha(folder / key), "raw block")
    r = data(folder / "record.json")
    frames = observations(folder, c, r)
    s = measure.states(folder)[c["origin_step"] :]
    trace = r["policy"]["trace"]
    decisions = r["policy"]["decisions"]
    times = [
        d
        for d in decisions
        if d["point"] in ("D3_recover_b", "verify") or d.get("reason") == TIME_REFUSAL
    ]
    for j, d in enumerate(times):
        t = d["tick"]
        f = frames[t]
        z = f.row
        target_xy = next(g for k, g in reversed(measure.goals(c["template"])) if k <= 5 * t)

        def error(xy, target_xy=target_xy):
            return 1000 * math.dist(xy, target_xy)

        observed = error(z[30:32])
        true = error(s[t * 5, 49:51])
        dx, dy = z[30] - z[15], z[31] - z[16]
        cs, sn = math.cos(z[42]), math.sin(z[42])
        u, v = cs * dx + sn * dy, -sn * dx + cs * dy
        need = 15.5 if abs(v) > 0.165 or u < 0.36 or u > 0.46 else 10.8
        check(need == d.get("t_need", need), "route geometry")
        earlier = {}
        enter = next(k for k, p in reversed(trace) if k <= t and p == "VERIFY_TERMINAL")
        for k in range(t - 17, t + 1):
            x = frames.get(k)
            if (
                x
                and x.source_tick >= enter
                and k - x.source_tick == 3
                and not x.dropped
                and not x.gap
            ):
                earlier[x.source_tick] = x.row[30:32]
        latest = list(earlier.items())[-5:]
        prev = next(
            ((n, error(xy)) for n, xy in reversed(latest) if n < f.source_tick), (None, None)
        )
        med = (
            error([statistics.median(h[i] for _, h in latest) for i in (0, 1)])
            if len(latest) >= 5
            else None
        )
        core = any(lo <= 5 * t < hi for lo, hi in dec["windows"])
        active = d["point"] == "D3_recover_b"
        kind = "grant" if active else "claim" if d["point"] == "verify" else "refuse"
        route = next(
            (w["choice"] for w in decisions if w["tick"] == t and w["point"] == "D1_recover_b"),
            None,
        )
        stop = times[j + 1]["tick"] if j + 1 < len(times) else 4200
        details = (
            restored(attempts, dec["windows"], rw, trace, decisions, t, stop, s, cmds)
            if active
            else {}
        )
        yield dict(
            stage=c["stage"],
            block=c["block_id"],
            order=c["order"],
            arm=c["arm"],
            event=j + 1,
            kind=kind,
            tick=t,
            remaining_s=(4200 - t) / 100,
            need_s=need,
            route=route,
            exception=bool(active and rw["fork_tick"] == str(t) and rw["arm"] == "REC"),
            in_band=band(need, t),
            source=f.source_tick,
            lag_ticks=f.lag_ticks,
            dropped=f.dropped,
            prev_distinct_source=prev[0],
            previous_xy_mm=prev[1],
            observed_xy_mm=observed,
            recent5_median_xy_mm=med,
            dx_mm=1000 * u,
            dy_mm=1000 * v,
            raw_at_source_mm=error(s[f.source_tick * 5, 49:51]),
            real_xy_mm=true,
            real_speed_mm_s=1000 * float(np.linalg.norm(s[t * 5, 56:59])),
            real_pad=int(s[t * 5, 59]),
            real_b=bool(int(s[t * 5, 61]) & 4),
            passing_window=core,
            claim_ms=rw["claim_ms"],
            at42=rw["at42"],
            delivered_exit42=rw["delivered_exit42"],
            **details,
        )


def events(g):
    folder = REPORT / "groups" / g
    led = rows(folder / "ledger.csv")
    cmd = rows(folder / "commands.csv")
    att = rows(folder / "attempts.csv")
    for c, r, d in zip(
        matrix(g), led, (folder / "decisions.jsonl").read_text().splitlines(), strict=False
    ):
        rid = c["run_id"]
        check(r["run_id"] == json.loads(d)["run_id"] == rid, "order")
        yield from inspect(
            c,
            r,
            json.loads(d),
            [v for v in att if v["run_id"] == rid],
            [x for x in cmd if x["run_id"] == rid],
        )


if __name__ == "__main__":
    csvfile(Path(sys.argv[1]), [v for g in sys.argv[2:] for v in events(g)])
