"""Read-only, post-batch examination of R37 commands and physical divergences.

No candidate selection or scoring in this module. The H clock, control and noise
decoders read original formats. R37 bindings and choice records are retained.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter

import numpy as np

from research.r36_j1_results import measure, pairs, plant
from research.r36_j1_results import mechanisms as h

from . import retreat, trace
from .records import check, data, digest, rows


def chronology(folder, cell, record, causal, events, identity):
    """Verify each vote, wire disposition, reception and first actuation marker."""
    gates = data(folder / "gate_evidence.json")
    binding = record["binding"]
    pid = binding["policy"]
    check(
        binding["task_id"] == gates["task_id"] == pid["task_id"] == cell["run_id"]
        and gates["session_id"] == binding["session_id"]
        and gates["scheduler"] == binding["scheduler"] == cell["scheduler"] == "R1"
        and gates["delay_ms"] == cell["delay_ms"]
        and gates["async_rt"] is True
        and pid["kind"] == cell["policy"] == record["policy"]["kind"] == "H1"
        and pid["selector"] is None
        and pid["skill"] == "G1"
        and not pid["fixture"]
        and pid["progress"]["rule"] == cell["rule"]
        and digest(pid) == identity
        and binding["transport"] == "xr"
        and record["xr"]["child_rc"] == 0,
        "assignment or arm mismatch",
    )
    feed = list(h.FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
    visible = gates["visibility_ns"]
    origin = cell["origin_step"]
    for i, (f, stamp, v) in enumerate(zip(feed, visible, record["vision"], strict=True)):
        check(
            v["arrival_ns"] == f[-1] <= stamp == v["visible_ns"]
            and (not i or visible[i - 1] < stamp)
            and f[0] == v["tick"] == (round(f[1] * 500) - origin) // 5
            and (i == len(feed) - 1 and v["protected"] if f[29] else f[0] == i),
            "inconsistent frame clock",
        )
    packets = h.PACKET.iter_unpack((folder / "policy.bin").read_bytes())
    active = []
    for row, p, pkt in zip(
        rows(folder / "decisions.csv"), record["proposals"], packets, strict=True
    ):
        t = p["tick"]
        check(
            feed[t][-1] == int(row["arrival_ns"])
            and int(row["tick"]) == t
            and visible[t] <= int(row["decision_ns"])
            and p["phase"] == row["phase"]
            and list(pkt) == p["packet"]
            and pkt[8] == 0
            and all(map(math.isfinite, pkt)),
            "masked proposal clock",
        )
        if pkt[0]:
            active.append(p)
    receivers = [e for e in events if int(e["id"]) > 0 and not e["event"].startswith("safety")]
    effects = {str(q["cid"]): q for q in causal["commands"]}
    check(
        [e["id"] for e in receivers] == list(record["sent"]) == list(effects)
        and len(active) == len(gates["checks"]),
        "transaction sequence",
    )
    rx = {e["id"]: e for e in receivers}
    phase = 1
    before = -1
    prior = seen = None
    cmds = []
    for p, entry in zip(active, record["ledger"], strict=True):
        pkt = p["packet"]
        op, cid, epoch = map(int, pkt[:3])
        name = str(cid)
        vote = gates["checks"][name]
        ns = vote["gate_ns"]
        k = bisect_right(visible, ns) - 1
        frame = feed[k]
        check(
            k == vote["latest_tick"] and k >= p["tick"] and k >= before and not frame[29],
            "stale review",
        )
        for i in range(before + 1, k + 1):
            if not prior:
                break
            f = feed[i]
            if f[5] != prior[1]:
                prior = seen = None
            elif (
                seen is None
                and f[4] == 2
                and f[6] == prior[0]
                and i > prior[2]
                and f[-1] >= prior[3]
                and 0 <= f[1] - f[2] <= 0.025
            ):
                seen = i
        before = k
        v0, v1 = h.votes(frame, op, epoch, ns, seen, prior)
        check(
            (v0, v1, v1, seen) == (vote["r0"], vote["r1"], vote["reason"], vote["seen_tick"])
            and vote["cid"] == cid == entry["request"]
            and vote["epoch"] == epoch == entry["epoch"]
            and vote["proposal_tick"] == p["tick"] == entry["tick"]
            and vote["packet_sha256"] == h.sha(h.PACKET.pack(*pkt))
            and vote["session_id"] == entry["session"] == binding["session_id"]
            and vote["owner"] == entry["owner"] == gates["initial_owner"]
            and vote["arrival_ns"] == frame[-1]
            and vote["state"] == p["state"] == entry["state"]
            and vote["locked"]
            and vote["authorized"]
            and vote["task_id"] == cell["run_id"],
            "inconsistent r1 or write authority",
        )
        cmd = dict(
            cid=cid,
            phase=p["phase"],
            epoch=epoch,
            op=h.OPS[op],
            payload=h.packet_payload(pkt),
            propose=p["tick"],
            check=k,
            advance=k - p["tick"],
            r0=v0,
            r1=v1,
            reason=v1,
            state=p["state"],
            prior_seen_tick=seen,
            visual_src=p["source_tick"],
            body_ms=1000 * (frame[1] - frame[2]),
            wall_ms=(ns - frame[-1]) * 1e-6,
            sent_tick=None,
            rx_tick=None,
            rx=None,
            accepted=False,
            drive_ms=None,
            proxy_ms=None,
            send_to_rx_ms=None,
            wire_sha=vote["packet_sha256"],
        )
        if p["state"] == "withdrawn":
            check(
                name not in rx and record["withdrawn"][name]["reason"] == v1 != "allow",
                "withdrawal leaked",
            )
        else:
            s, e, eff = record["sent"][name], rx[name], effects[name]
            h.check_payload(pkt, e)
            phase += op in (2, 4)
            actual = int(e["tick"])
            check(
                p["state"] == "sent"
                and v1 == "allow"
                and vote["stage"] == "writer"
                and phase == int(e["epoch"])
                and epoch == frame[5]
                and ns <= s["send_ns"] <= int(e["mono_ns"])
                and k == s["latest_tick"] <= actual == eff["rx_tick"]
                and (k + 1 == len(feed) or visible[k + 1] >= s["end_ns"])
                and e["event"] == eff["event"]
                and (op == 2 or actual < 4200),
                "late, stale or unbound packet",
            )
            drive, proxy = eff["first_drive_step"], eff["proxy_step"]
            if e["event"] == "busy":
                check(not eff["accepted"] and drive is proxy is None, "busy effect")
            else:
                check(
                    eff["accepted"]
                    and eff["apply_step"] >= int(e["step"])
                    and ((drive is None) != (proxy is None))
                    and ((drive is not None) == (op in (1, 2, 4)))
                    and (op == 2 or eff["apply_step"] < origin + 21000),
                    "false effect",
                )
            cmd.update(
                sent_tick=k,
                rx_tick=actual,
                rx=e["event"],
                accepted=eff["accepted"],
                send_to_rx_ms=(int(e["mono_ns"]) - s["send_ns"]) * 1e-6,
                drive_ms=2 * (drive - origin) if drive is not None else None,
                proxy_ms=2 * (proxy - origin) if proxy is not None else None,
            )
            if op == 1:
                prior, seen = (cid, epoch, k, s["send_ns"]), None
        cmds.append(cmd)
    check(len(cmds) == len({c["cid"] for c in cmds}), "repeated command")
    return cmds


def timeline(rec, cmds):
    line = pairs.timeline({}, rec, cmds)
    line.pop("row")
    line["decisions"] = {x["tick"] * 10: (x["placement"], x["action"]) for x in rec["choices"]}
    line["intervention"] = {t: s for t, s in line["decisions"].items() if s[1] != "KEEP"}
    line["place_active"] = {
        x["propose"] * 10: [x["op"], x["payload"]] for x in cmds if x["phase"] == "DESCEND_PLACE"
    }
    return line


def compare(left, right, tag, all_traces):
    """left is always C3. Preserve distinct first differences and censoring."""
    x, y = left["line"], right["line"]
    a, b = left["post"], right["post"]
    out = dict(tag, **pairs.physical(a, b))
    before = pairs.physical(left["before"], right["before"])
    out["pre_origin_first_state_ms"] = (
        before["first_state_ms"] - 2 * len(left["before"])
        if before["first_state_ms"] is not None
        else None
    )
    out["pre_origin_first_motion_1mm_ms"] = (
        before["first_motion_1mm_ms"] - 2 * len(left["before"])
        if before["first_motion_1mm_ms"] is not None
        else None
    )
    out["at_origin_max_mm"] = max(
        1000 * float(np.linalg.norm(a[0, j : j + 3] - b[0, j : j + 3])) for j in (8, 15, 49)
    )
    cutoff = 2 * out["common_steps"]
    for k in x:
        t, u, v = pairs.divergence(
            {t: q for t, q in x[k].items() if t < cutoff},
            {t: q for t, q in y[k].items() if t < cutoff},
        )
        out["first_" + k + "_ms"] = t
        if t is not None:
            all_traces.append(dict(tag, event=k, ms=t, C3=u, other=v))
    act = min((*x["intervention"], *y["intervention"]), default=None)
    out["first_rule_ms"] = act
    out["prior_state_divergence"] = (
        None
        if act is None or act >= cutoff
        else out["first_state_ms"] is not None and out["first_state_ms"] < act
    )
    if act is not None and act < cutoff:
        j = act // 2
        for i, part in ((8, "base"), (15, "tcp"), (49, "object")):
            out[part + "_gap_at_rule_mm"] = float(
                np.linalg.norm(a[j, i : i + 3] - b[j, i : i + 3]) * 1000
            )
    return out


def rule_options(row):
    """Conditional on the observed H1 proposal and visible measurements only.

    All arms can be compared up to the first action disagreement with this tape.
    A natural transition or a current busy tick supplies no new motion to veto.
    """
    options = dict.fromkeys(("C0", "C1", "C2", "C3"), "KEEP")
    if not row["move"]:
        return options
    if row["iters"] >= 5:
        options["C1"] = "RELEASE"
    if (
        row["dz_mm"] >= 0
        or not row["usable"]
        or not row["dual_proxy"]
        or not row["support_proxy"]
        or abs(row["z"]) > 15
        or row["xy"] > 15
        or row["progress"] is None
    ):
        return options
    if row["xy"] <= 9 and row["consecutive"] >= 6:
        action = "RELEASE"
    elif row["wait_age"] < 18:
        action = "WAIT"
    else:
        return options
    if row["progress"] <= 2:
        options["C2"] = action
    if (
        row.get("lower") is not None
        and row["bottom"] <= 5
        and row["lower"] < 0
        and row["lower"] + row["wrist"] <= 20
    ):
        options["C3"] = action
    return options


def estimate_check(choice, projected, proposals, views, goal):
    """Alternate geometry and reference arithmetic, independent of the deployed rule."""
    from types import SimpleNamespace

    from .review import prefix_audit as audit

    v = SimpleNamespace(
        tcp=projected[8:11],
        q_xyzw=projected[11:15],
        yaw=projected[42],
        position=projected[30:33],
        q_wxyz=projected[48:52],
    )
    now = choice["now"]

    def close(x, y):
        check(math.isclose(x, y, abs_tol=1e-8, rel_tol=1e-11), "geometric replay mismatch")

    close(now["xy"], 1000 * math.dist(goal, v.position[:2]))
    close(now["z"], 1000 * v.tcp[2] - 530)
    check(
        now["dual_proxy"] == (projected[36] == 3) and now["support_proxy"] == (projected[37] == 4),
        "proxy differs",
    )
    info = choice["estimate"]
    if info is None:
        check(now["progress"] is None, "missing reference estimate")
        return
    live = [proposals[z["cid"]] for z in choice["activity"]]
    check(
        len(live) == choice["confirmed"] and all(z["state"] == "sent" for z in live),
        "history mismatch",
    )
    close(now["progress"], 1000 * (views[live[-1]["tick"]][10] - v.tcp[2]))
    signed = 1000 * sum(z["packet"][5] for z in live)
    ez = 1000 * views[live[0]["tick"]][10] + signed
    dz = 1000 * audit.g1(v, (goal[0] - 0.045, goal[1], 0.625))[2]
    budget = ez + 1000 * choice["candidate"][5] + dz - 1000 * v.tcp[2]
    value = dict(
        wrist=audit.wrist_mm(v),
        bottom=audit.bottom_mm(v),
        retreat=dz,
        old_increment=-1000 * live[-1]["packet"][5],
        accumulated=-signed,
        accumulated_loss=1000 * v.tcp[2] - ez,
        projected=budget,
        lower=budget - 20,
        upper=budget + 5,
    )
    for k, m in value.items():
        close(m, info[k])


def details(folder, cell, post, rec, cmds, views, tag):
    """A decision is not a motion. Keep both, together with outcomes on the actual tape only."""
    origin = cell["origin_step"]
    ops = {q["propose"]: q for q in cmds}
    by_tick = {q["tick"]: q for q in rec["proposals"]}
    proposals = {int(q["packet"][1]): q for q in rec["proposals"] if q["packet"][0]}
    binds = trace.splines(folder)[1] if any(q["rx"] == "submit" for q in cmds) else {}
    at = [5 * z["tick"] for z in rec["choices"]]
    records = []
    deposits = {}
    live = set(("C0", "C1", "C2", "C3")) - {cell["arm"]}
    choices = {}
    common = 0
    if at:
        positions = retreat.wrist(post[at])
    for ix, z in enumerate(rec["choices"]):
        t = z["tick"]
        pos = 5 * t
        pkt = z["candidate"]
        q = by_tick[t]
        c = ops.get(t)
        v = views[t]
        goal = measure.goals(cell["template"])[z["goal"] - 1][1]
        estimate_check(z, v, proposals, views, goal)
        check(
            z["wait_count"] <= 18
            and z["iters"] <= 8
            and (z["action"] != "WAIT" or z["now"]["wait_age"] < 18)
            and (q["packet"] == pkt if z["action"] == "KEEP" else not q["packet"][0]),
            "invalid extra wait or silent rewrite",
        )
        item = dict(
            tag,
            tick=t,
            ms=t * 10,
            placement=z["placement"],
            epoch=z["epoch"],
            version=z["goal"],
            iters=z["iters"],
            confirmed=z["confirmed"],
            sent_before=z["sent"],
            action=z["action"],
            native=z["default"],
            move=pkt[0] == 1,
            dz_mm=1000 * pkt[5],
            source=z["source"],
            ready=z["ready"],
            wait_start=z["wait_start"],
            wait_count=z["wait_count"],
            activities=z["activity"],
            **z["now"],
            **(z["estimate"] or {}),
        )
        alternatives = rule_options(item)
        check(alternatives[cell["arm"]] == z["action"], "rule mismatch")
        for arm in sorted(live):
            item["prefix_" + arm] = alternatives[arm]
            if alternatives[arm] != z["action"]:
                choices[arm] = dict(
                    tag,
                    other=arm,
                    matched=ix,
                    first_tick=t,
                    placement=z["placement"],
                    actual=z["action"],
                    alternative=alternatives[arm],
                    candidate_dz_mm=item["dz_mm"],
                    actual_proposal_cid=c["cid"] if c else None,
                    sent=c["state"] == "sent" if c else False,
                    rx=c["rx"] if c else None,
                    drive_ms=c["drive_ms"] if c else None,
                    witness=digest(z),
                    alternative_outcome=None,
                )
        live.difference_update(choices)
        if live:
            common += 1
        # From here onward only actual physical evidence, never input to alternatives.
        own = post[pos]
        item.update(
            tcp_z_mm=1000 * float(own[17]),
            wrist_mm=float(positions[ix]),
            true_b=bool(int(own[61]) & 4),
            true_pads=int(own[59]),
            true_xy_mm=1000 * math.dist(own[49:51], goal),
            true_speed_mm_s=1000 * float(np.linalg.norm(own[56:59])),
            object_z_mm=1000 * float(own[51]),
            proposal_cid=None if not c else c["cid"],
            state=q["state"],
            rx=c["rx"] if c else None,
            rx_tick=c["rx_tick"] if c else None,
        )
        previous = deposits.get(z["placement"])
        if previous and item["progress"] is not None:
            item["prev_end_mm"] = previous["ref_end_mm"]
            item["ref_miss_mm"] = item["tcp_z_mm"] - previous["ref_end_mm"]
            item["proxy_error_mm"] = (
                item["ref_miss_mm"] - item["accumulated_loss"] if z["estimate"] else None
            )
            item["last_bind_progress_mm"] = previous["bind_z_mm"] - item["tcp_z_mm"]
            item["actual_static_margin_mm"] = (
                item["retreat"] - item["ref_miss_mm"] + item["dz_mm"] if z["estimate"] else None
            )
        if c and c["rx"] == "submit":
            j, a, b = binds[c["cid"]]
            k = j - origin
            check(k == c["rx_tick"] * 5 and c["drive_ms"] == 2 * k, "motion not bound")
            item.update(
                ref_start_mm=a,
                ref_end_mm=b,
                bind_z_mm=1000 * float(post[k, 17]),
                bind_ms=2 * k,
                bind_bias_mm=1000 * float(post[k, 17]) - a,
                proposal_to_bind_ms=2 * k - 10 * t,
                at_bind_support=bool(int(post[k, 61]) & 4),
            )
            deposits[z["placement"]] = item
        records.append(item)
    for arm in live:
        choices[arm] = dict(
            tag, other=arm, matched=common, first_tick=None, alternative_outcome=None
        )
    stamps = Counter(z["action"] for z in records)
    bound = [q for q in cmds if q["phase"] == "DESCEND_PLACE" and q["op"] == "submit"]
    plus = 0
    times = []
    for z in records:
        if z["action"] == "WAIT":
            i = z["tick"]
            j = next((k["tick"] for k in rec["proposals"] if k["tick"] > i), None)
            times.append([i, j])
            plus += j - i if j is not None else 0
    return (
        records,
        [choices[k] for k in sorted(choices)],
        dict(
            opportunities=len(records),
            place_segments=len({r["placement"] for r in records}),
            place_reached=any(k[1] == "DESCEND_PLACE" for k in rec["policy"]["trace"]),
            ruled_wait=stamps["WAIT"],
            wait_intervals=times,
            wait_until_next_decision_ms=10 * plus,
            ruled_release=stamps["RELEASE"],
            earliest_rule_ms=next((z["ms"] for z in records if z["action"] != "KEEP"), None),
            motion_proposals=len(bound),
            motion_sent=sum(q["state"] == "sent" for q in bound),
            motion_accepted=sum(q["accepted"] for q in bound),
            motion_driven=sum(q["drive_ms"] is not None for q in bound),
            motion_withdrawn=sum(q["state"] == "withdrawn" for q in bound),
            motion_busy=sum(q["rx"] == "busy" for q in bound),
            choice_digest=digest(rec["choices"]),
            prefix_differences=len(choices) - len(live),
        ),
    )


def dose(folder, cell, ev, marks, cmds, attempts, causal):
    effects = plant.efforts(folder, cell["origin_step"], ev, marks, cmds, cell["phase"])
    logged = causal["contact"]["disturbances"] if causal else None
    waves = plant.perturbations(folder, cell, ev, marks, attempts, logged)
    return effects, waves


def segments(folder, cell, post, choices, cmds, events, label):
    """Audit reference stacking and actual response. Do not drop unfinished segments."""
    from .clearance import SCENE, Geometry, partition

    geo = Geometry(SCENE)
    by = {}
    for d in choices:
        by.setdefault(d["placement"], []).append(d)
    if not by:
        return []
    origin = cell["origin_step"]
    feed = list(h.FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
    binding = trace.splines(folder)[1] if any(q["rx"] == "submit" for q in cmds) else {}
    header = sorted(by)
    summaries = []
    valid = [q for q in cmds if q["accepted"]]
    for i, place in enumerate(header):
        decision = by[place]
        moves = [q for q in decision if q["rx"] == "submit"]
        start = decision[0]["tick"]
        finish = by[header[i + 1]][0]["tick"] if i + 1 < len(header) else 4200
        assigned = [q for q in valid if start <= q["propose"] < finish]
        opened = next(
            (
                q
                for q in assigned
                if q["phase"] == "RELEASE" and q["rx"] == "grip" and q["payload"][0] >= 0.035
            ),
            None,
        )
        op = opened["rx_tick"] * 5 if opened else None
        first = next((q for q in assigned if q["phase"] == "RETRACT" and q["rx"] == "submit"), None)
        first_up = first["drive_ms"] // 2 if first else None
        row = dict(
            label,
            placement=place,
            segment_start_ms=start * 10,
            real_moves=len(moves),
            sent=sum(d["state"] == "sent" for d in decision),
            confirmed_before_last=decision[-1]["confirmed"],
            withdrawn=sum(d["state"] == "withdrawn" for d in decision),
            busy=sum(d["rx"] == "busy" for d in decision),
            waits=sum(d["action"] == "WAIT" for d in decision),
            early_release=any(d["action"] == "RELEASE" for d in decision),
            first_changed_ms=next((d["ms"] for d in decision if d["action"] != "KEEP"), None),
            open_ms=measure.ms(op),
            first_retract_ms=measure.ms(first_up),
            native_release=any(
                d["native"] == "RELEASE" and d["action"] == "KEEP" for d in decision
            ),
        )
        if op is not None:
            xy = (
                measure.goals(cell["template"])[-1][1]
                if not (cell["template"] == "F4" and op < 5300)
                else (0.425, 1.18)
            )
            row.update(
                open_pads=int(post[op, 59]),
                open_supported=bool(int(post[op, 61]) & 4),
                open_xy_mm=1000 * math.dist(post[op, 49:51], xy),
                open_z_mm=1000 * float(post[op, 51]),
                open_tcp_mm=1000 * float(post[op, 17]),
                open_force_N=float(post[op, 60]),
            )
        if moves:
            for u, v in zip(moves, moves[1:], strict=False):
                check(abs(u["ref_end_mm"] - v["ref_start_mm"]) < 1e-7, "descent chain broken")
            j = moves[0]["bind_ms"] // 2
            end = op if op is not None else min(len(post), finish * 5)
            check(end > j, "no observed descent span")
            proxy = moves[0]["tcp_z_mm"] + math.fsum(d["dz_mm"] for d in moves)
            support = (post[j:end, 61].astype(int) & 4) != 0
            z0 = moves[0]["bind_z_mm"]
            requested = -math.fsum(d["dz_mm"] for d in moves)
            row.update(
                first_bind_ms=j * 2,
                initial_bias_mm=moves[0]["bind_bias_mm"],
                proposal_bias_mm=moves[0]["tcp_z_mm"] - moves[0]["ref_start_mm"],
                requested_down_mm=requested,
                actual_down_to_open_mm=z0 - row["open_tcp_mm"] if op is not None else None,
                first_support_ms=(j + int(support.argmax())) * 2 if support.any() else None,
                support_ms=int(support.sum()) * 2,
                span_ms=2 * (end - j),
                last_end_mm=moves[-1]["ref_end_mm"],
                proxy_end_mm=proxy,
                cap_at_last_bind_mm=moves[-1]["ref_end_mm"] + 140 - moves[-1]["bind_z_mm"],
            )
            for k, m in enumerate(moves):
                a = m["bind_ms"] // 2
                b = moves[k + 1]["bind_ms"] // 2 if k + 1 < len(moves) else end
                st = post[a:b]
                m.update(
                    until_ms=2 * b,
                    support_steps=int(((st[:, 61].astype(int) & 4) != 0).sum()),
                    dual_steps=int((st[:, 59] == 3).sum()),
                    sample_count=b - a,
                    down_mm=1000 * float(post[a, 17] - post[b, 17]) if b < len(post) else None,
                )
            if first is not None:
                check(op is not None and op < first_up, "retract before opening")
                k, a, b = binding[first["cid"]]
                check(
                    first_up == k - origin and abs(a - moves[-1]["ref_end_mm"]) < 1e-7,
                    "retract binding",
                )
                hi = min(
                    [
                        int(e["step"]) - origin
                        for e in events
                        if int(e["step"]) > k and e["event"] != "busy"
                    ]
                    + [len(post), 21000]
                )
                data = post[first_up:hi]
                check(len(data) > 0, "missing retract")
                height = 1000 * float(data[0, 17])
                observed = 1000 * feed[first["check"]][10]
                margin = b - height
                proxy_margin = proxy + first["payload"][2] * 1000 - observed
                low = retreat.wrist(data)
                component = partition(geo, post, first_up, first_up + int(low.argmin()))
                check(
                    abs(component["wrist_mm"] - float(low.min())) < 1e-7,
                    "wrist minimum disagreement",
                )
                row.update(component)
                if len(data) > 77:
                    row.update(
                        {
                            "at154_" + k: v
                            for k, v in partition(geo, post, first_up, first_up + 77).items()
                        }
                    )

                row.update(
                    up_cid=first["cid"],
                    anchor_mm=a,
                    endpoint_mm=b,
                    up_dz_mm=b - a,
                    at_up_mm=height,
                    down_after_open_mm=row["open_tcp_mm"] - height,
                    actual_margin_mm=margin,
                    proxy_margin_mm=proxy_margin,
                    offset_mm=proxy_margin - margin,
                    check_to_bind_mm=height - observed,
                    drop_before_next_mm=height - 1000 * float(data[:, 17].min()),
                    wrist_min_mm=float(low.min()),
                    wrist_min_ms=2 * (first_up + int(low.argmin())),
                    up_window_ms=2 * len(data),
                )
        summaries.append(row)
    return summaries


def verification_points(tag, rec, views, post, win, cell):
    """Outcome-blind choice at t, then independent same-time and terminal readouts."""
    out = []
    total = min(len(post), 21000)
    intervals = measure.intervals(win)
    first_stop = next((a for a in rec["policy"]["trace"] if a[1] == "ABORTED"), None)
    for d in rec["policy"]["decisions"]:
        if d["point"] not in ("refusal", "verify", "D3_recover_b", "D3_recover_a"):
            continue
        t = int(d["tick"])
        view = views[t]
        k = t * 5
        reach = min(k, total - 1)
        goal = next(xy for j, xy in reversed(measure.goals(cell["template"])) if j <= k)
        src = int(rec["vision"][t]["source_tick"])
        visual_error = 1000 * math.dist(view[30:32], goal)
        actual_error = 1000 * math.dist(post[reach, 49:51], goal)
        source_error = 1000 * math.dist(post[min(5 * src, total - 1), 49:51], goal)
        ok = bool(win[k]) if k <= total else None
        streak = next(([a, b] for a, b in intervals if a <= k < b), None)
        public_pass = bool(
            int(view[37]) & 4
            and not view[36]
            and visual_error <= 15
            and 1000 * math.hypot(*view[33:36]) < 15
        )
        out.append(
            dict(
                tag,
                tick=t,
                ms=t * 10,
                point=d["point"],
                choice=d["choice"],
                reason=d.get("reason"),
                source=src,
                lag_ms=10 * (t - src),
                remaining_s=(4200 - t) * 0.01,
                estimated_need_s=d.get("t_need"),
                public_pass=public_pass,
                visible_xy_mm=visual_error,
                visible_mm_s=1000 * math.hypot(*view[33:36]),
                visible_B=bool(int(view[37]) & 4),
                visible_pads=int(view[36]),
                actual_sample_ms=2 * reach,
                actual_xy_mm=actual_error,
                source_xy_mm=source_error,
                actual_mm_s=1000 * math.hypot(*post[reach, 56:59]),
                actual_B=bool(int(post[reach, 61]) & 4),
                actual_pads=int(post[reach, 59]),
                object_z_mm=1000 * float(post[reach, 51]),
                cutoff_pass=ok,
                passing_ends_from_ms=2 * streak[0] if streak else None,
                passing_ends_to_ms=2 * (streak[1] - 1) if streak else None,
                observed_end_ms=total * 2,
                last_observed_pass=bool(win[total]),
                hold_tick=None if not first_stop else first_stop[0],
            )
        )
    return out
