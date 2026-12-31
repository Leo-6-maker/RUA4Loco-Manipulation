"""R37 adapts H research/r36b/g1/replay.py. Replay selected decisions from raw, independently projected stream and writer journal."""

import hashlib
from dataclasses import asdict
from pathlib import Path

from research.r35b.b2.intake import require, same
from research.r35b.b13_gates import verify_gates
from research.r35b.b13_policy import _select
from research.r36b.replay import journal
from research.r36b.runtime import effective, fingerprint
from research.r36b.vision import VisionStream
from rua.harness.mobile import IDLE

from . import runtime
from .design import request_for
from .provider import Placement
from .terminal import prefix_terminal


def replay(cell, s, record):
    """Compare every perception, phase, primitive, rollback and terminal claim."""
    req = request_for(cell)
    if cell.get("campaign"):
        from research.r38.camera import reconstruction

        model, sensor = reconstruction(cell, req, record, s)
    else:
        model = Placement(req, cell["rule"])
        sensor = VisionStream(cell["vision_seed"])
    b = record["binding"]
    require(
        record["source"] == hashlib.sha256(Path(runtime.__file__).read_bytes()).hexdigest()
        and b["contract"] == runtime.CONTRACT
        and b["task_id"] == req.task_id == s.task_id == record["online"]["task_id"]
        and same(b["request"], asdict(req))
        and same(b["policy"], model.identity())
        and b["assignment_sha256"] == fingerprint(cell)
        and b["session_id"] == s.session_id
        and b["owner"] == s.initial_owner == s.host.evidence["owners"][0]
        and b["xr_session"] == s.host.evidence["session"]
        and b["transport"] == "xr"
        and b["scheduler"] == s.scheduler == cell["scheduler"]
        and b["delay_ms"] == s.delay_ms == cell["delay_ms"]
        and b["origin_step"] == cell["origin_step"]
        and s.async_rt
        and same(s.host.evidence, record["xr"]),
        "trial mismatch",
    )
    if s.terminal_cause == "EOFError" or record["online"]["reason"] == "eof_pending_evidence":
        require(
            s.terminal_cause == "EOFError"
            and record["online"]["reason"] == "eof_pending_evidence"
            and record["online"]["status"] == "unknown"
            and record["online"]["effect_verified"] is None,
            "invalid EOF terminal",
        )
        _select(s)
    prefix_terminal(s, record, cell["origin_step"])
    gates = verify_gates(s)
    require(fingerprint(gates) == record["gate_sha256"], "gate evidence")
    journal(s, gates)
    frames = {}
    for (row, ns), visible, obs in zip(s.rows, s.visibility_ns, record["vision"], strict=True):
        v = sensor.push(row, ns, visible)
        require(same(v.audit(), obs), "perception mismatch")
        if not v.protected:
            frames[v.tick] = v
    cursor = iter(frames.values())
    rolled = []
    verify = []
    releases = []
    opens = []
    stages = []
    frozen = released = False
    prev = None
    for saved, (t, arrival, decision_ns, phase, pkt) in zip(
        record["proposals"], s.decisions, strict=True
    ):
        v = frames[t]
        for x in cursor:
            require(x.tick <= t, "future sample")
            model.ingest(x, effective(cell, x.tick)[1])
            if x.tick == t:
                break
        require(
            v.row is not None
            and arrival == v.arrival_ns
            and saved["source_tick"] == v.source_tick
            and t == saved["tick"]
            and phase == saved["phase"]
            and same(saved["packet"], pkt),
            "selection mismatch",
        )
        cid = int(pkt[1])
        state = "idle" if not pkt[0] else s.checks[cid]["state"]
        require(saved["state"] == state, "outcome mismatch")
        if released:
            require(
                saved["proposal"] is None and pkt == IDLE and phase in ("release", model.phase),
                "action after release",
            )
            continue
        if saved["proposal"] is None:
            # Only explicit external stop and the shared inactive clock may bypass H1/B1.
            cancel = bool(
                s.revocation
                and any(f["kind"] == "fence" and f["ns"] <= decision_ns for f in s.fences)
            )
            require(
                (cancel and pkt[0] in (0, 2, 4))
                or (
                    pkt == IDLE
                    and (
                        v.row[4] != 2
                        or t > 4200
                        or t == 4200
                        and (v.proprio_age_ms > 25 or model.summary()["claimed_success"])
                    )
                ),
                "missing decision",
            )
            released = state == "sent" and pkt[0] == 4
            continue
        require(not frozen, "policy resumed after unresolved")
        xy, version = effective(cell, t)
        p = model.propose(
            v.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        require(
            p.packet == pkt and phase == p.phase and same(saved["proposal"], asdict(p)),
            f"decision mismatch at {t}",
        )
        if state == "withdrawn":
            reason = s.withdrawn[cid]["reason"]
            require(reason == saved["reason"] == s.checks[cid]["reason"], "withdrawal mismatch")
            model.withdraw(p, reason)
            rolled.append(cid)
        elif state in ("idle", "sent"):
            require(saved["reason"] is None, "unexpected reason")
            model.commit(p)
            if p.cid:
                model.sent(p, s.sent[p.cid])
        else:
            model.unresolved(p)
            frozen = True
        released = state == "sent" and pkt[0] == 4
        if prev == "RETRACT" and model.phase == "VERIFY_TERMINAL":
            verify.append(t)
        if pkt[0] == 3 and pkt[7] >= 0.035 and state == "sent":
            opens.append(t)
            if phase == "RELEASE" or prev == "RELEASE":
                releases.append(t)
        if prev != model.phase:
            stages.append([t, model.phase])
        prev = model.phase
    if cell.get("campaign"):
        require(same(record["shadow"], model.shadow), "different paired choices")
        require(same(record["repeat"], sensor.event), "camera intervention")
    require(same(record["policy"], model.summary()), "terminal FSM")
    require(
        same(model.choices, record["choices"])
        and fingerprint(model.clocks) == record["clock_hash"],
        "placement or source mismatch",
    )
    claim = model.summary()["done_tick"] if model.summary()["claimed_success"] else None
    require(
        record["online"]["claim_tick"] == claim
        and not record["online"]["effect_verified"]
        and record["online"]["status"] != "verified",
        "online false success or claim mismatch",
    )
    return dict(
        source_frames=len(record["vision"]),
        decisions=len(s.decisions),
        commands=gates["count"],
        rollbacks=rolled,
        claim_tick=claim,
        open_command_proposals=opens,
        release_proposals=releases,
        verify_ticks=verify,
        stages=stages,
        unresolved=frozen,
        terminal=record["terminal"],
    )
