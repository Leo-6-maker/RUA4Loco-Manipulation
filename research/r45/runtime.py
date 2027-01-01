"""Thin R45 async XR runtime and deterministic replay verifier (Stages M and T ONLY).

Strictly enforces architectural separation:
- `R45Execution` accepts ONLY async XR stages (`M`, `T`).
- Stage `D` synchronous same-prefix diagnostics use `research/r45/d_replay.py` exclusively.
"""

from __future__ import annotations

import socket
from dataclasses import asdict
from pathlib import Path

from research.r35b import b13_evidence, xr
from research.r35b.b2.intake import load, require, same
from research.r35b.b13_gates import verify_gates
from research.r36b import evidence
from research.r36b.g1 import grade as g1_grade
from research.r36b.g1.join import clocks, forbidden_writes
from research.r36b.runtime import _Bridge, fingerprint
from research.r36b.vision import VisionStream
from research.r37 import join as r37_join
from research.r37.records import check, sha
from research.r37.replay import effective, journal
from research.r37.terminal import WitnessSession, link_event, prefix_terminal
from research.r38 import tail
from research.r41a.runtime import R41APort
from rua.harness.mobile import IDLE
from rua.harness.runtime import Runtime

from .design import bind_physics, request_for
from .policy import select

CONTRACT = "R45/harness-v1"


class R45Execution:
    """Strictly asynchronous XR execution wrapper for Stages M and T ONLY."""

    def __init__(self, cell, channel, key, folder, *, selector=select):
        check(
            cell.get("stage") in ("M", "T") and cell.get("async_rt") is True,
            "R45Execution requires async XR stage (M/T); Stage D sync uses d_replay.py",
        )
        check(
            type(channel) is socket.socket
            and channel.family == socket.AF_UNIX
            and channel.type == socket.SOCK_SEQPACKET
            and not channel.getsockname()
            and not channel.getpeername(),
            "anonymous local socket pair only",
        )
        req = request_for(cell)
        self.cell = cell
        self.s = WitnessSession(channel, key, folder, cell)
        self.port = R41APort(cell, self.s, selector(req, cell["arm"]))
        self.port.vision = VisionStream(cell["vision_seed"])
        self.task = Runtime.mobile(req, self.port, lambda _: _Bridge(self.port))
        self.host = self.s.host = xr.XRHost(self.s.dispatch_callback)
        self.initial = self.online = None

    def binding(self, owner):
        s = self.s
        req = self.task.request
        pol = self.port.policy.identity()
        check(
            self.cell["stage"] in ("M", "T")
            and req == request_for(self.cell)
            and s.scheduler == self.cell["scheduler"] == "R1"
            and s.async_rt
            and s.delay_ms == self.cell["delay_ms"]
            and pol["kind"] == self.cell["policy"] == "H1"
            and pol["skill"] == "G1"
            and pol["progress"]["rule"] == self.cell["rule"]
            and pol["effect"]["method"] == self.cell["arm"]
            and pol["task_id"] == req.task_id
            and s.origin == self.cell["origin_step"],
            "public request does not match R45 assignment",
        )
        return dict(
            task_id=req.task_id,
            request=asdict(req),
            policy=pol,
            session_id=s.session_id,
            owner=owner,
            xr_session=self.host.evidence["session"],
            scheduler=s.scheduler,
            delay_ms=s.delay_ms,
            assignment_sha256=fingerprint(self.cell),
            contract=CONTRACT,
            transport="xr",
            origin_step=s.origin,
        )

    def run(self, *, cancel_when=None):
        check(self.initial is None, "one transaction")
        with self.host:
            self.initial = self.port.binding = self.binding(self.host.owner)
            self.online = self.task.run(cancel_when=cancel_when)
        if self.port.pending is not None:
            self.port.policy.unresolved(self.port.pending)
            self.port.pending = None
        return self.online

    def audit(self):
        s = self.s
        check(
            self.initial is not None
            and self.online is not None
            and not s.thread.is_alive()
            and self.initial["owner"] == s.initial_owner
            and fingerprint(self.initial) == fingerprint(self.binding(s.initial_owner))
            and self.host.owner == (s.revocation.get("new_owner") or s.initial_owner),
            "changed or unfinished public binding",
        )
        self.port.advance()
        return dict(
            binding=self.initial,
            online=asdict(self.online),
            terminal=s.end_record(),
            trace=self.task.trace,
            policy=self.port.policy.summary(),
            vision=[v.audit() for v in self.port.frames],
            proposals=self.port.proposals,
            gate_sha256=fingerprint(verify_gates(s)),
            xr=self.host.evidence,
            source=sha(__file__),
            choices=self.port.policy.choices,
            clock_hash=fingerprint(self.port.policy.clocks),
            **self.port.study(),
        )


def replay(cell, s, record, *, selector=select):
    """Exact asynchronous deterministic replay verifying frames, skips, fences, and withdrawals."""
    req = request_for(cell)
    model = selector(req, cell["arm"])
    sensor = VisionStream(cell["vision_seed"])
    require(same(model.identity(), record["binding"]["policy"]), "R45 policy identity drift")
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
    rolled, verify_ticks, releases, opens, stages = [], [], [], [], []
    frozen = released = False
    prev = None
    ingested_ticks = 0

    for saved, (t, arrival, decision_ns, phase, pkt) in zip(
        record["proposals"], s.decisions, strict=True
    ):
        require(t in frames, f"missing frame for decision tick {t}")
        v = frames[t]
        found_t = False
        for x in cursor:
            require(x.tick <= t, f"future sample {x.tick} > {t}")
            model.ingest(x, effective(cell, x.tick)[1])
            ingested_ticks += 1
            if x.tick == t:
                found_t = True
                break
        require(found_t, f"out-of-order or duplicate decision tick {t}")
        if prev is None:
            prev = model.phase
            stages.append([t, prev])
        require(
            v.row is not None
            and arrival == v.arrival_ns
            and v.visible_ns <= decision_ns
            and saved["source_tick"] == v.source_tick
            and t == saved["tick"]
            and phase == saved["phase"]
            and same(saved["packet"], pkt),
            f"selection mismatch at tick {t}",
        )
        cid = int(pkt[1])
        state = "idle" if not pkt[0] else s.checks[cid]["state"]
        require(saved["state"] == state, f"outcome mismatch at tick {t}")
        if released:
            require(
                saved["proposal"] is None and pkt == IDLE and phase in ("release", model.phase),
                f"action after release at tick {t}",
            )
            continue
        if saved["proposal"] is None:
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
                        or (
                            t == 4200
                            and (v.proprio_age_ms > 25 or model.summary()["claimed_success"])
                        )
                    )
                ),
                f"missing decision at tick {t}",
            )
            released = state == "sent" and pkt[0] == 4
            continue
        require(not frozen, f"policy resumed after unresolved at tick {t}")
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
            verify_ticks.append(t)
        if pkt[0] == 3 and pkt[7] >= 0.035 and state == "sent":
            opens.append(t)
            if phase == "RELEASE" or prev == "RELEASE":
                releases.append(t)
        if prev != model.phase:
            stages.append([t, model.phase])
        prev = model.phase

    require(same(record["shadow"], model.shadow), "different R45 shadow log")
    require(same(record["policy"], model.summary()), "terminal FSM")
    require(
        same(model.choices, record["choices"])
        and fingerprint(model.clocks) == record["clock_hash"],
        "placement or source mismatch",
    )
    claim_tick = model.summary()["done_tick"] if model.summary()["claimed_success"] else None
    require(
        record["online"]["claim_tick"] == claim_tick
        and not record["online"]["effect_verified"]
        and record["online"]["status"] != "verified",
        "online false success or claim mismatch",
    )
    return dict(
        source_frames=len(record["vision"]),
        ingested_frames=ingested_ticks,
        decisions=len(s.decisions),
        commands=gates["count"],
        rollbacks=rolled,
        claim_tick=claim_tick,
        open_command_proposals=opens,
        release_proposals=releases,
        verify_ticks=verify_ticks,
        stages=stages,
        unresolved=frozen,
        terminal=record["terminal"],
    )


def verify_run(folder: Path, cell: dict, physical: dict, *, selector=select):
    require(same(physical, load(folder / "physical.json")), "unsealed physical")
    bind_physics(cell, folder, physical)
    record = load(folder / "record.json")
    require(not record["binding"]["policy"]["fixture"], "fixture")
    s = b13_evidence.restore(folder, record)
    evidence.durable(folder, s)
    if forbidden_writes(s, cell):
        return g1_grade.Verified(
            cell["run_id"], s.session_id, record["online"]["claim_tick"], [], True, True
        )
    checked = replay(cell, s, record, selector=selector)
    origin = cell["origin_step"]
    stamp = prefix_terminal(s, record, origin)
    link_event(folder, physical, stamp, s, load(folder / "termination.json")["exit_code"])
    if stamp is not None:
        audit, commands = r37_join.protective_prefix(folder, s, cell, stamp)
    else:
        require(record["export_ns"] >= s.terminal_ns >= s.visibility_ns[-1], "unbound EOF")
        audit = tail.audit(folder, phase=cell["phase"], origin=origin)
        require(
            audit["status"] == "verified" and audit["fields_verified"] is True,
            "unconfirmed FEED",
        )
        commands = evidence.command_chain(folder, s, origin, phase=cell["phase"])
    linked = [
        clocks(cell, c, s.checks[c["cid"]], d)
        for c, d in zip(commands, audit["first_drive"], strict=True)
    ]
    g1_grade._write(
        folder / "causal.json",
        dict(
            controls=audit,
            replay=checked,
            commands=linked,
            contact=r37_join.contact_audit(folder, physical, cell, stamp=stamp),
        ),
    )
    return g1_grade.Verified(
        cell["run_id"],
        s.session_id,
        checked["claim_tick"],
        linked,
        bool(checked["unresolved"] or s.revocation),
        False,
    )
