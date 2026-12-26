"""G0: join anonymous physical scores to the public chain only after scoring.

This module cannot issue an authorization, upgrade Runtime state or start a
plant. Offline physical credit and terminal acceptance have separate gates.
"""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

from research.r35b import b13_evidence, driver13, judge, settle
from research.r35b.b2.intake import digest, load, require, same
from research.r35b.b13_gates import gate_evidence
from research.r35b.payload import agrees

from . import blind
from .allocation import disturbance_audit
from .anonymous import anonymous_score
from .replay import replay
from .runtime import effective, request_for, schedule


def archive(run):
    """Preserve a completed session in its own new directory. No success credit."""
    s = run.s
    folder = s.folder
    require(
        folder.resolve() == folder
        and folder.name == run.task.request.task_id
        and not (folder / "hashes.json").exists(),
        "archive collision",
    )
    require(s.thread is not None and not s.thread.is_alive(), "active session")
    driver13.save_frames(folder, s)
    driver13.store(folder / "gate_evidence.json", gate_evidence(s))
    try:
        record = run.audit()
    except Exception as exc:
        driver13.store(
            folder / "incomplete.json",
            dict(
                error=type(exc).__name__,
                ledger=s.journal.entries(),
                sent=s.sent,
                withdrawn=s.withdrawn,
                proposals=run.port.proposals,
                xr=s.host.evidence,
            ),
        )
        driver13.seal(folder)
        raise
    record.update(
        ledger=s.journal.entries(),
        sent=s.sent,
        withdrawn=s.withdrawn,
        revocation=s.revocation,
        feed=len(s.rows),
        decisions=len(s.decisions),
        export_ns=time.monotonic_ns(),
    )
    driver13.store(folder / "record.json", record)
    return driver13.seal(folder)


def sealed(folder, expected):
    require(
        folder.resolve() == folder
        and not (folder / "hashes.json").is_symlink()
        and digest(folder / "hashes.json") == expected,
        "cell seal",
    )
    hashes = load(folder / "hashes.json")
    require(
        {
            "record.json",
            "gate_evidence.json",
            "policy.bin",
            "decisions.csv",
            "feed.bin",
            "ticks.bin",
            "disturbances.txt",
            "receipts.sqlite",
            *blind.FILES,
        }
        <= hashes.keys(),
        "source missing",
    )
    for name, h in hashes.items():
        require(
            Path(name).name == name
            and not (folder / name).is_symlink()
            and digest(folder / name) == h,
            "changed evidence " + name,
        )


def check_event(event, app, packet, origin, epoch, used, send):
    """Even a busy rejection consumes its command ID; no epoch inferred from a suffix."""
    cid = int(event["id"])
    op = int(packet[0])
    require(cid > 0 and cid == app["id"] and cid not in used, "duplicate or foreign ID")
    used.add(cid)
    rejection = event["event"] == "busy"
    require(not rejection or op == 1, "wrong busy op")
    want = dict(event, event="submit") if rejection else event
    require(
        agrees(packet, want)
        and app["event"] == event["event"]
        and app["accepted"] is (not rejection),
        "receipt payload",
    )
    post = epoch + int(op in (2, 4))
    require(packet[2] == epoch and post == app["epoch"] == int(event["epoch"]), "old epoch")
    k = app["step"]
    require(
        k == int(event["step"]) == origin + int(event["tick"]) * 5
        and app["tick"] == int(event["tick"])
        and abs(float(event["sim_time"]) - k * 0.002) < 1e-8
        and int(event["mono_ns"]) == app["mono_ns"] >= send["send_ns"]
        and app["tick"] >= send["latest_tick"],
        "receipt clock",
    )
    apply = app["apply_step"]
    if rejection:
        require(apply is None and app["level"] == "rejected", "busy applied")
    else:
        require(apply is None or apply >= k, "precedence")
    late = op != 2 and (k >= origin + 21000 or (apply is not None and apply >= origin + 21000))
    return post, dict(
        cid=cid,
        epoch=epoch,
        rx_tick=app["tick"],
        event=app["event"],
        apply_step=apply,
        level=app["level"],
        evidence=app["evidence"],
        late=late,
        missing_effect=not rejection and apply is None,
        busy=rejection,
    )


def durable(folder, s):
    uri = (folder / "receipts.sqlite").as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        entries = [dict(r) for r in db.execute("SELECT * FROM journal ORDER BY rowid")]
    require(same(entries, s.journal.entries()), "foreign durable journal")


def physical_inputs(states, ticks, rows, origin, phase):
    require(phase in range(4) and len(ticks) * 5 // 2 >= len(states), "drive coverage")
    for j in range((2 * origin + 4) // 5, len(ticks)):
        require(ticks[j][4] - ticks[j - 1][4] == int(j % 4 == phase), "actor phase")
    for row, _ in rows:
        k = origin + 5 * int(row[0])
        # FEED is pre-integration. Finger positions/actuator forces in states.bin
        # are post-integration. Force, stance and tilt are sampled before.
        require(
            row[24:28] == states[k - 1][45:49]
            and (row[44], row[28], row[47]) == (states[k][60], states[k][4], states[k][62]),
            "foreign pressure or stance",
        )


def command_chain(folder, s, origin, *, phase):
    states, ticks, events = judge._records(folder)
    recorded, hold, stops, ended, marks = judge._markers(folder)
    require(recorded == origin and ended and not stops, "incomplete or protected command run")
    settle.match_rows(states, s.rows, origin)
    physical_inputs(states, ticks, s.rows, origin, phase)
    require(s.rows[0][0][5] == 1 and s.rows[0][0][0] == 0, "missing epoch anchor")
    arm, peak = judge._arm(states, ticks, origin, hold)
    jaw, peak_grip = judge._jaw(states, origin, events)
    require(
        peak is not None and peak < 1e-8 and peak_grip is not None and peak_grip < 1e-8,
        "unverified control",
    )
    apps = judge._applications(states, ticks, events, marks, arm, jaw)
    packets = {int(p[1]): p for *_, p in s.decisions if p[0]}
    require([a["id"] for a in apps] == list(s.sent), "missing, reordered or extra receipt")
    used = set()
    epoch = 1
    rows = []
    for event, app in zip(events, apps, strict=True):
        cid = app["id"]
        epoch, result = check_event(event, app, packets[cid], origin, epoch, used, s.sent[cid])
        if app["event"] == "walk" and app["apply_step"] is not None:
            # At most one drive every 2.5 steps, integer index floor(5i/2).
            k = app["apply_step"]
            j = (2 * k + 4) // 5
            require(
                ticks[j][0] == k and j % 4 == phase and ticks[j][4] > ticks[j - 1][4],
                "unconfirmed RL phase",
            )
        rows.append(result)
    require(
        all(
            int(row[5])
            == 1 + sum(x["event"] in ("cancel", "release") and x["rx_tick"] < row[0] for x in rows)
            for row, _ in s.rows
        ),
        "published epoch contradiction",
    )
    return rows


def identity(cell, folder, physics):
    request_for(cell)
    require(
        folder.name == cell["run_id"] and physics["origin_step"] == cell["origin_step"],
        "cross-task physical evidence",
    )
    used = [
        (t, goal) for t, goal in schedule(cell) if cell["origin_step"] + 5 * t < physics["end_step"]
    ]
    require(
        used
        and same(used, physics["goal_history"])
        and same(physics["goal_xy"], used[-1][1])
        and used[-1][0] == physics["goal_tick"],
        "wrong effective goal",
    )


def verdict(physical, tick, commands, *, settled=False, unresolved=False):
    require(tick is None or type(tick) is int and 0 <= tick <= 4200, "late claim")
    pre = blind.at_tick(physical, tick) if tick is not None else None
    timely = bool(tick is not None and pre is True and tick >= physical["goal_tick"])
    clean = (
        bool(commands)
        and not unresolved
        and not any(r["late"] or r["busy"] or r["missing_effect"] for r in commands)
    )
    ok = bool(physical["at42"] is True and physical["safe"] and timely and clean)
    return dict(
        primary_credit=int(physical["at42"] is True and physical["safe"]),
        claim_window=pre,
        credible_claim=timely,
        false_claim=tick is not None and pre is False,
        missing_claim_window=tick is not None and pre is None,
        chain_clean=clean,
        eligible_for_acceptance=ok,
        caller_verified=settled,
        false_public=bool(settled and not ok),
        slack_ms=(4200 - tick) * 10 if tick is not None else None,
    )


def audit(folder: Path, cell, expected, *, h2=None):
    """The expected digest must come from the outside run ledger, not the cell."""
    folder = Path(folder)
    sealed(folder, expected)
    physical = anonymous_score(folder, schedule(cell))
    identity(cell, folder, physical)
    external = disturbance_audit(folder, cell)
    record = load(folder / "record.json")
    s = b13_evidence.restore(folder, record)
    durable(folder, s)
    check = replay(cell, s, record, h2=h2)
    require(not record["binding"]["policy"]["fixture"], "fixture is not H2 evidence")
    require(
        s.terminal_cause == "EOFError"
        and s.terminal_ns is not None
        and record["export_ns"] >= s.terminal_ns
        and record["online"]["reason"] == "eof_pending_evidence",
        "unconfirmed completion",
    )
    commands = command_chain(folder, s, cell["origin_step"], phase=cell["phase"])
    for c in commands:
        gate = s.checks[c["cid"]]
        c.update(
            goal_at_latest=effective(cell, gate["latest_tick"])[1],
            proposal_tick=gate["proposal_tick"],
            latest_tick=gate["latest_tick"],
            goal_at_proposal=effective(cell, gate["proposal_tick"])[1],
            goal_at_receipt=effective(cell, c["rx_tick"])[1],
            goal_at_drive=effective(cell, (c["apply_step"] - cell["origin_step"]) // 5)[1]
            if c["apply_step"] is not None
            else None,
        )
        c["intent_transition"] = any(
            v is not None and v != c["goal_at_proposal"]
            for v in (c["goal_at_latest"], c["goal_at_receipt"], c["goal_at_drive"])
        )
    outcome = verdict(
        physical,
        check["claim_tick"],
        commands,
        unresolved=bool(check["unresolved"] or s.revocation),
    )
    sealed(folder, expected)
    return dict(
        run_id=cell["run_id"],
        seal=expected,
        physical=physical,
        external=external,
        runtime=check,
        commands=commands,
        outcome=outcome,
    )
