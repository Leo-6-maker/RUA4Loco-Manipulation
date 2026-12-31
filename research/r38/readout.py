"""Cold, read-only R38 extraction. Never execute the simulator or issue a receipt."""

from __future__ import annotations

import numpy as np

from research.r35b.b13_evidence import restore
from research.r36_j1_results import measure, mechanisms, pairs
from research.r36b import evidence
from research.r37 import forensics, grade, join, replay, results, seal
from research.r37.records import check, data, digest, sha

from . import design
from .tail import BINARY_SHA


def prefix(row, folder, post, events, candidate, cell):
    """Counter-cut the logged trajectory, never fill a missing endpoint."""
    h = next(
        (int(e["step"]) - cell["origin_step"] for e in events if e["event"] == "release"), None
    )
    short = 21300 if h is None else min(21300, h + 120)
    old = row["at42"]
    if len(post) > short:
        f, *_ = measure.endpoint(post[:short], events, measure.goals(cell["template"]))
        old = f["at42"]
    if h is not None and h < len(post):
        check(np.all(post[h:, 2] == 3) and np.all(post[h:, 3] == post[h, 3]), "release left hold")
        check(events[-1]["event"] == "release" or not row["safe"], "command after release")
        if candidate["policy"]["aborted"]:
            check(not candidate["policy"]["claimed_success"], "post-release claim")
    t = candidate["policy"]["done_tick"]
    # The old short trace follows 120 steps of HOLD; the logical decision is earlier.
    logical = min(4200, t if t is not None and t >= 0 else row["observed"] // 5)
    return dict(
        release_step=h,
        old_end=min(short, len(post)),
        old_at42=old,
        extra_hold_steps=max(0, len(post) - short),
        logical_s=logical / 100,
        physical_end_s=min(len(post), short) / 500,
    )


def exposure(r):
    wait = next(
        (
            p
            for p in r["proposals"]
            if p["proposal"] and p["proposal"]["reason"] == "R37_WAIT" and p["state"] == "idle"
        ),
        None,
    )
    w = r["repeat"] or {}
    t = w.get("target")
    selected = next((p for p in r["proposals"] if p["tick"] == t), None)
    return dict(
        first_wait=(wait or {}).get("tick"),
        injection_tick=t,
        injection_delivered=w.get("delivered", False),
        injection_original_source=w.get("original_source"),
        injection_source=w.get("source"),
        natural_drop=w.get("already_dropped"),
        selected_repeat=bool(
            selected
            and w.get("delivered")
            and selected["source_tick"] == w["source"]
            and selected["proposal"]
        ),
        extra_waits=sum(
            (p["proposal"] or {}).get("reason") == "R38_EXTEND" for p in r["proposals"]
        ),
    )


def one(stage, order, *, registry=design):
    root = registry.target(stage)
    c = registry.matrix(stage)[order - 1]
    record = data(seal.checked(root, c))
    folder = root / c["run_id"]
    seal.validate_row(root, c, record)
    # Anonymous re-freeze and a separate array implementation precede the command join.
    post, events, marks, physical, facts, attempts, windows, ex, pack = results.fresh(
        folder, c, record
    )
    ticket = data(registry.spent(stage))
    reg = data(folder / "inputs.json")
    check(
        reg["cell"] == c
        and reg["credential"] == digest(ticket)
        and reg["E"] == ticket["E"]
        and reg["actual_testbed"] == BINARY_SHA
        and sha(root / "assigned.json") == ticket["matrix"],
        "run binding",
    )
    r = data(folder / "record.json")
    ca = data(folder / "causal.json")
    g = data(folder / "grade.json")
    s = restore(folder, r)
    evidence.durable(folder, s)
    check(replay.replay(c, s, r) == ca["replay"], "replay differs")
    stamp = join.prefix_terminal(s, r, c["origin_step"])
    check(join.contact_audit(folder, physical, c, stamp=stamp) == ca["contact"], "exposure")
    identity = digest(r["binding"]["policy"])
    check(r["binding"]["policy"]["effect"]["method"] == c["arm"], "incorrect variant")
    cmds = forensics.chronology(folder, c, r, ca, events, identity)
    if record["proceed"]:
        settlement = mechanisms.receipts(
            folder, c, facts, windows, cmds, data(grade._ticket(folder)), g, r
        )
    else:
        settlement = dict(g["outcome"], claim_tick=r["online"]["claim_tick"])
    effort, waves = forensics.dose(folder, c, events, marks, cmds, attempts, ca)
    row = dict(c)
    row.pop("disturbances")
    row.update(facts, **ex)
    row.update(settlement)
    results.check_packet(pack, row, attempts)
    info = r["policy"]
    row.update(effort)
    row.update(prefix(row, folder, post, events, r, c))
    row.update(exposure(r))
    row.update(
        assigned=True,
        started=True,
        dispatched=(folder / "start.json").is_file(),
        finished=record["proceed"],
        status=record["status"],
        cost_s=record["cost_s"],
        execution=ticket["E"],
        sealed_utc=record["utc"],
        dispatched_utc=data(folder / "dispatch.json")["utc"],
        checked_sha=sha(seal.checked(root, c)),
        folder_digest=digest(record["files"]),
        policy_identity=identity,
        terminal_phase=info["final_phase"],
        abort_reason=info["abort_reason"] or None,
        done_tick=info["done_tick"],
        decision_count=len(s.decisions),
        base_repositions=info["base_reposition_count"],
        recoveries=info["recovery_attempts"],
        actions=info["recovery_actions"],
        signed_success=bool(row["full_acceptance"] and row["caller_received"]),
        first_drive_count=sum(x["drive_ms"] is not None for x in cmds),
        proxy_count=sum(x["proxy_ms"] is not None for x in cmds),
        writes=len(r["sent"]),
        withdrawals=len(r["withdrawn"]),
        accepted=sum(x["accepted"] for x in cmds),
        busy=sum(x["rx"] == "busy" for x in cmds),
        packet_hash=digest(pack),
        commands_hash=digest(cmds),
        scorer_hash=sha(folder / "physical.json"),
        controller_readback=ca["controls"]["status"],
    )
    return dict(
        row=row,
        cmds=cmds,
        record=r,
        attempts=attempts,
        packet=pack,
        waves=waves,
        controls=ca["controls"],
        events=events,
        post=post,
        folder=folder,
        windows=windows,
        cell=c,
        marks=marks,
    )


def release_motion(a, post):
    """Object displacement from each opening to real detachment. Censor at next close."""
    if a["open_ms"] is None:
        return {}
    k = a["open_ms"] // 2
    stop = a["cutoff_ms"] // 2
    x = post[k:stop]
    xyz = x[:, 49:52]
    support = (x[:, 61].astype(int) & 4) != 0
    b = measure.first(support)
    result = dict(
        first_support_from_open_ms=measure.ms(b),
        open_position_mm=(xyz[0] * 1000).tolist(),
        opening_jaw_mm=(1000 * x[0, 45:47]).tolist(),
    )
    if a["detach_ms"] is None:
        return result
    j = (a["detach_ms"] - a["open_ms"]) // 2
    rise = measure.first(support, j)
    v = (xyz[j] - xyz[0]) * 1000
    after = (xyz[j:] - xyz[j]) * 1000
    result.update(
        jaw_motion_mm=1000 * float(np.mean(x[j, 45:47] - x[0, 45:47])),
        detached_mm=(xyz[j] * 1000).tolist(),
        open_to_detach_mm=v.tolist(),
        open_to_detach_norm_mm=float(np.linalg.norm(v)),
        detach_before_support_ms=None if rise is None else 2 * (rise - j),
        b_at_detach=bool(support[j]),
        first_support_lag_ms=None if b is None else 2 * (b - j),
        post_detach_max_xy_mm=float(np.linalg.norm(after[:, :2], axis=1).max()),
        drift_200ms_mm=float(np.linalg.norm(after[100, :2])) if len(after) > 100 else None,
        drift_800ms_mm=float(np.linalg.norm(after[400, :2])) if len(after) > 400 else None,
        drift_1200ms_mm=float(np.linalg.norm(after[600, :2])) if len(after) > 600 else None,
    )
    return result


def _cmd(q):
    if q is None:
        return None
    return {
        k: q[k]
        for k in (
            "cid",
            "propose",
            "sent_tick",
            "rx_tick",
            "op",
            "drive_ms",
            "proxy_ms",
            "phase",
            "payload",
            "accepted",
        )
    }


def _open(q):
    return q["op"] == "grip" and q["payload"][0] >= 0.035


def change(a):
    r = a["record"]
    row = a["row"]
    for z in a["attempts"]:
        z.update(release_motion(z, a["post"]))
    diff = next((x for x in r["shadow"] if x["base"] != x["actual"]), None)
    check(diff is None or diff == r["shadow"][-1], "shadow continued")
    row.update(
        visible_fork=diff is not None,
        fork_tick=None,
        fork_source=None,
        sustained=False,
        disposition="no_fork",
        effect_tick=None,
        real_effect_ms=None,
    )
    if diff is None:
        return
    t = diff["tick"]
    row.update(
        fork_tick=t,
        fork_source=diff["source"],
        base_choice=diff["base"],
        action=diff["actual"],
        disposition="no_applied_change",
    )
    later = [q for q in a["cmds"] if q["propose"] >= t]
    first = next((q for q in later if q["accepted"]), None)
    a["fork"] = dict(
        diff,
        first_write=_cmd(next((q for q in later if q["state"] == "sent"), None)),
        first_accept=_cmd(first),
    )
    if first is None:
        return
    row.update(
        effect_tick=first["rx_tick"],
        next_op=first["op"],
        next_drive_ms=first["drive_ms"],
        next_proxy_ms=first["proxy_ms"],
        next_cid=first["cid"],
    )
    if diff["actual"] == "EXTEND":
        if first["op"] == "submit" and first["payload"][2] < 0:
            row["disposition"] = "delay_down"
            return
        if _open(first):
            z = next((z for z in a["attempts"] if z["open_ms"] == first["proxy_ms"]), None)
            if z and z["detach_ms"] and z["jaw_motion_mm"] > 0:
                row.update(
                    sustained=True, disposition="skip_down_open", real_effect_ms=z["detach_ms"]
                )
    elif diff["actual"] in ("ARM", "BASE"):
        # A pre-existing open jaw does not count as initiation of a recovery.
        m = next((q for q in later if q["accepted"] and q["op"] in ("submit", "walk")), None)
        if not m:
            return
        k = m["rx_tick"] * 5
        z = a["post"]
        cols = slice(8, 10) if m["op"] == "walk" else slice(15, 18)
        start = measure.first(np.linalg.norm(z[k:21000, cols] - z[k, cols], axis=1) >= 0.001)
        a["fork"]["first_recovery"] = _cmd(m)
        if start is not None and (m["drive_ms"] is not None or m["proxy_ms"] is not None):
            row.update(
                sustained=True, disposition="recovery_" + m["op"], real_effect_ms=2 * (k + start)
            )
    elif diff["actual"] == "WAIT_OPEN":
        row["disposition"] = "pending_open_pair" if _open(first) else "no_open_after_wait"


def _slices(a):
    c, r = a["cell"], a["record"]
    if a["row"]["finished"]:
        timeline = pairs.timeline({}, r, a["cmds"])
    else:
        timeline = pairs.timeline({}, r, [])
        for cmd in a["cmds"]:
            timeline["write"][cmd["sent_tick"] * 10].append((cmd["op"], tuple(cmd["payload"])))
    del timeline["row"]
    timeline["choice"] = {
        x["tick"] * 10: x["method_action"] for x in r["choices"] if "method_action" in x
    }
    a["line"] = timeline
    a["before"] = measure.states(a["folder"])[: c["origin_step"]]
    return a


def difference(left, right):
    """Cold pair chronology, independent of a candidate-side local comparison."""
    x, y = _slices(left), _slices(right)
    a = x["row"]
    out = pairs.physical(x["post"], y["post"])
    early = pairs.physical(x["before"], y["before"])["first_state_ms"]
    out["early_ms"] = early - len(x["before"]) * 2 if early is not None else None
    horizon = 2 * out["common_steps"]
    for case in (x, y):
        if not case["row"]["finished"]:
            # The receiver kept passive samples for 20 s after the task ended.
            # Compare decisions only through the last jointly known proposal.
            horizon = min(horizon, (case["record"]["proposals"][-1]["tick"] + 1) * 10)
            out["command_comparison_end_exclusive_ms"] = horizon
    trace = {}
    for k in x["line"]:
        if (not a["finished"] or not y["row"]["finished"]) and k in (
            "rx",
            "accepted",
            "drive",
            "opportunity",
        ):
            out["first_" + k + "_ms"] = None
            continue
        left_line, r = x["line"][k], y["line"][k]
        t, u, v = pairs.divergence(
            {i: w for i, w in left_line.items() if i < horizon},
            {i: w for i, w in r.items() if i < horizon},
        )
        out["first_" + k + "_ms"] = t
        if t is not None:
            trace[k] = dict(ms=t, candidate=u, reference=v)
    # No comparison of host timestamps, CPU solve times or random IDs.
    raw = []
    for case in (x, y):
        feed = np.fromfile(case["folder"] / "feed.bin", dtype="<f8").reshape(-1, 53)
        raw.append(np.delete(feed, [3, 46, 52], axis=1))
    n = min(len(raw[0]), len(raw[1]), 4200)
    start = measure.first((raw[0][:n] != raw[1][:n]).any(axis=1))
    out["first_body_feedback_ms"] = None if start is None else 10 * start
    f = a["fork_tick"]
    out["earlier_physical"] = (
        None
        if f is None
        else any(q is not None and q < 10 * f for q in (out["first_state_ms"], out["early_ms"]))
    )
    out["earlier_write"] = (
        None if f is None else out["first_write_ms"] is not None and out["first_write_ms"] < f * 10
    )
    out["earlier_input"] = (
        None
        if f is None
        else any(
            q is not None and q < 10 * f
            for q in (out["first_selected_ms"], out["first_body_feedback_ms"])
        )
    )
    return out, trace
