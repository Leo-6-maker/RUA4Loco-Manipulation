"""Join a *persisted* anonymous endpoint to causal execution. Never feed this to selectors."""

from research.r35b import b13_evidence
from research.r35b.b2.intake import load, require, same

from .. import evidence
from ..runtime import effective
from . import controls, grade
from .contact import contact_audit
from .replay import replay


def clocks(cell, command, gate, drive):
    origin = cell["origin_step"]
    rx = command["rx_tick"]
    stamp = drive["first_drive_step"]
    inferred = drive["proxy_step"]
    require(
        command["cid"] == gate["cid"] == drive["id"]
        and gate["epoch"] == command["epoch"]
        and command["event"] == drive["event"]
        and drive["rx_step"] == origin + rx * 5
        and drive["post_epoch"] == command["epoch"] + int(command["event"] in ("cancel", "release"))
        and gate["proposal_tick"] <= gate["latest_tick"] <= rx
        and gate["state"] == "sent"
        and gate["authorized"] is True
        and command["apply_step"] == (stamp if stamp is not None else inferred)
        and not (stamp is not None and inferred is not None),
        "unbound receipt/drive",
    )
    ticks = dict(
        propose=gate["proposal_tick"],
        write=gate["latest_tick"],
        receive=rx,
        drive=(stamp - origin) // 5 if stamp is not None else None,
        opportunity=(inferred - origin) // 5 if inferred is not None else None,
        score=4199,
    )
    targets = {
        k: dict(tick=t, xy=effective(cell, t)[0], version=effective(cell, t)[1])
        if t is not None
        else None
        for k, t in ticks.items()
    }
    return dict(
        command,
        targets=targets,
        sent=True,
        accepted=not command["busy"],
        first_drive_step=stamp,
        proxy_step=inferred,
        completed=None,
        proxy_crossed_update=bool(
            targets["opportunity"]
            and targets["opportunity"]["version"] != targets["propose"]["version"]
        ),
        crossed_update=any(
            targets[k] and targets[k]["version"] != targets["propose"]["version"]
            for k in ("write", "receive", "drive")
        ),
    )


def verify(folder, cell, physical, *, h2=None):
    require(same(physical, load(folder / "physical.json")), "unsealed physical")
    evidence.identity(cell, folder, physical)
    record = load(folder / "record.json")
    require(not record["binding"]["policy"]["fixture"], "fixture")
    session = b13_evidence.restore(folder, record)
    evidence.durable(folder, session)
    if forbidden_writes(session, cell):
        return grade.Verified(
            cell["run_id"], session.session_id, record["online"]["claim_tick"], [], True, True
        )
    checked = replay(cell, session, record, h2=h2)
    require(
        session.terminal_ns is not None and record["export_ns"] >= session.terminal_ns,
        "unbound termination",
    )
    origin = cell["origin_step"]
    audit = controls.audit(folder, phase=cell["phase"], origin=origin)
    require(audit["status"] == "verified" and audit["fields_verified"] is True, "unconfirmed FEED")
    commands = evidence.command_chain(folder, session, origin, phase=cell["phase"])
    linked = [
        clocks(cell, c, session.checks[c["cid"]], d)
        for c, d in zip(commands, audit["first_drive"], strict=True)
    ]
    grade._write(
        folder / "causal.json",
        dict(
            controls=audit,
            replay=checked,
            commands=linked,
            contact=contact_audit(folder, physical, cell),
        ),
    )
    return grade.Verified(
        cell["run_id"],
        session.session_id,
        checked["claim_tick"],
        linked,
        bool(checked["unresolved"] or session.revocation),
        False,
    )


def forbidden_writes(s, cell):
    """A confirmed send across a fence is a violation even when replay subsequently fails."""
    require(s.task_id == cell["run_id"], "wrong log")
    unauthorized = []
    for e in s.journal.entries():
        cid = e["request"]
        if e["state"] != "sent" or cid not in s.sent:
            continue
        g = s.checks.get(cid, {})
        require(
            e["session"] == s.session_id
            and g["session_id"] == s.session_id
            and g["task_id"] == s.task_id
            and e["owner"] == g["owner"]
            and g["cid"] == cid
            and g["state"] == "sent",
            "unknown authority",
        )
        if (
            g["authorized"] is False
            or g["current_epoch"] != e["epoch"]
            or (
                s.revocation
                and e["owner"] == s.revocation["old_owner"]
                and s.sent[cid]["send_ns"] >= s.revocation["fence_ns"]
            )
        ):
            unauthorized.append(cid)
    return unauthorized
