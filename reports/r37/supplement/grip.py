"""Post-stop S1. Immutable command witnesses and matched first-close clocks."""

import argparse
import hashlib
import struct
from pathlib import Path

import numpy as np

from research.r36_j1_results.review.geometry import Geometry, seg
from research.r37.records import REPORT, check, csvfile, data, rows, save, sha
from research.r37.trace import splines

from .sources import SCENE, cohort_digest, observed, output, stamp


def alarm(folder, c, r, x, bound):
    """Compare proposal bytes, register, gate, send, receipt and servo suffix."""
    base = stamp(folder)
    check(base == c["origin_step"] == 5820, "task time")
    g = data(folder / "gate_evidence.json")
    eff = data(folder / "causal.json")
    phys = data(folder / "physical.json")
    alarm = r["terminal"]
    events = rows(folder / "events.csv")
    last = events[-1]
    tn = int(last["mono_ns"])
    timeline = [q for q in rows(folder / "markers.csv") if q["event"].startswith("SAFETY_STOP")]
    check(
        len(timeline) == 1
        and timeline[0]["event"] == "SAFETY_STOP:table_collision"
        and last["event"] == "safety_stop:table_collision"
        and int(last["id"]) == 0,
        "alarm stream",
    )
    check(
        len(x) == int(timeline[0]["step"]) == alarm["step"] == int(last["step"]) == 8885
        and alarm["tick"] == int(last["tick"]) == 613
        and alarm["active_id"] == 1009
        and alarm["kind"] == "native_protection"
        and alarm["epoch"] == 1,
        "protect boundary",
    )
    check(
        not np.any(x[base:, 6])
        and phys["stops"] == [[8885, "table_collision"]]
        and phys["collision"]
        and phys["table_collision_steps"] == 0
        and phys["at42"] is False,
        "stop priority",
    )
    check(
        alarm["task_id"] == r["binding"]["task_id"] == g["task_id"] == c["run_id"]
        and g["session_id"] == r["binding"]["session_id"] == alarm["session_id"],
        "session link",
    )
    feeds = list(struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes()))
    q = feeds[-1]
    check(
        len(feeds) == 614
        and q[29]
        and q[6] == 1009
        and q[5] == 1
        and q[0] == 613
        and q[3] == alarm["packet_ns"]
        and q[-1] == alarm["arrival_ns"]
        and tn <= q[3] <= q[-1] <= alarm["visible_ns"]
        and not any(f[29] for f in feeds[:-1]),
        "wire end",
    )
    frames = struct.iter_unpack("<12d", (folder / "policy.bin").read_bytes())
    decisions = rows(folder / "decisions.csv")
    ops = []
    for a, b, wire in zip(r["proposals"], decisions, frames, strict=True):
        t = a["tick"]
        check(
            t == int(b["tick"]) < 613
            and int(b["decision_ns"]) < tn
            and list(wire) == a["packet"]
            and int(b["arrival_ns"]) == feeds[t][-1]
            and wire[8] == 0,
            "proposal witness",
        )
        if wire[0]:
            ops.append((a, b, wire))
    check(len(ops) == len(r["sent"]) == len(g["checks"]) == 10 and len(decisions) == 601, "prefix")
    check(not r["withdrawn"] and not r["choices"] and len(events) == 11, "write count")
    drv = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape(-1, 24)
    kv = {int(z[0]): z for z in drv}
    max_arm = max_jaw = 0.0
    docs = []
    clock = feeds[0][3]
    for i, ((a, b, wire), entry, event, effect, marker) in enumerate(
        zip(
            ops,
            r["ledger"],
            events[:-1],
            eff["commands"],
            eff["controls"]["first_drive"],
            strict=True,
        ),
        1001,
    ):
        v = g["checks"][str(i)]
        z = r["sent"][str(i)]
        t = a["tick"]
        k = int(event["step"])
        rx = int(event["tick"])
        h = hashlib.sha256(struct.pack("<12d", *wire)).hexdigest()
        check(
            i
            == int(event["id"])
            == entry["request"]
            == int(wire[1])
            == effect["cid"]
            == v["cid"]
            == marker["id"]
            and k == effect["apply_step"] == marker["rx_step"] == base + 5 * rx
            and event["event"] == entry["op"] == effect["event"]
            and t == entry["tick"] == v["proposal_tick"]
            and entry["state"] == a["state"] == v["state"] == "sent"
            and v["locked"]
            and v["authorized"]
            and v["reason"] == "allow"
            and effect["accepted"]
            and v["packet_sha256"] == h
            and v["owner"] == g["initial_owner"] == entry["owner"] == v["active_owner"]
            and v["session_id"] == entry["session"] == alarm["session_id"]
            and v["epoch"] == entry["epoch"] == int(event["epoch"]) == wire[2] == 1,
            "write identity",
        )
        w = z["latest_tick"]
        check(
            t <= w == v["latest_tick"] <= rx
            and int(b["decision_ns"]) <= v["gate_ns"]
            and v["visible_ns"]
            == g["visibility_ns"][w]
            <= v["gate_ns"]
            <= z["send_ns"]
            <= z["end_ns"]
            < tn
            and z["send_ns"] <= int(event["mono_ns"]) < tn
            and not v["protection"],
            "write clocks",
        )
        step = effect["first_drive_step"]
        proxy = effect["proxy_step"]
        if step is not None:
            check(
                proxy is None
                and step == k
                and event["event"] == "submit"
                and bound[i][0] == k
                and kv[k][5] == kv[k][7] == x[k, 1]
                and abs(kv[k][8] - x[k, 1] - wire[6]) < 1e-8
                and any(
                    u["step"] == str(k) and u["event"] == "intent"
                    for u in rows(folder / "markers.csv")
                ),
                "actual drive",
            )
            dif = kv[k][12:24].astype("<f4").astype("<f8") - x[k, 27:39]
            effort = dif[:6] * [40, 70, 70, 25, 25, 25] + dif[6:] * [3, 15, 15, 2, 2, 2]
            lim = np.array([27, 27, 27, 7, 7, 7])
            resid = float(np.max(abs(np.clip(effort, -lim, lim) - x[k, 39:45])))
            max_arm = max(max_arm, resid)
            check(
                np.max(
                    np.abs(
                        np.array([float(event[k]) for k in ("dx", "dy", "dz", "dur")]) - wire[3:7]
                    )
                )
                < 1e-9,
                "motion body",
            )
        else:
            check(
                proxy == k and event["event"] == "grip" and float(event["grip"]) == wire[7],
                "grip proxy",
            )
            # The entire V17 suffix has only two grip requests. Verify using
            # existing encoder samples, never run a controller or simulator.
            j = np.arange(k, min(k + 25, len(x)))
            desired = np.maximum(
                0, 0.044 - (0.00028 * (j - k + 1) if i == 1010 else np.zeros(len(j)))
            )
            pos = x[j - 1, 45:47]
            vel = (pos - x[j - 2, 45:47]) / 0.002
            resid = float(
                np.max(abs(np.clip(800 * (desired[:, None] - pos) - 15 * vel, -8, 8) - x[j, 47:49]))
            )
            max_jaw = max(max_jaw, resid)
        check(
            resid < 1e-8 and marker["proxy_step"] == proxy and marker["first_drive_step"] == step,
            "actuation",
        )
        docs.append(
            dict(
                cid=i,
                epoch=1,
                phase=a["phase"],
                event=event["event"],
                source_tick=a["source_tick"],
                propose_tick=t,
                decision_w_ns=int(int(b["decision_ns"]) - clock),
                write_tick=w,
                gate_w_ns=int(v["gate_ns"] - clock),
                send_w_ns=int(z["send_ns"] - clock),
                end_w_ns=int(z["end_ns"] - clock),
                receive_w_ns=int(int(event["mono_ns"]) - clock),
                rx_tick=rx,
                rx_step=k,
                accepted=1,
                drive_step=step,
                proxy_step=proxy,
                evidence=effect["evidence"],
                dx_mm=1000 * wire[3],
                dy_mm=1000 * wire[4],
                dz_mm=1000 * wire[5],
                duration_ms=1000 * wire[6],
                aperture_mm=1000 * wire[7] if proxy else None,
                target_end_mm=bound[i][2] if step else None,
                activation_residual=resid,
                wire_sha256=h,
            )
        )
    pub, caller, recovery, settle = [
        data(folder / (k + ".json")) for k in ("published", "caller", "recovered", "settlement")
    ]
    check(
        pub["commit"] == sha(folder / "settlement.json")
        and caller["publication"] == sha(folder / "published.json")
        and caller["result"] == pub["result"] == recovery["result"]
        and settle["status"] == "safety"
        and settle["claim_tick"] is None
        and not settle["effect_verified"]
        and alarm["visible_ns"] < pub["ns"] < recovery["ns"] < caller["ns"],
        "settlement",
    )
    check(
        not [z for z in rows(REPORT / "V/commands.csv") if z["order"] == "17"],
        "unexpected public subset",
    )
    stop = dict(
        origin=base,
        last_state=int(x[-1, 0]),
        last_state_relative_ms=2 * (len(x) - base - 1),
        alarm_step=8885,
        alarm_relative_ms=(len(x) - base) * 2,
        alarm_w_ns=int(tn - clock),
        terminal_w_ns=int(alarm["visible_ns"] - clock),
        last_selected_tick=int(decisions[-1]["tick"]),
        selected=len(decisions),
        sent=len(docs),
        accepted=len(docs),
        active_arm=alarm["active_id"],
        jaw_cmd=docs[-1]["cid"],
        post_alarm_writes=sum(d["end_w_ns"] >= tn - clock for d in docs),
        clearance_to_alarm_wall_ms=(tn - clock - docs[-1]["end_w_ns"]) / 1e6,
        table_flag_count=int(x[base:, 6].sum()),
        recorder="table_collision",
        collision_id=None,
        delivery=phys["at42"],
        claim=settle["claim_tick"],
        status=settle["status"],
        caller=True,
        max_pd_Nm=max_arm,
        max_jaw_N=max_jaw,
        native_exit=data(folder / "termination.json")["exit_code"],
        last_state_sha256=hashlib.sha256(x[-1].tobytes()).hexdigest(),
    )
    return docs, stop


def matched(g, tag, p, c, r, s, b):
    """No peeking past close at time zero. Later contact times are censored separately."""
    origin = stamp(p)
    events = rows(p / "events.csv")
    close = next(int(e["step"]) for e in events if e["event"] == "grip" and float(e["grip"]) < 0.02)
    descend = next(t for t, ph in r["policy"]["trace"] if ph == "DESCEND_GRASP")
    pre = [
        e
        for e in events
        if e["event"] == "submit" and descend <= int(e["tick"]) and int(e["step"]) < close
    ]
    start = b[int(pre[0]["id"])][1]
    endpoint = b[int(pre[-1]["id"])][2]
    down = -sum(1000 * float(e["dz"]) for e in pre)
    check(
        abs(start - endpoint - down) < 1e-7 and int(pre[0]["step"]) <= close - 155,
        "inconsistent observed anchor",
    )
    start_k = int(pre[0]["step"])
    delta0 = 1000 * s[start_k, 17] - start
    n = close + 25
    check(origin == c["origin_step"] and len(s) >= n and len(pre) > 0, "truncated first grip")
    # The first close is followed by lift, not another grip command.
    stop = min(
        [
            int(e["step"])
            for e in events
            if e["event"] in ("grip", "submit") and int(e["step"]) > close
        ]
        + [len(s)]
    )

    def latency(dual):
        ids = np.flatnonzero((s[close:stop, 59] == 3) if dual else (s[close:stop, 59] != 0))
        return int(2 * ids[0]) if len(ids) else None

    alarm_first = any(
        e["event"].startswith("safety_stop:") and int(e["step"]) <= stop for e in events
    )
    offset = np.arange(-155, 25)
    k = close + offset
    tcp = s[k, 15:18]
    rot = s[k, 18:27].reshape(-1, 3, 3)
    a, d, rad = g.capsules[6]
    lo, hi = g.tables["a"]
    a0 = tcp + rot @ (a - g.site)
    a1 = tcp + rot @ (d - g.site)
    w = np.array([seg(j, arc, (lo, hi)) for j, arc in zip(a0, a1, strict=True)])
    wrist = (w[:, 0] - rad) * 1000
    point = a0 + (a1 - a0) * w[:, 1:2]
    planar = np.linalg.norm(point[:, :2] - np.clip(point[:, :2], lo[:2], hi[:2]), axis=1) * 1000
    check(
        np.max(abs(w[:, 0] * 1000 - np.hypot(planar, np.maximum(0, point[:, 2] - hi[2]) * 1000)))
        < 1e-7,
        "edge check",
    )
    fingers = s[k - 2, 45:47] * 1000
    pad_info = []
    for j, (shift, axis, half) in enumerate(g.pads):
        pos = tcp + np.einsum("ijk,ik->ij", rot, shift + axis * s[k - 2, 45 + j, None])
        point_ = pos - np.einsum("ijk,ik->ij", rot, np.sign(rot[:, 2, :]) * half)
        # Exact vertical gap if the lowest vertex projects onto the table.
        projected = point_[:, :2]
        inside = np.minimum(projected - lo[:2], hi[:2] - projected).min(1) * 1000
        horizontal_extents = abs(rot[:, :2, :]) @ half
        edge = (
            np.minimum(
                pos[:, :2] - horizontal_extents - lo[:2], hi[:2] - pos[:, :2] - horizontal_extents
            ).min(1)
            * 1000
        )
        pad_info.extend([(point_[:, 2] - hi[2]) * 1000, inside, edge])
    z = tcp[:, 2] * 1000
    jaw = fingers.mean(1)
    # J1-08 installs a final positive increment during this window.
    # Never project that endpoint backwards before its receiver event.
    ends = np.array([b[int(e["id"])][2] for e in pre])
    index = np.searchsorted([int(e["step"]) for e in pre], k, side="right") - 1
    check(index.min() >= 0 and k[-1] < stop, "uncovered receiver clock")
    current = ends[index]
    cols = [wrist, z, jaw, z - current]

    def speed(v):
        return (v[5:] - v[:-5]) * 100

    features = np.column_stack(
        [cols[0][5:], cols[1][5:], speed(wrist), speed(z), jaw[5:], cols[-1][5:]]
    )
    sig = []
    for i, j in enumerate(k[5:], 5):
        a, b_, c_, d_, e, f = (float(v[i]) for v in pad_info)
        sig.append(
            dict(
                name=tag["name"],
                dt_ms=int(offset[i] * 2),
                wrist_mm=wrist[i],
                tcp_mm=z[i],
                wrist_rate_mm_s=features[i - 5, 2],
                tcp_rate_mm_s=features[i - 5, 3],
                mean_slide_mm=jaw[i],
                tcp_to_ref_mm=z[i] - current[i],
                bound_cid=int(pre[index[i]]["id"]),
                edge_xy_mm=planar[i],
                padL_z_mm=a,
                padR_z_mm=d_,
                padL_xy_mm=b_,
                padR_xy_mm=e,
                padL_overhang_margin_mm=c_,
                padR_overhang_margin_mm=f,
                slideL_mm=fingers[i, 0],
                slideR_mm=fingers[i, 1],
                slideL_rate_mm_s=(fingers[i, 0] - fingers[i - 5, 0]) * 100,
                slideR_rate_mm_s=(fingers[i, 1] - fingers[i - 5, 1]) * 100,
                pads=int(s[j, 59]),
                support=int(s[j, 61]),
            )
        )
    check(len(sig) == 175 and sig[150]["dt_ms"] == 0, "window")
    out = dict(
        tag,
        run=c["run_id"],
        origin_step=origin,
        close_step=close,
        close_ms=2 * (close - origin),
        first_grasp_alarm=alarm_first,
        first_pad_ms=latency(False),
        both_ms=latency(True),
        observed_through_ms=2 * (stop - 1 - close),
        moves=len(pre),
        first_bind_tcp_mm=1000 * s[start_k, 17],
        first_ref_mm=start,
        initial_bias_mm=delta0,
        down_sum_mm=down,
        ref_end_mm=endpoint,
        actual_down_to_close_mm=s[start_k, 17] * 1000 - z[155],
        excess_at_close_mm=down - (s[start_k, 17] * 1000 - z[155]),
        lifetime_to_close_ms=(close - int(pre[-1]["step"])) * 2,
        expected_duration_ms=float(pre[-1]["dur"]) * 1000,
        min_wrist_mm=wrist[5:].min(),
        min_pad_z_mm=min(np.min(v[5:]) for v in pad_info[::3]),
        lowest_vertex_inside_mm=min(np.min(v[5:]) for v in pad_info[1::3]),
        min_edge_margin_mm=min(np.min(v[5:]) for v in pad_info[2::3]),
        wrist_loss_mm=wrist[155] - wrist[-1],
        max_pad=int(max(s[k[5:], 59])),
        tcp_loss_mm=z[155] - z[-1],
        min_wrist_rate_mm_s=features[:, 2].min(),
        min_tcp_rate_mm_s=features[:, 3].min(),
        n=175,
    )
    for i in [0, 150, 174]:
        for key in (
            "wrist_mm",
            "tcp_mm",
            "mean_slide_mm",
            "wrist_rate_mm_s",
            "tcp_rate_mm_s",
            "tcp_to_ref_mm",
        ):
            out[f"{key}_{('start' if i == 0 else 'close' if i == 150 else 'end')}"] = sig[i][key]
    return out, features, sig


def run(path):
    out = output(path)
    g = Geometry(SCENE)
    streams, meta, sig, src = {}, [], [], []
    for label, p, c, r, assets in observed(("D", "V", "J1")):
        x, b = splines(p)
        if label["name"] == "V-17":
            table, stop = alarm(p, c, r, x, b)
            csvfile(out / "V17_commands.csv", table)
            save(out / "V17_stop.json", stop)
        row, mat, lines = matched(g, label, p, c, r, x, b)
        row["source_digest"] = cohort_digest(assets)
        streams[label["name"]] = mat
        meta.append(row)
        # A small, ordered diagnostic projection, not a full physical trajectory.
        sig.extend(
            {
                k: round(float(v), 8) if isinstance(v, (float, np.floating)) else v
                for k, v in i.items()
            }
            for i in lines
        )
        src.append(dict(name=label["name"], run=c["run_id"], **assets))
    check(
        len(meta) == 71 and [m["name"] for m in meta if m["first_grasp_alarm"]] == ["V-17"],
        "first close coverage",
    )
    for scope in ["at_close", "full"]:
        for kind in ["all", "no_ref"]:
            for m in meta:
                d = streams[m["name"]] - streams["V-17"]
                n = 6 if kind == "all" else 5
                score = (
                    d[: 151 if scope == "at_close" else 175, :n]
                    / np.array([10, 10, 100, 100, 5, 30])[:n]
                )
                m[scope + "_" + kind] = np.sqrt(np.mean(score**2))
    csvfile(out / "inputs.csv", src)
    csvfile(out / "first_close.csv", meta)
    csvfile(out / "window.csv", sig)
    for group in [("D", "V"), ("J1",)]:
        eligible = [z for z in meta if z["group"] in group and not z["first_grasp_alarm"]]
        for code in ["at_close_all", "full_all", "at_close_no_ref", "full_no_ref"]:
            print(
                group,
                code,
                [
                    (q["name"], round(q[code], 4))
                    for q in sorted(eligible, key=lambda x: x[code])[:3]
                ],
            )
    print("Confirmed raw windows", len(meta), len(sig))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    run(cli.parse_args().output)
