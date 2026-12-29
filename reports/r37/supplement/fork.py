"""Audit all six cold-start V02 contrasts from existing records."""

import hashlib
import itertools
import json
import math
import struct

import numpy as np

from research.r37.records import REPORT, check, data, rows

from .contact import first, ms


def witnesses(tag, p, c, r):
    feed = list(struct.iter_unpack("<52dQ", (p / "feed.bin").read_bytes()))
    times = [q["visible_ns"] for q in r["vision"]]
    ep = data(p / "gate_evidence.json")
    effects = {str(x["cid"]): x for x in data(p / "causal.json")["commands"]}
    events = {x["id"]: x for x in rows(p / "events.csv") if int(x["id"]) > 0}
    check(list(effects) == list(events) == list(r["sent"]), "order")
    active = []
    packets = struct.iter_unpack("<12d", (p / "policy.bin").read_bytes())
    chosen = {}
    for v, q, b in zip(r["proposals"], rows(p / "decisions.csv"), packets, strict=True):
        t = v["tick"]
        check(
            list(b) == v["packet"]
            and int(q["tick"]) == t
            and times[t] <= int(q["decision_ns"])
            and v["source_tick"] <= t
            and int(q["arrival_ns"]) == feed[t][-1]
            and not b[8],
            "proposal",
        )
        chosen[t * 10] = v["source_tick"]
        if b[0]:
            active.append((v, b))
    check(
        len(active) == len(ep["checks"]) and all(a["action"] == "KEEP" for a in r["choices"]),
        "unexpected additional action",
    )
    commands = []
    for (v, b), e in zip(active, r["ledger"], strict=True):
        key = str(int(b[1]))
        g = ep["checks"][key]
        t = v["tick"]
        check(
            e["request"] == g["cid"] == int(key)
            and g["epoch"] == e["epoch"] == b[2]
            and g["proposal_tick"] == t
            and g["state"] == e["state"] == v["state"]
            and hashlib.sha256(struct.pack("<12d", *b)).hexdigest() == g["packet_sha256"]
            and g["authorized"]
            and g["locked"]
            and g["owner"] == e["owner"] == ep["initial_owner"]
            and g["session_id"] == e["session"] == r["binding"]["session_id"]
            and g["task_id"] == c["run_id"],
            "v02 binding",
        )
        u = g["latest_tick"]
        check(t <= u and times[u] <= g["gate_ns"] and not feed[u][29], "write review")
        d = dict(
            name=tag["name"],
            arm=tag["arm"],
            phase=v["phase"],
            cid=int(key),
            op=e["op"],
            epoch=e["epoch"],
            propose_ms=10 * t,
            src_ms=10 * v["source_tick"],
            check_ms=10 * u,
            payload=list(b[3:]),
            state=v["state"],
        )
        if key in r["sent"]:
            sent = r["sent"][key]
            h = effects[key]
            ev = events[key]
            check(
                g["gate_ns"] <= sent["send_ns"] <= sent["end_ns"]
                and sent["send_ns"] <= int(ev["mono_ns"])
                and u == sent["latest_tick"] <= h["rx_tick"] == int(ev["tick"])
                and h["event"] == ev["event"]
                and int(ev["step"]) == c["origin_step"] + h["rx_tick"] * 5,
                "send",
            )

            def timeof(k):
                return ms(k - c["origin_step"]) if k is not None else None

            d.update(
                write_ms=u * 10,
                rx_ms=h["rx_tick"] * 10,
                event=ev["event"],
                accepted=h["accepted"],
                drive_ms=timeof(h["first_drive_step"]),
                proxy_ms=timeof(h["proxy_step"]),
                send_after_gate_wall_ms=(sent["send_ns"] - g["gate_ns"]) * 1e-6,
                send_to_rx_wall_ms=(int(ev["mono_ns"]) - sent["send_ns"]) * 1e-6,
            )
        else:
            check(key in r["withdrawn"] and v["state"] == "withdrawn", "no accounting")
            d.update(veto_ms=u * 10, reason=g["reason"])
        commands.append(d)
    timeline = {"selected": chosen}
    for k in ("propose", "write", "rx", "drive", "proxy", "veto"):
        line = {}
        for d in commands:
            x = d.get(k + "_ms")
            if x is None:
                continue
            label = (d["op"], d["payload"])
            if k == "rx":
                label = (d["event"], d["payload"])
            if k == "veto":
                label = (*label, d["reason"])
            line.setdefault(x, []).append(label)
        timeline[k] = line
    timeline["phase"] = {10 * x: state for x, state in r["policy"]["trace"]}
    timeline["choice"] = {10 * q["tick"]: (q["placement"], q["action"]) for q in r["choices"]}
    return commands, timeline, feed


def verify(tag, r, s, feed, force, commands):
    name = tag["name"]
    row = next(
        x
        for x in rows(REPORT / "V/ledger.csv")
        if x["arm"] == tag["arm"] and x["block_id"] == "V02"
    )
    v = next(
        x
        for x in rows(REPORT / "supplement/sense/verification.csv")
        if x["name"] == name and x["mode"] == "published"
    )
    tick = int(v["tick"])
    q = next(
        x
        for x in r["policy"]["decisions"]
        if x["tick"] == tick and x["point"] in ("D3_recover_b", "refusal")
    )
    f = feed[tick]
    seen = json.loads(v["images"])[-1]
    yaw = f[42]
    x, y = seen[2] - f[15], seen[3] - f[16]
    u = math.cos(yaw) * x + math.sin(yaw) * y
    w = -math.sin(yaw) * x + math.cos(yaw) * y
    base = abs(w) > 0.165 or not 0.360 <= u <= 0.460
    need = 15.5 if base else 10.8
    rem = 42 - tick * 0.01
    check(
        abs(q["t_rem_s"] - rem) < 0.00001
        and q["t_need"] == need
        and (rem < need) == (q["point"] == "refusal")
        and seen[1] <= tick
        and v["truth"] == "0",
        "D3 check",
    )
    op, a, b, fy, end = force
    gr = [j for j in commands if j["phase"] == "RELEASE" and j.get("event") == "grip"]
    check(gr[0]["rx_ms"] == ms(op), "release")
    lift = next((j for j in commands if j["phase"] == "REGRASP_B_LIFT" and j.get("drive_ms")), None)
    close = next(
        (j for j in commands if j["phase"] == "REGRASP_B_CLOSE" and j.get("event") == "grip"), None
    )
    raised = (
        first((s[:, 59] == 3) & (s[:, 61] == 0) & (s[:, 51] >= 0.58), close["rx_ms"] // 2)
        if close
        else None
    )
    return dict(
        name=name,
        arm=tag["arm"],
        calls=len(r["choices"]),
        kept=sum(j["action"] == "KEEP" for j in r["choices"]),
        withdrawals=[(j["cid"], j["veto_ms"], j["phase"]) for j in commands if j.get("veto_ms")],
        pregrasp_first_propose_ms=next(
            j["propose_ms"] for j in commands if j["phase"] == "PRE_GRASP"
        ),
        release_propose_ms=gr[0]["propose_ms"],
        release_write_ms=gr[0]["write_ms"],
        release_ms=ms(op),
        lift_away_drive_ms=next(
            j["drive_ms"] for j in commands if j["phase"] == "RETRACT" and j.get("drive_ms")
        ),
        onset_ms=ms(a),
        check_d3_ms=tick * 10,
        source_ms=seen[1] * 10,
        measured_x_mm=s[5 * tick, 49] * 1000,
        measured_y_mm=s[5 * tick, 50] * 1000,
        visible_x_mm=seen[2] * 1000,
        visible_y_mm=seen[3] * 1000,
        visible_err_mm=float(v["latest_mm"]),
        body_dx_mm=u * 1000,
        body_dy_mm=w * 1000,
        need_base=base,
        need_s=need,
        rem_s=rem,
        margin_s=rem - need,
        selected=q["choice"],
        rec_close_ms=close["rx_ms"] if close else None,
        rec_lift_drive_ms=lift["drive_ms"] if lift else None,
        rec_high_ms=ms(raised),
        rec_release_ms=gr[1]["rx_ms"] if len(gr) > 1 else None,
        decision_ms=r["policy"]["done_tick"] * 10,
        end_ms=ms(len(s) - 1),
        at42=row["at42"],
        path_m=row["path_m"],
        status=row["status"],
    )


def compare(forks):
    check(sorted(forks) == ["C0", "C1", "C2", "C3"], "arms")
    pairs = []
    changes = []
    for left, right in itertools.combinations(["C3", "C2", "C1", "C0"], 2):
        line1, raw1, ori1, ev1 = forks[left]
        line2, raw2, ori2, ev2 = forks[right]
        check(
            ori1 == ori2 and np.array_equal(raw1[:ori1, 8:62], raw2[:ori2, 8:62]),
            "pre-origin divergence",
        )
        key = left + "-" + right
        d = {"pair": key}
        for name in line1:
            x, y = line1[name], line2[name]
            t = next((k for k in sorted(set(x) | set(y)) if x.get(k) != y.get(k)), None)
            d[name + "_ms"] = t
            changes.append(dict(pair=key, category=name, at_ms=t, left=x.get(t), right=y.get(t)))
        n = min(len(raw1) - ori1, len(raw2) - ori2, 21000)
        a, b = raw1[ori1 : ori1 + n], raw2[ori2 : ori2 + n]
        cols = [*range(8, 39), 45, 46, *range(49, 60), 61]
        changed = a[:, cols] != b[:, cols]
        k = first(changed.any(axis=1))
        check(k is not None, "identical history")
        d.update(
            same_before=True,
            shared_ms=ms(n),
            state_ms=ms(k),
            state_columns=[cols[i] for i in np.flatnonzero(changed[k])],
        )
        motion = []
        for c, v in ((8, "base"), (15, "tcp"), (49, "cube")):
            dist = np.linalg.norm(a[:, c : c + 3] - b[:, c : c + 3], axis=1) * 1000
            motion.append(dist)
            d[v + "_1mm_ms"] = ms(first(dist >= 1))
        d.update(
            any_1um_ms=ms(first(np.max(motion, axis=0) >= 0.001)),
            pad_ms=ms(first(a[:, 59] != b[:, 59])),
            support_ms=ms(first(a[:, 61] != b[:, 61])),
            release_gap_ms=ms(ev1[0] - ev2[0]),
        )
        # Compare clocks aligned to each episode's own first onset.
        i, j = ev1[1], ev2[1]
        limit = min(ev1[4] - i, ev2[4] - j)
        x, y = a[i : i + limit], b[j : j + limit]
        # a or b may be clipped earlier only on the task clock.
        limit = min(len(x), len(y))
        x, y = x[:limit], y[:limit]
        delta = (x[:, 50] - y[:, 50]) * 1000
        d.update(
            y_gap_on_mm=delta[0],
            tcp_gap_on_mm=1000 * np.linalg.norm(x[0, 15:18] - y[0, 15:18]),
            near_onset_first_pad_diff_ms=ms(first(x[:, 59] != y[:, 59])),
            near_onset_first_b_diff_ms=ms(first(x[:, 61] != y[:, 61])),
            near_onset_first_1mm_y_ms=ms(first(abs(delta) >= 1)),
            near_onset_first_1mm_increment_ms=ms(first(abs(delta - delta[0]) >= 1)),
            y_gap_120_ms_mm=delta[60],
            y_gap_500_ms_mm=delta[250],
        )
        if left == "C3":
            old = next(
                q
                for q in rows(REPORT / "V/first_differences.csv")
                if q["comparison"] == key and q["block_id"] == "V02"
            )
            for f, g in {
                "state": "state",
                "selected": "selected",
                "propose": "candidate",
                "write": "write",
                "rx": "rx",
                "cube_1mm": "object_1mm",
                "pad": "pad",
                "support": "support",
            }.items():
                check(str(d[f + "_ms"]) == old["first_" + g + "_ms"], "prior " + key + f)
        pairs.append(d)
    return pairs, changes
