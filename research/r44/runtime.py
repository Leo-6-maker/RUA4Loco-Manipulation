"""Thin R44 XR runtime, fixed async replay adapter (G2/G3), and strict 200 ms TV window audit.

Fixes pre-lock review item #1:
- Uses `VisionFrame.visible_ns` (never nonexistent `v.visibility_ns`) and `s.visibility_ns`.
- Looks up decision frames by exact tick `v = frames[t]` and sequentially ingests ALL skipped
  FEED frames `x.tick <= t` so no perception frame between decisions is ever dropped.
- Enforces `v.visible_ns <= decision_ns`, `saved["source_tick"] == v.source_tick`,
  `s.checks[cid]["state"]`, zero post-release writes (`if released:`), and revocation fence
  `f["kind"] == "fence" and f["ns"] <= decision_ns`.
- Keeps `R44Execution.binding()` strictly async XR for G2/G3 only (NEVER weakened for G1 sync).
"""

from __future__ import annotations

import math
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
from research.r40 import windup
from research.r41a.runtime import R41APort
from rua.harness.mobile import IDLE
from rua.harness.runtime import Runtime

from .design import bind_physics, request_for
from .policy import (
    R44_TV_MAX_ERR_MM,
    R44_TV_MAX_OBJ_SPD,
    R44_TV_MIN_DIST_MM,
    R44_TV_MIN_RISE_MM,
    R44_TV_MIN_WRIST_B_MM,
    select,
)

CONTRACT = "R44/harness-v1"
TABLE_B_X_MIN, TABLE_B_X_MAX = 0.390, 0.750
TABLE_B_Y_MIN, TABLE_B_Y_MAX = 0.680, 1.260
TABLE_B_Z_TOP = 0.500


class R44Execution:
    """Strictly asynchronous XR execution wrapper for G2 and G3 ONLY."""

    def __init__(self, cell, channel, key, folder, *, selector=select):
        check(
            cell.get("stage") in ("G2", "G3") and cell.get("async_rt") is True,
            "R44Execution requires async XR stage (G2/G3); G1 sync uses g1_replay.py",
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
            self.cell["stage"] in ("G2", "G3")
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
            "public request does not match R44 assignment",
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
    require(same(model.identity(), record["binding"]["policy"]), "R44 policy identity drift")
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

    require(same(record["shadow"], model.shadow), "different R44 shadow log")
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


def audit_strict_tv_window_from_frames(
    frames_by_tick: dict[int, object],
    shadow: list[dict],
    goal_xy: tuple[float, float],
) -> dict:
    """Audit trailing 200 ms continuous window [done_tick-20, done_tick] on tv_fast_done runs."""
    fd_events = [
        ev
        for ev in shadow
        if ev.get("kind") == "r43_term_verify" and ev.get("stage") == "fast_done"
    ]
    if not fd_events:
        return dict(
            tv_fast_done_tick=None,
            strict_200ms_n_frames=0,
            strict_200ms_bad_state=0,
            strict_200ms_gray_zone=0,
            strict_200ms_geom_fail=0,
            strict_200ms_dropped=0,
            strict_200ms_state_ok=None,
            strict_200ms_geom_ok=None,
            strict_200ms_all_ok=None,
        )
    ev = fd_events[-1]
    done_tick = int(ev["tick"])
    ret_start_z = None
    if "rise_mm" in ev and done_tick in frames_by_tick:
        r_done = frames_by_tick[done_tick].row
        if r_done:
            ret_start_z = float(r_done[10]) - float(ev["rise_mm"]) / 1000.0

    n_frames = bad_state = gray_zone = geom_fail = dropped = 0
    for tk in range(max(0, done_tick - 20), done_tick + 1):
        vf = frames_by_tick.get(tk)
        if vf is None or vf.row is None:
            dropped += 1
            continue
        n_frames += 1
        if vf.dropped:
            dropped += 1
        r = vf.row
        pad = int(round(float(r[36])))
        sup = int(round(float(r[37])))
        spd = math.sqrt(float(r[33]) ** 2 + float(r[34]) ** 2 + float(r[35]) ** 2)
        err_mm = math.hypot(float(r[30]) - goal_xy[0], float(r[31]) - goal_xy[1]) * 1000.0
        if pad != 0 or sup != 4 or spd >= 0.025 or err_mm > 13.5:
            bad_state += 1
        elif spd > R44_TV_MAX_OBJ_SPD or err_mm > R44_TV_MAX_ERR_MM:
            gray_zone += 1

        dist_mm = (
            math.sqrt(
                (float(r[8]) - float(r[30])) ** 2
                + (float(r[9]) - float(r[31])) ** 2
                + (float(r[10]) - float(r[32])) ** 2
            )
            * 1000.0
        )
        wb = windup.wrist_lower_box(r[8:11], r[11:15], windup.TABLE_B_BOX)
        wrist_mm = float(wb) if wb is not None else -999.0
        rise_mm = (float(r[10]) - ret_start_z) * 1000.0 if ret_start_z is not None else 999.0
        if (
            rise_mm < R44_TV_MIN_RISE_MM
            or dist_mm < R44_TV_MIN_DIST_MM
            or wrist_mm < R44_TV_MIN_WRIST_B_MM
        ):
            geom_fail += 1

    state_ok = int(bad_state == 0 and gray_zone == 0)
    geom_ok = int(geom_fail == 0)
    all_ok = int(bad_state == 0 and gray_zone == 0 and geom_fail == 0 and dropped == 0)
    return dict(
        tv_fast_done_tick=done_tick,
        strict_200ms_n_frames=n_frames,
        strict_200ms_bad_state=bad_state,
        strict_200ms_gray_zone=gray_zone,
        strict_200ms_geom_fail=geom_fail,
        strict_200ms_dropped=dropped,
        strict_200ms_state_ok=state_ok,
        strict_200ms_geom_ok=geom_ok,
        strict_200ms_all_ok=all_ok,
    )


def audit_strict_tv_window(folder: Path, cell: dict, record: dict) -> dict:
    s = b13_evidence.restore(folder, record)
    sensor = VisionStream(cell["vision_seed"])
    frames_by_tick: dict[int, object] = {}
    for (row, ns), visible in zip(s.rows, s.visibility_ns, strict=True):
        v = sensor.push(row, ns, visible)
        if not v.protected:
            frames_by_tick[v.tick] = v
    xy = tuple(record.get("policy", {}).get("goal_xy") or effective(cell, 4199)[0])
    return audit_strict_tv_window_from_frames(frames_by_tick, record.get("shadow", []), xy)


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
