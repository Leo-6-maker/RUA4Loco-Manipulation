"""Join preserved blind evidence to a public R37 session. No policy access."""

import csv
import math
from dataclasses import asdict
from pathlib import Path

import numpy as np

from research.r35b import b13_evidence, judge, settle
from research.r35b.b2.intake import digest, load, require, same
from research.r36b import allocation, blind, evidence
from research.r36b.g1 import controls, grade
from research.r36b.g1.contact import contact_rows, disturbance_rows
from research.r36b.g1.join import clocks, forbidden_writes

from .design import bind_physics
from .replay import replay
from .terminal import link_event, prefix_terminal


def protective_prefix(folder, s, cell, stamp):
    """Verify precisely the executed command/drive prefix before the stopping sample.

    Unlike an ordinary receipt, the final safety event may be between decisions
    and it has no post-integration state. No interpolation or inferred drive.
    """
    origin, phase = cell["origin_step"], cell["phase"]
    states, ticks, events = judge._records(folder)
    start, hold, stops, _, marks = judge._markers(folder)
    require(
        len(stops) == 1
        and start == origin
        and stamp.step == len(states)
        and events[-1]["event"].startswith("safety_stop:")
        and int(events[-1]["step"]) == stamp.step
        and int(stops[0]["cycle"]) == len(ticks) == (2 * len(states) + 4) // 5,
        "bad protected span",
    )
    events = events[:-1]
    body = s.rows[:-1]
    require(len(body) == (stamp.step - origin + 4) // 5, "missing protected prefix")
    settle.match_rows(states, body, origin)
    evidence.physical_inputs(states, ticks, body, origin, phase)
    expected = controls._timeline(states, ticks, events, origin, marks)
    for i, ((row, arrival), want) in enumerate(zip(body, expected, strict=True)):
        require(row[0] == i and row[3] <= arrival < stamp.arrival_ns, "late body")
        controls._compare(i, row, want)
    drives = controls._first_drive(states, ticks, events, marks, origin, hold)
    arm, _ = judge._arm(states, ticks, origin, hold)
    jaw, _ = judge._jaw(states, origin, events)
    apps = judge._applications(states, ticks, events, marks, arm, jaw)
    packets = {int(p[1]): p for *_, p in s.decisions if p[0]}
    require([a["id"] for a in apps] == list(s.sent), "protected receipt mismatch")
    used, epoch, commands = set(), 1, []
    for event, app in zip(events, apps, strict=True):
        cid = app["id"]
        epoch, result = evidence.check_event(
            event, app, packets[cid], origin, epoch, used, s.sent[cid]
        )
        step = result["apply_step"]
        if step is not None:
            require(step < stamp.step, "drive after stop")
            if result["event"] == "walk":
                j = (2 * step + 4) // 5
                require(
                    ticks[j][0] == step and j % 4 == phase and ticks[j][4] > ticks[j - 1][4],
                    "actor drive",
                )
        commands.append(result)
    require(epoch == stamp.epoch, "alarm epoch")
    return dict(
        status="protected_prefix",
        fields_verified=True,
        frames=len(body),
        first_drive=drives,
        protection=asdict(stamp),
    ), commands


def verify(folder, cell, physical):
    require(same(physical, load(folder / "physical.json")), "unsealed physical")
    bind_physics(cell, folder, physical)
    record = load(folder / "record.json")
    require(not record["binding"]["policy"]["fixture"], "fixture")
    s = b13_evidence.restore(folder, record)
    evidence.durable(folder, s)
    if forbidden_writes(s, cell):
        return grade.Verified(
            cell["run_id"], s.session_id, record["online"]["claim_tick"], [], True, True
        )
    checked = replay(cell, s, record)
    origin = cell["origin_step"]
    stamp = prefix_terminal(s, record, origin)
    link_event(folder, physical, stamp, s, load(folder / "termination.json")["exit_code"])
    if stamp is not None:
        audit, commands = protective_prefix(folder, s, cell, stamp)
    else:
        require(record["export_ns"] >= s.terminal_ns >= s.visibility_ns[-1], "unbound EOF")
        reader = controls
        if cell.get("campaign"):
            from research.r38 import tail as reader
        audit = reader.audit(folder, phase=cell["phase"], origin=origin)
        require(
            audit["status"] == "verified" and audit["fields_verified"] is True, "unconfirmed FEED"
        )
        commands = evidence.command_chain(folder, s, origin, phase=cell["phase"])
    linked = [
        clocks(cell, c, s.checks[c["cid"]], d)
        for c, d in zip(commands, audit["first_drive"], strict=True)
    ]
    grade._write(
        folder / "causal.json",
        dict(
            controls=audit,
            replay=checked,
            commands=linked,
            contact=contact_audit(folder, physical, cell, stamp=stamp),
        ),
    )
    return grade.Verified(
        cell["run_id"],
        s.session_id,
        checked["claim_tick"],
        linked,
        bool(checked["unresolved"] or s.revocation),
        False,
    )


# Adapted from H g1.contact. Exclude only the bound alarm, never a command.
def contact_audit(folder: Path, physical: dict, cell: dict, *, stamp=None) -> dict:
    """Join script only after blind freeze. Failure does not erase the score."""
    folder = Path(folder)
    lines = cell["disturbances"]
    template = cell["template"]
    origin = cell["origin_step"]
    require(
        lines == allocation._templates()[template]
        and allocation._read(folder / "disturbances.txt", cell["script_sha256"])
        == ("\n".join(lines) + "\n").encode(),
        "foreign script",
    )
    require(
        {n: digest(folder / n) for n in blind.FILES} == physical.get("sources"),
        "different physical streams",
    )

    def table(name):
        with (folder / name).open(encoding="utf8", newline="") as f:
            return list(csv.DictReader(f))

    jaw, _, _ = blind._events(folder / "events.csv", origin)
    states = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    require(
        len(states) > origin and states.nbytes == (folder / "states.bin").stat().st_size,
        "partial frame",
    )
    pose = list(map(float, lines[0].split()[1:]))
    require(math.dist(pose[:3], states[0, 49:52]) < 1e-9, "initial position")
    if len(pose) == 7:
        q = pose[3:]
        require(
            math.dist([x / math.hypot(*q) for x in q], states[0, 52:56]) < 1e-9, "initial rotation"
        )
    events = table("events.csv")
    if stamp is not None:
        require(
            events[-1]["event"].startswith("safety_stop:")
            and int(events[-1]["step"]) == stamp.step == len(states),
            "unexpected protection",
        )
        events = events[:-1]
    markers = table("markers.csv")
    rows = disturbance_rows(states, events, markers, lines, origin)
    result = contact_rows(states, jaw, origin, rows)
    for row in result["disturbances"]:
        step = row["anchor_step"]
        tick = None if step is None else (step - origin) // 5
        row["goal_version"] = None if tick is None else allocation.goal_version(template, tick)
        row["goal_at_trigger"] = (
            None if tick is None else list(allocation.active_goal(template, tick))
        )
    require(
        origin == physical["origin_step"] and result["end_step"] == physical["end_step"],
        "different physical clock",
    )
    require(
        same(
            physical["goal_history"],
            [
                [t, g]
                for t, g in allocation.goal_history(template)
                if origin + 5 * t < result["end_step"]
            ],
        ),
        "different effective goals",
    )
    for r, p in zip(result["releases"], physical["releases"], strict=True):
        require(
            r["open_step"] == p["open_step"]
            and r["pad"]["loss_step"] == p["pad_loss_step"]
            and r["pad"]["return_step"] == p["recontact_step"]
            and r["table_b"]["return_step"] == p["b_return_step"]
            and r["pad"]["runs"] == p["pad_runs"]
            and r["table_b"]["runs"] == p["b_support_runs"],
            "contact disagreement",
        )
    return result
