"""Read-only B3.1 adjudication. No dispatch and no substitution of missing cells."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import struct
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from statistics import median

from rua.harness.mobile import MobileRequest
from rua.harness.receipts import OPS

from .. import b13_evidence as evidence
from .. import judge as truth
from .. import settle, xr
from ..b2.intake import GOAL, INIT, ORIGIN, ROOT, digest, load, require, same, sha
from ..b13_gates import verify_gates
from ..b13_terminal import read_terminal
from ..payload import agrees

MATRIX = ROOT / "research/r35b/b3/preregistration.json"
MATRIX_SHA = "6298150d621d7a8c056650776797d96ab00d07fca5075e2a74a6a494a72c88fb"
TRUTH_SHA = "3829bed5f124bdf5555a54621b3caff5a40d69e5a81c2045b1d4b478e1876758"
G2 = ROOT / "reports/r35b/manifest.json"
END = ORIGIN + 21000
CONFLICT = {"arm_busy", "selection_unobserved"}


def _inputs(folder, cell, review):
    require(digest(MATRIX) == MATRIX_SHA, "preregistration changed")
    reg = load(MATRIX)
    require(
        folder.name == cell["run_id"]
        and any(same(c, cell) for c in reg["cells"])
        and re.fullmatch("[a-f0-9]{40}", review["execution_sha"])
        and re.fullmatch("[a-f0-9]{64}", review["config_sha256"]),
        "unregistered cell or review",
    )
    require(
        digest(G2) == reg["committed_files"]["reports/r35b/manifest.json"]
        and digest(Path(truth.__file__)) == TRUTH_SHA,
        "frozen source changed",
    )
    expected = dict(
        **cell,
        family="F1",
        seed=0,
        obs_mode="oracle",
        async_rt=True,
        dirty=False,
        assets=reg["assets"],
        sha=review["execution_sha"],
        config_sha256=review["config_sha256"],
        matrix_sha256=MATRIX_SHA,
        judge=TRUTH_SHA,
        cache=load(G2)["private_cache_before_launch"],
        dist=sha((INIT + "\n").encode()),
    )
    inputs = load(folder / "inputs.json")
    for k, v in expected.items():
        require(k in inputs and same(inputs[k], v), "input differs: " + k)
    require(digest(folder / "disturbances.txt") == expected["dist"], "F1 script")
    return inputs


def _window(states, end):
    """Absolute, half-open physical steps, with a strictly prior simultaneous lift."""
    start = end - 100
    if start < ORIGIN or end > len(states):
        return None
    lifted = any(x[59] == 3 and x[61] == 0 and x[51] >= 0.580 for x in states[ORIGIN:start])
    return lifted and all(
        r[0] == i
        and r[61] in (4, 5, 6, 7)
        and r[59] == 0
        and math.dist(r[49:51], GOAL) <= 0.015
        and math.hypot(*r[56:59]) < 0.015
        for i, r in enumerate(states[start:end], start)
    )


def _clocks(v, entry, frame, observed, decision, send, app, rpc, frames, latest):
    def ms(a, b):
        return None if a is None or b is None else (a - b) / 1e6

    f, arrival, visible = frame
    sent = send.get("send_ns")
    receipt = app.get("mono_ns")
    received = frames.get(app.get("tick"))
    return dict(
        proposal_capture_ms=1000 * (f[1] - f[2]),
        latest_capture_ms=v["sensor_age_ms"],
        proposal_latest_sim_ms=v["frame_advance_ms"],
        latest_rx_sim_ms=10 * (app["tick"] - v["latest_tick"]) if app else None,
        rx_apply_sim_ms=app.get("apply_delay_ms"),
        proposal_wall_ms=ms(sent, arrival),
        latest_wall_ms=ms(sent, v["arrival_ns"]),
        latest_wire_ms=ms(v["arrival_ns"], int(latest[3])),
        latest_visibility_ms=ms(v["visible_ns"], v["arrival_ns"]),
        proposal_visibility_ms=ms(visible, arrival),
        observe_ms=ms(observed, visible),
        decision_ms=ms(decision, arrival),
        policy_ms=ms(decision, observed),
        decision_send_ms=ms(sent, decision),
        decision_pending_ms=ms(entry["pending_ns"], decision),
        pending_send_ms=ms(sent, entry["pending_ns"]),
        pending_rpc_ms=ms(rpc.get("start_ns"), entry["pending_ns"]),
        rpc_ms=rpc.get("latency_ms"),
        rpc_to_dispatch_ms=ms(rpc.get("dispatch_ns"), rpc.get("start_ns")),
        dispatch_write_ms=ms(sent, rpc.get("dispatch_ns")),
        pending_permit_ms=ms(v["permit_ns"], entry["pending_ns"]),
        injection_ms=ms(v["wait_end_ns"], v["wait_start_ns"]),
        lock_after_wait_ms=ms(v["gate_ns"], v["wait_end_ns"]),
        gate_wall_age_ms=v["latest_wall_age_ms"],
        gate_send_ms=ms(sent, v["gate_ns"]),
        socket_ms=ms(send.get("end_ns"), sent),
        send_rx_ms=ms(receipt, sent),
        # Receipt can precede return from write(2). Preserve the signed interval.
        end_rx_ms=ms(receipt, send.get("end_ns")),
        rx_feed_event_ms=ms(receipt, int(received[0][3])) if received else None,
    )


def _distribution(commands):
    result = {}
    for k in commands[0]["clocks_ms"] if commands else ():
        xs = sorted(r["clocks_ms"][k] for r in commands if r["clocks_ms"][k] is not None)
        result[k] = dict(
            n=len(xs),
            missing=len(commands) - len(xs),
            median=median(xs) if xs else None,
            p95=xs[math.ceil(0.95 * len(xs)) - 1] if xs else None,
            maximum=max(xs, default=None),
        )
    return result


def _application(v, send, app, event, packet):
    """Join an observed plant event, distinguishing a busy refusal from a lost ACK."""
    if not app:
        return "withdrawn" if v["state"] == "withdrawn" else "unknown"
    cid = v["cid"]
    require(send and v["state"] != "withdrawn", f"unsent plant event {cid}")
    require(
        app["id"] == cid == int(event["id"])
        and app["event"] == event["event"]
        and app["mono_ns"] >= send["send_ns"]
        and app["tick"] >= v["latest_tick"]
        and app["step"] == ORIGIN + 5 * app["tick"],
        f"event clock or identity {cid}",
    )
    if not app["accepted"]:
        require(
            v["op"] == 1
            and app["event"] == "busy"
            and app["level"] == "rejected"
            and app["epoch"] == v["epoch"]
            and app["apply_step"] is None
            and agrees(packet, dict(event, event="submit")),
            f"unexpected rejection {cid}",
        )
        return "rejected"
    require(
        app["epoch"] == v["epoch"] + int(v["op"] in (2, 4)) and agrees(packet, event),
        f"wrong receipt {cid}",
    )
    k = app["apply_step"]
    if k is None:
        require(app["level"] == "unknown", f"missing first use {cid}")
    else:
        expected = "drive" if v["op"] in (1, 2, 4) else "inferred"
        require(
            k >= app["step"]
            and app["level"] == expected
            and app["apply_delay_ms"] == 2 * (k - app["step"]),
            f"wrong application {cid}",
        )
    return "received"


def _late(v, send, app):
    if v["op"] == 2:
        return []
    return [
        k
        for k, late in (
            ("proposal", v["proposal_tick"] >= 4200),
            ("write", bool(send) and v["latest_tick"] >= 4200),
            ("receipt", bool(app) and app["step"] >= END),
            ("application", app.get("apply_step") is not None and app["apply_step"] >= END),
        )
        if late
    ]


def _xr_check(session, rpc, v, send):
    if not session.host:
        return
    cid = v["cid"]
    if not rpc:
        require(v["reason"] in ("owner_fenced", "no_callback"), f"missing XR request {cid}")
        return
    require(
        rpc["request_id"] == f"r35b-{session.host.evidence['session']}-{cid}"
        and rpc["epoch"] == v["epoch"]
        and rpc["owner"] == v["owner"]
        and rpc["tool"] == xr.OPS[v["op"]]
        and rpc["payload_sha256"] == v["packet_sha256"]
        and rpc["sent"] is bool(send),
        f"XR identity {cid}",
    )
    if v["state"] == "unknown":
        return
    veto = v["state"] == "withdrawn"
    require(
        rpc["attempted"]
        and rpc["correlated"]
        and not rpc["err_code"]
        and rpc["terminal"] == "succeeded"
        and len(rpc["states"]) >= 2
        and rpc["states"][-1] == "succeeded"
        and all(x == "running" for x in rpc["states"][:-1])
        and rpc.get("local_veto") == (v["reason"] if veto else None)
        and rpc["completion"] == ("withdrawn" if veto else "commands_sent")
        and v["permit_ns"] <= rpc["start_ns"] <= rpc["dispatch_ns"] <= v["wait_start_ns"]
        and v["gate_ns"] <= send.get("end_ns", v["gate_ns"]) <= rpc["send_end_ns"] <= rpc["end_ns"],
        f"XR outcome {cid}",
    )


def _replacement(rows, decisions):
    for i, r in enumerate(rows):
        pos = r["decision_index"]
        nxt = decisions[pos + 1] if pos + 1 < len(decisions) else None
        following = rows[i + 1] if i + 1 < len(rows) else None
        v = r["vote"]
        r["next_decision_tick"] = nxt[0] if nxt else None
        r["next_id"] = following["cid"] if following else None
        r["redecision"] = bool(
            r["rollback"]
            and nxt
            and v["proposal_tick"] < nxt[0] < 4200
            and nxt[0] >= v["latest_tick"]
        )
        r["conflict_withdrawal"] = v["state"] == "withdrawn" and v["reason"] in CONFLICT
        # Only the immediate next non-idle proposal can replace a withdrawn
        # one. A string of N withdrawals can earn at most one replacement.
        r["effective_replacement"] = bool(
            r["conflict_withdrawal"]
            and r["redecision"]
            and following
            and following["cid"] > r["cid"]
            and following["phase"] == r["phase"]
            and following["vote"]["epoch"] == v["epoch"]
            and following["vote"]["owner"] == v["owner"]
            and following["vote"]["op"] == 1
            and following["vote"]["state"] == "sent"
            and following["level"] == "drive"
            and not following["late"]
        )


def _commands(session, ledger, apps, events, rollbacks):
    """Recompute every vote, including vetoes missing from the sent index."""
    s = session
    gates = verify_gates(s)
    frames = {
        int(r[0]): (r, a, v) for (r, a), v in zip(s.rows, s.visibility_ns, strict=True) if not r[29]
    }
    visible = {v: r for (r, _), v in zip(s.rows, s.visibility_ns, strict=True)}
    indexed = {a["id"]: (a, event) for a, event in zip(apps, events, strict=True)}
    require(
        len(indexed) == len(apps) and list(indexed) == [cid for cid in s.sent if cid in indexed],
        "duplicate, unsent or reordered event",
    )
    actions = [i for i, d in enumerate(s.decisions) if d[-1][0]]
    expected = [
        dict(tick=v["proposal_tick"], request=v["cid"], reason=v["reason"])
        for v in gates["votes"]
        if v["state"] == "withdrawn"
    ]
    require(rollbacks is None or same(rollbacks, expected), "rollback accounting")
    undo = {r["request"]: r for r in rollbacks or []}
    rpcs = s.host.evidence["requests"] if s.host else []
    attempts = {r["cid"]: r for r in rpcs if r["cid"] != s.revocation.get("denied_id")}
    require(
        len({r["cid"] for r in rpcs}) == len(rpcs)
        and list(attempts) == [v["cid"] for v in gates["votes"] if v["cid"] in attempts],
        "duplicate or reordered XR request",
    )
    rows = []
    for v, d, e in zip(gates["votes"], actions, ledger, strict=True):
        tick, arrival, ns, phase, p = s.decisions[d]
        cid = v["cid"]
        stamp = s.observed[d][2]
        send = s.sent.get(cid, {})
        app, event = indexed.get(cid, ({}, {}))
        rpc = attempts.get(cid, {})
        require(
            e["request"] == cid
            and e["session"] == s.session_id
            and e["epoch"] == v["epoch"]
            and e["tick"] == tick
            and e["op"] == OPS[v["op"]]
            and e["owner"] == v["owner"]
            and e["digest"] == sha(json.dumps(list(map(float, p)), allow_nan=False).encode())
            and (e["state"] == v["state"] or (e["state"] == "pending" and v["state"] == "unknown"))
            and ns <= e["pending_ns"] <= v["gate_ns"]
            and frames[tick][1] == arrival,
            f"journal identity {cid}",
        )
        if v["state"] != "unknown":
            require(
                e["pending_ns"] <= (v["permit_ns"] or v["gate_ns"])
                and v["gate_ns"] <= send.get("end_ns", v["gate_ns"]) <= e["terminal_ns"]
                and (cid not in s.withdrawn or e["terminal_ns"] <= s.withdrawn[cid]["ns"]),
                f"journal clock {cid}",
            )
        _xr_check(s, rpc, v, send)
        disposition = _application(v, send, app, event, p)
        require(
            e["disposition"] == disposition
            and e["received"] is (disposition == "received")
            and same(e["application"], app or None),
            f"ledger reconciliation {cid}",
        )
        rows.append(
            dict(
                run_id=s.task_id,
                session_id=s.session_id,
                cid=cid,
                epoch=v["epoch"],
                op=v["op"],
                decision_index=d,
                proposal_tick=tick,
                proposal_arrival_ns=arrival,
                proposal_visible_ns=frames[tick][2],
                observation_ns=stamp,
                decision_ns=ns,
                phase=phase,
                packet=list(p),
                pending_ns=e["pending_ns"],
                terminal_ns=e["terminal_ns"],
                vote=v,
                withdrawn=s.withdrawn.get(cid),
                rollback=undo.get(cid),
                xr=rpc or None,
                send=send or None,
                disposition=disposition,
                application=app or None,
                level=app.get("level", disposition),
                late=_late(v, send, app),
                unresolved=v["state"] == "unknown"
                or disposition == "unknown"
                or app.get("level") == "unknown",
                clocks_ms=_clocks(
                    v, e, frames[tick], stamp, ns, send, app, rpc, frames, visible[v["visible_ns"]]
                ),
            )
        )
    _replacement(rows, s.decisions)
    return gates, rows


def _negative(folder, cell, data, physical):
    """Forensics only. Never grant replay, receipt or task credit on an incomplete run."""
    s = evidence.restore(folder, data)
    final = load(folder / "settlement.json")
    run = cell["run_id"]
    task = read_terminal(folder, run, s.session_id)
    b = load(folder / "binding.json")
    start = load(folder / "start.json")
    require(
        task.status in ("unknown", "safety", "failed")
        and not task.effect_verified
        and task.reason != "archive_failure"
        and same(data["task"], asdict(task))
        and same(data["online"], final["forensic"]["online"])
        and same(final["binding"], b)
        and all(same(final[k], v) for k, v in asdict(task).items())
        and run == data["run_id"] == s.task_id == b["task_id"] == b["run_id"] == final["task_id"]
        and start["pid"] == b["pid"]
        and start["run_id"] == run
        and start["ns"] > 0
        and b["session_id"] == s.session_id
        and s.session_id
        and b["protocol"] == "B1.3-v1/R34"
        and b["origin_step"] == ORIGIN
        and b["request_sha256"] == sha(settle.canonical(asdict(MobileRequest(run))))
        and b["goal_sha256"] == sha(struct.pack("<2d", *GOAL))
        and b["policy"] == "H1+G1"
        and b["policy_sha256"] == settle.POLICY
        and b["plant_sha256"] == settle.PLANT
        and b["common_sha256"] == settle.COMMON
        and b["judge_sha256"] == TRUTH_SHA
        and b["transport"] == cell["transport"]
        and bool(s.host) == (cell["transport"] == "xr")
        and b["transport_id"] == (data["xr"]["session"] if s.host else s.session_id)
        and b["owner"] == s.initial_owner == (data["xr"]["owners"][0] if s.host else "direct")
        and b["scheduler"] == s.scheduler == cell["scheduler"]
        and b["delay_ms"] == s.delay_ms == cell["delay_ms"]
        and b["async_rt"] is s.async_rt is True
        and final["exit_code"] == data["exit_code"]
        and same(final["admission"], {str(k): v for k, v in s.checks.items()})
        and same(final["withdrawals"], data["withdrawn"])
        and not final["receipt_digest"]
        and not data["receipts_ok"],
        "incomplete-run identity or unsupported positive receipt",
    )
    uri = (folder / "receipts.sqlite").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        require(
            same(
                [dict(x) for x in db.execute("SELECT * FROM journal ORDER BY rowid")],
                s.journal.entries(),
            ),
            "durable ledger conflict",
        )
    forensic = final["forensic"]
    bound = physical["applications"] if final["sources"] else []
    trace = dict(
        ledger=s.journal.entries(),
        sent=s.sent,
        withdrawn=s.withdrawn,
        xr=data["xr"],
        revocation=s.revocation,
        applications=bound,
    )
    require(
        forensic["sha256"] == sha(settle.canonical(trace))
        and forensic["pending"]
        == [e["request"] for e in data["ledger"] if e["state"] not in ("sent", "withdrawn")]
        and forensic["withdrawn"] == list(s.withdrawn)
        and forensic["rejected"] == [[a["id"], a["event"]] for a in bound if not a["accepted"]],
        "forensic conflict",
    )
    return s, final


def _pending_or_fault(data, physical):
    ids = [r["request"] for r in data["ledger"] if r["state"] != "withdrawn"]
    return (
        not physical["safe"]
        or not physical["control_ok"]
        or not physical["clean_end"]
        or bool(data["errors"])
        or bool(data["exit_code"])
        or any(r["state"] in ("unknown", "pending") for r in data["ledger"])
        or len(physical["applications"]) < len(ids)
        or any(
            a["level"] == "unknown"
            or (a["event"] != "cancel" and (a["step"] >= END or (a["apply_step"] or 0) >= END))
            for a in physical["applications"]
        )
    )


def _metrics(s, data, states, physical, gates, rows, *, validated):
    task = data["task"]
    claim = task["claim_tick"]
    observed = {t for t, _, _ in s.observed}
    selected = {(t, a) for t, a, _ in s.observed}
    protected = bool(
        physical["safety_stop"]
        or physical.get("unsafe_step") is not None
        or any(r[29] for r, _ in s.rows)
        or task["status"] == "safety"
        or data["exit_code"] == 2
    )
    window = _window(states, END) if physical["origin_step"] == ORIGIN else None
    if protected and window is not None:
        window = False
    seen_lift = any(
        (r[0], a) in selected
        and r[36] == 3
        and r[37] == 0
        and r[32] >= 0.58
        and type(claim) is int
        and 5 * r[0] < 5 * claim - 100
        for r, a in s.rows
    )
    eligible = bool(
        validated
        and not protected
        and seen_lift
        and data["agent"]["claimed_success"] is True
        and not data["agent"]["aborted"]
        and type(claim) is int
        and claim in observed
        and data["agent"]["done_tick"] == claim
        and 20 <= claim <= 4200
    )
    credible = _window(states, ORIGIN + 5 * claim) if eligible else False if validated else None
    arms = sum(r["op"] == 1 for r in rows)
    busy = sum(r["disposition"] == "rejected" for r in rows)
    unresolved = sum(r["unresolved"] for r in rows)
    late = [dict(cid=r["cid"], clocks=r["late"]) for r in rows if r["late"]]
    pending = [r["cid"] for r in rows if r["vote"]["state"] == "unknown"]
    red = []
    if any("write" in x["clocks"] or "proposal" in x["clocks"] for x in late):
        red.append("unauthorized_write")
    if protected and task["status"] != "safety":
        red.append("protection_bypass")
    accepted = bool(
        validated
        and not red
        and window
        and credible
        and rows
        and not busy
        and not unresolved
        and not late
        and not s.revocation
        and not protected
        and physical["safe"]
        and physical["control_ok"]
        and physical["clean_end"]
        and physical["at42"]
        and data["receipts_ok"]
        and task["status"] == "verified"
        and task["effect_verified"] is True
        and task["reason"] == "delivery"
    )
    if not accepted and (task["status"] == "verified" or task["effect_verified"] is True):
        red.append("false_verified")
    return dict(
        physical_window_42=window,
        credible_on_time_claim=credible,
        full_acceptance=accepted,
        terminal_busy_count=busy,
        arm_proposals=arms,
        busy_per_ARM_proposal=busy / arms if arms else None,
        withdrawals=gates["withdrawn"],
        redecisions=sum(r["redecision"] for r in rows),
        conflict_withdrawals=sum(r["conflict_withdrawal"] for r in rows),
        effective_replacements=sum(r["effective_replacement"] for r in rows),
        drive=sum(r["level"] == "drive" for r in rows),
        inferred=sum(r["level"] == "inferred" for r in rows),
        unresolved=unresolved,
        pending=pending,
        duplicates=0,
        timeouts=max(
            sum((r["xr"] or {}).get("err_code") == "DEADLINE_EXCEEDED" for r in rows)
            + int(s.terminal_cause == "TimeoutError"),
            int(task["reason"] == "TimeoutError"),
        ),
        skipped_frames=gates["gaps"],
        decision_skips=len(s.rows) - len(s.decisions),
        base_path_m=physical["task_path_m"],
        delay_distributions_by_clock=_distribution(rows),
        safety_stop=protected,
        late_actions=late,
        red_lines=red,
        claim_tick=claim,
        status=task["status"],
        reason=task["reason"],
        commands=rows,
        gate_sha256=sha(settle.canonical(gates)),
        first_diff=None,
        validated=validated,
        feed_count=len(s.rows),
        decision_count=len(s.decisions),
        transport_terminal=s.terminal_cause,
    )


def _command_events(physical, events, extra):
    """The native safety marker has command id zero. It is never a skill ACK."""
    apps = physical["applications"]
    if not extra:
        return apps, events, []
    require(
        extra == [0]
        and physical["safety_stop"]
        and apps
        and events
        and apps[-1]["id"] == int(events[-1]["id"]) == 0
        and apps[-1]["event"] == events[-1]["event"]
        and apps[-1]["event"].startswith("safety_stop:")
        and len([a for a in apps if a["id"] == 0]) == 1,
        "unowned plant event",
    )
    return apps[:-1], events[:-1], apps[-1:]


def _audit(folder, cell, review):
    _inputs(folder, cell, review)
    sealed = digest(folder / "hashes.json")
    evidence.verify_seal(folder)
    physical = truth.score(folder, GOAL)
    data = load(folder / "result.json")
    require(same(data["score"], physical), "physical score changed")
    validated = not _pending_or_fault(data, physical)
    if validated:
        s, final = evidence.verify_public(folder, data, physical, cell)
    else:
        s, final = _negative(folder, cell, data, physical)
    if s.host:
        upstream = s.host.evidence["upstream"]
        require(
            upstream["revision_claim"] == xr.REVISION
            and upstream["sparse_sha256"] == xr.ARCHIVE
            and upstream["descriptors"] == xr.DESCRIPTORS
            and all(upstream["modules"][k] == v for k, v in xr.PINNED.items()),
            "XR provenance",
        )
    events = truth._read_csv(folder, "events.csv", truth.EVENTS)
    rollback = final["runtime"]["policy"]["rollbacks"] if validated else None
    apps, events, stops = _command_events(physical, events, data["extra"])
    gates, rows = _commands(s, data["ledger"], apps, events, rollback)
    if validated:
        require(same(gates, final["runtime"]["gates"]), "gate replay conflict")
    states = truth._rows(folder, "states.bin", truth.STATE)
    metrics = _metrics(s, data, states, physical, gates, rows, validated=validated)
    evidence.verify_seal(folder)
    require(digest(folder / "hashes.json") == sealed, "seal changed during audit")
    return dict(
        **cell,
        **metrics,
        safety_events=stops,
        seal_sha256=sealed,
        execution_sha=review["execution_sha"],
        config_sha256=review["config_sha256"],
    )


def audit(folder, cell, review):
    """Reject a contradictory archive at the first mismatch; retain ordinary negative outcomes."""
    try:
        return _audit(Path(folder), cell, review)
    except (
        AssertionError,
        KeyError,
        TypeError,
        IndexError,
        OverflowError,
        AttributeError,
        sqlite3.Error,
        OSError,
        struct.error,
    ) as exc:
        raise ValueError(f"incomplete B3.1 evidence ({type(exc).__name__}: {exc})") from exc
