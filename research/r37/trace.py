"""Join robot time, independent receiver bindings and visible progress after scoring.

Never imported by the policy. Times ending in ms are relative to the task
origin unless explicitly named as elapsed wall intervals.
"""

from __future__ import annotations

import argparse
import math
import os
import statistics
import struct
from collections import Counter
from pathlib import Path

import numpy as np

from research.r36_j1_results.review.geometry import Geometry
from research.r36b.vision import VisionStream

from .records import J1, ROOT, check, csvfile, data, rows, save

PACK = struct.Struct("<52dQ")


def splines(folder):
    """Independent bind from the two event streams. No backfill of rejects."""
    raw = np.memmap(folder / "states.bin", dtype="<f8", mode="r").reshape(-1, 64)
    ticks = np.memmap(folder / "ticks.bin", dtype="<f8", mode="r").reshape(-1, 24)
    drives = {int(t[0]): t for t in ticks}
    knots = np.loadtxt(folder / "targets.csv", delimiter=",", skiprows=1)
    offset = 1
    bind = {}
    for e in rows(folder / "events.csv"):
        kind = e["event"]
        if kind not in ("submit", "cancel"):
            continue
        k = int(e["step"])
        count = 1 if kind == "cancel" else 51
        a, b = knots[offset], knots[offset + count - 1]
        offset += count
        check(
            abs(float(e["sim_time"]) - a[0]) < 1e-7
            and drives[k][6] == count
            and drives[k][7] == a[0]
            and drives[k][8] == b[0]
            and np.array_equal(drives[k][9:12], b[1:4]),
            "unmatched drive",
        )
        if kind == "submit":
            check(abs(b[3] - a[3] - float(e["dz"])) < 1e-10, "actual z")
            bind[int(e["id"])] = (k, a[3] * 1000, b[3] * 1000)
    check(offset == len(knots), "extra knots")
    return raw, bind


def sample_masks(raw, k):
    return dict(
        dual=bool(raw[k, 59] == 3), support=bool(int(raw[k, 61]) & 4), obj_z=raw[k, 51] * 1000
    )


def brief(rows_):
    return dict(n=len(rows_), min=min(rows_), median=statistics.median(rows_), max=max(rows_))


def extract(folder, cell, geo):
    x, bind = splines(folder)
    events = {int(e["id"]): e for e in rows(folder / "events.csv") if int(e["id"])}
    r = data(folder / "record.json")
    gates = data(folder / "gate_evidence.json")["checks"]
    origin = cell["origin_step"]
    feed = list(PACK.iter_unpack((folder / "feed.bin").read_bytes()))
    stream = VisionStream(cell["vision_seed"])
    vis = []
    for packet, obs in zip(feed, r["vision"], strict=True):
        v = stream.push(packet[:-1], packet[-1], obs["visible_ns"])
        check(v.audit() == obs, "input projection")
        vis.append(v)

    def height(k):
        return 1000 * float(x[k, 17])

    def gap(k):
        return float(geo.wrist(x[k, 15:18], x[k, 18:27].reshape(3, 3))[0])

    cmds = []
    lost = []
    stage = 0
    moving = []
    start = None
    episodes = []
    for q in r["proposals"]:
        if not q["packet"][0]:
            continue
        cid = int(q["packet"][1])
        t = q["tick"]
        g = gates[str(cid)]
        check(t == g["proposal_tick"] and q["state"] == g["state"], "unmatched gate")
        tc = g["latest_tick"]
        e = events.get(cid)
        check((e is not None) == (q["state"] == "sent"), "unbound packet")
        if e:
            k = int(e["step"])
            check(
                k == origin + 5 * int(e["tick"])
                and int(e["epoch"]) == g["epoch"] + int(e["event"] == "cancel")
                and int(e["mono_ns"]) >= r["sent"][str(cid)]["send_ns"] >= g["gate_ns"],
                "receipt",
            )
        else:
            k = None
        result = e["event"] if e else "withdrawn"
        v = vis[t].row
        rec = dict(
            order=cell["order"],
            block=cell["block_id"],
            arm=cell["arm"],
            cid=cid,
            phase=q["phase"],
            epoch=g["epoch"],
            proposal=t,
            source=vis[t].source_tick,
            check=tc,
            sent=q["state"] == "sent",
            rx=result,
            gate=g["reason"],
            rx_tick=int(e["tick"]) if e else None,
            write_to_rx_wall_ms=(int(e["mono_ns"]) - g["gate_ns"]) * 1e-6 if e else None,
            check_to_rx_sim_ms=(k - origin - 5 * tc) * 2 if e else None,
            dz_mm=1000 * q["packet"][5],
            tcp_mm=v[10] * 1000,
            check_mm=1000 * feed[tc][10],
        )
        if result in ("withdrawn", "busy"):
            lost.append(rec)
            check(cid not in bind, "rejected but bound")
            continue
        if q["phase"] == "DESCEND_PLACE":
            check(result == "submit", "unknown descent")
            j, a, b = bind[cid]
            check(j == k, "tick")
            if not moving:
                stage += 1
                start = rec["tcp_mm"]
            else:
                check(abs(moving[-1]["end_mm"] - a) < 1e-8, "nonaccumulating spline")
            active = next(
                (
                    i
                    for i in range(tc + 1, len(feed))
                    if feed[i][6] == cid
                    and feed[i][4] == 2
                    and feed[i][5] == g["epoch"]
                    and 0 <= feed[i][1] - feed[i][2] <= 0.025
                    and feed[i][3] >= r["sent"][str(cid)]["send_ns"]
                    and not feed[i][29]
                ),
                None,
            )
            check(active is not None, "missing active ID")
            z = height(k)
            estimate = start + math.fsum([m["dz_mm"] for m in moving] + [rec["dz_mm"]])
            moving.append(
                dict(
                    rec,
                    attempt=stage,
                    index=len(moving) + 1,
                    bind_ms=(j - origin) * 2,
                    seen=active,
                    bind_mm=z,
                    anchor_mm=a,
                    end_mm=b,
                    start_gap_mm=z - a,
                    check_to_bind_mm=z - rec["check_mm"],
                    proxy_end_mm=estimate,
                    error_mm=estimate - b,
                    cap_check_mm=estimate + 140 - rec["check_mm"],
                    actual_cap_at_bind_mm=b + 140 - z,
                    visible_z_mm=1000 * v[32],
                    visible_support_tag=int(v[37]),
                    visible_pad_tag=int(v[36]),
                    visible_xy_mm=1000 * math.dist(v[30:32], q["proposal"]["goal_xy"]),
                    wrist_at_bind_mm=gap(k),
                    **sample_masks(x, k),
                )
            )
        elif moving and q["phase"] == "RELEASE":
            op = k
            open_id = cid
            check(result == "grip" and float(e["grip"]) > 0.035, "missing open")
        elif moving and q["phase"] == "RETRACT":
            j, a, b = bind[cid]
            check(j == k and j > op and abs(moving[-1]["end_mm"] - a) < 1e-8, "release binding")
            end = min(
                [
                    int(f["step"])
                    for f in events.values()
                    if int(f["step"]) > j and f["event"] != "busy"
                ]
                + [len(x)]
            )
            first = int(moving[0]["bind_ms"] / 2) + origin
            contact = np.where((x[first : op + 1, 61].astype(int) & 4) != 0)[0]
            for ii, m in enumerate(moving):
                begin = m["bind_ms"] // 2 + origin
                finish = op if ii + 1 == len(moving) else moving[ii + 1]["bind_ms"] // 2 + origin
                mask = x[begin:finish, 61].astype(int)
                cmds.append(
                    dict(
                        m,
                        next_bind_or_open_ms=2 * (finish - origin),
                        observed_down_mm=height(begin) - height(finish),
                        support_frames=int(((mask & 4) != 0).sum()),
                        dual_frames=int((x[begin:finish, 59] == 3).sum()),
                        span_frames=finish - begin,
                    )
                )
            target_z = b - height(j)
            proxy = moving[-1]["proxy_end_mm"] + rec["dz_mm"] - rec["check_mm"]
            proximal = x[j:end, 17]
            episodes.append(
                dict(
                    order=cell["order"],
                    arm=cell["arm"],
                    block=cell["block_id"],
                    attempt=stage,
                    start_cid=moving[0]["cid"],
                    last_cid=moving[-1]["cid"],
                    n=len(moving),
                    first_bind_ms=2 * (first - origin),
                    initial_bias_mm=moving[0]["start_gap_mm"],
                    down_requested_mm=-math.fsum(m["dz_mm"] for m in moving),
                    down_actual_mm=height(first) - height(op),
                    first_support_ms=2 * (first - origin + int(contact[0]))
                    if len(contact)
                    else None,
                    open_id=open_id,
                    open_ms=(op - origin) * 2,
                    open_dual=bool(x[op, 59] == 3.0),
                    open_supported=bool(int(x[op, 61]) & 4),
                    up_id=cid,
                    up_tick=t,
                    check=tc,
                    up_ms=2 * (j - origin),
                    retreat_mm=rec["dz_mm"],
                    anchor_mm=a,
                    endpoint_mm=b,
                    tcp_at_rx_mm=height(j),
                    check_to_bind_mm=height(j) - rec["check_mm"],
                    proxy_margin_mm=proxy,
                    actual_margin_mm=target_z,
                    offset_mm=proxy - target_z,
                    drop_before_next_mm=height(j) - 1000 * min(proximal),
                    wrist_min_mm=min(map(gap, range(j, end))),
                    observed_ms=2 * (end - j - 1),
                    stop=end == len(x) and r["online"]["status"] == "safety",
                )
            )
            moving = []
    check(not moving, "incomplete placement")
    return cmds, lost, episodes


def r34_checks(geo):
    # Synchronous G1, no recorded writer-side view: physical contrasts only.
    names = ["D34_F4_switch_plus_nudge_s0_H1", "D34_F5_carry_slip_table_a_s4_H1"]
    out = []
    for name in names:
        p = Path(os.environ["R34"]) / "confirm34_deployable" / name
        ctr = data(p / "agent_report.json")
        x, s = splines(p)
        ev = rows(p / "events.csv")
        tr = ctr["trace"]
        origin = int(next(m["step"] for m in rows(p / "markers.csv") if m["event"] == "origin"))

        def step(i, origin=origin, tr=tr):
            return origin + 5 * tr[i][0]

        for i, (_, phase) in enumerate(tr):
            if phase != "DESCEND_PLACE":
                continue
            check(tr[i + 1][1] == "RELEASE" and tr[i + 2][1] == "RETRACT", "G1 order")
            ids = [cid for cid, (k, _, _) in s.items() if step(i) <= k < step(i + 1)]
            up = next(cid for cid, (k, _, _) in s.items() if k >= step(i + 2))
            j, a, b = s[up]
            o = next(
                int(e["step"]) for e in ev if int(e["step"]) >= step(i + 1) and e["event"] == "grip"
            )
            end = min([k for k, _, _ in s.values() if k > j] + [len(x)])
            check(abs(s[ids[-1]][2] - a) < 1e-9 and o <= j, "G1 bind")
            first = s[ids[0]][0]
            for u, cid in enumerate(ids):
                k, r, z = s[cid]
                nxt = s[ids[u + 1]][0] if u + 1 < len(ids) else o
                out.append(
                    dict(
                        name=name,
                        open_ms=2 * (o - origin),
                        cid=cid,
                        iteration=u + 1,
                        n=len(ids),
                        receive_ms=2 * (k - origin),
                        z_mm=x[k, 17] * 1000,
                        dz_mm=z - r,
                        down_mm=(x[k, 17] - x[nxt, 17]) * 1000,
                        pads=int(x[k, 59]),
                        support=bool(int(x[k, 61]) & 4),
                        anchor_err_mm=x[first, 17] * 1000 - s[ids[0]][1],
                        cap_at_bind_mm=z + 140 - x[k, 17] * 1000,
                        retreat=up,
                        up_margin_mm=b - x[j, 17] * 1000,
                        min_gap_mm=min(
                            float(geo.wrist(y[15:18], y[18:27].reshape(3, 3))[0]) for y in x[j:end]
                        ),
                        next_alarm=any(
                            j <= int(e["step"]) <= end and "safety_stop" in e["event"] for e in ev
                        ),
                        reported=ctr["claimed_success"],
                        view_available=False,
                    )
                )
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path)
    out = ap.parse_args().output
    raw = Path(os.environ["RAW"])
    geo = Geometry(ROOT / "research/r34/scenes/scene_two_station.xml")
    cmds = []
    loss = []
    places = []
    for cell in data(raw / "assigned.json")[:22]:
        c, rejected, p = extract(raw / cell["run_id"], cell, geo)
        cmds.extend(c)
        loss.extend(rejected)
        places.extend(p)
    check(len(places) == 39 and len(cmds) == 119 and len(loss) == 19, "G0 denominator")
    for p, q in zip(places, rows(J1 / "placements.csv"), strict=True):
        check(
            int(q["order"]) == p["order"]
            and int(q["attempt"]) == p["attempt"]
            and int(q["retreat"]) == p["up_id"]
            and abs(float(q["up_target_margin_mm"]) - p["actual_margin_mm"]) < 1e-8
            and abs(float(q["wrist_min_before_next_mm"]) - p["wrist_min_mm"]) < 1e-8,
            "G0 blind join",
        )
    history = r34_checks(geo)
    stats = dict(
        n=len(places),
        descents=len(cmds),
        count=Counter(p["n"] for p in places),
        rejected=Counter(c["rx"] for c in loss),
        mean_bias=statistics.mean(p["offset_mm"] for p in places),
        proxy_error_mm=brief([p["offset_mm"] for p in places]),
        origin_gap_mm=brief([p["initial_bias_mm"] for p in places]),
        original_stop_ids=[p["up_id"] for p in places if p["stop"]],
        retreat_check_to_bind_mm=brief([abs(p["check_to_bind_mm"]) for p in places]),
        descent_check_to_bind_ms=brief([p["check_to_rx_sim_ms"] for p in cmds]),
        descent_check_to_rx_wall_ms=brief([p["write_to_rx_wall_ms"] for p in cmds]),
    )
    print(stats)
    for file, items in [
        ("placements", places),
        ("descents", cmds),
        ("transactions", loss),
        ("historical", history),
    ]:
        csvfile(out / (file + ".csv"), items)
    save(out / "summary.json", stats)


if __name__ == "__main__":
    main()
