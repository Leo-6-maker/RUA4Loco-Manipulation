"""Public Runtime.mobile, the original System0Session writer and an XR-only host.

No plant bootstrap here. The caller supplies an isolated session. A strategy
receives only the current public intent and its causal perception, never the
schedule, the raw archive or an acknowledgement inferred from a future step.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from research.r35b import xr
from research.r35b.b2.intake import require, same
from research.r35b.b13_gates import verify_gates
from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest
from rua.harness.receipts import Withdrawn
from rua.harness.runtime import Runtime

from .allocation import active_goal, allocations, goal_version
from .policy import provider
from .vision import VisionStream

ARMS = {
    "S": ("B1", "R0"),
    "00": ("H1", "R0"),
    "10": ("H2", "R0"),
    "01": ("H1", "R1"),
    "11": ("H2", "R1"),
}


def fingerprint(x):
    return hashlib.sha256(
        json.dumps(x, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def request_for(cell):
    require(any(same(c, cell) for c in allocations()), "unregistered block/arm")
    require(ARMS.get(cell["arm"]) == (cell["policy"], cell["scheduler"]), "effective strategy")
    return MobileRequest(cell["run_id"], goal_xy=active_goal(cell["template"], 0), max_retries=3)


def effective(cell, tick):
    # Never return a scheduled future intent to the policy.
    return tuple(active_goal(cell["template"], tick)), goal_version(cell["template"], tick)


def schedule(cell):
    out = []
    for t in range(4201):
        xy, version = effective(cell, t)
        if version != len(out):
            require(version == len(out) + 1, "goal order")
            out.append((t, xy))
    return out


def binding(cell, req, policy, s):
    ident = policy.identity()
    require(
        req == request_for(cell)
        and ident["task_id"] == req.task_id
        and ident["kind"] == cell["policy"]
        and ident["skill"] == "G1"
        and ident["initial_goal_xy"] == list(req.goal_xy)
        and s.scheduler == cell["scheduler"]
        and s.async_rt is True
        and s.delay_ms == cell["delay_ms"],
        "runtime binding",
    )
    return dict(
        task_id=req.task_id,
        request=asdict(req),
        policy=ident,
        session_id=s.session_id,
        owner=s.host.owner,
        xr_session=s.host.evidence["session"],
        scheduler=s.scheduler,
        delay_ms=s.delay_ms,
        assignment_sha256=fingerprint(cell),
        contract="R36-B/G0",
        transport="xr",
        origin_step=cell["origin_step"],
    )


class _Bridge:
    """MobileTask stages a copy. The underlying transactional provider has
    exactly one pending proposal, retired by Port.propose or fail-closed.
    """

    def __init__(self, port):
        self.port = port

    def __deepcopy__(self, memo):
        return _Bridge(self.port)

    @property
    def phase(self):
        p = self.port
        return p.pending.phase if p.pending is not None else p.policy.phase

    @property
    def walk_is_carry(self):
        return self.port.policy.walk_is_carry

    def summary(self):
        p = self.port
        return p.policy.summary() if p.pending is None else p.policy.staged_summary()

    def step(self, row):
        p = self.port
        require(p.pending is None and p.frame.row is row, "foreign selection")
        goal, version = effective(p.cell, p.frame.tick)
        p.pending = p.policy.propose(
            row,
            goal_xy=goal,
            goal_version=version,
            vision_tick=p.frame.source_tick,
            vision_age_ms=p.frame.vision_age_ms,
        )
        return p.pending.packet


class Port:
    """Raw authoritative frame at the write gate, visual projection at the FSM."""

    def __init__(self, cell, session, policy):
        self.cell = cell
        self.session = session
        self.policy = policy
        self.vision = VisionStream(cell["vision_seed"])
        self.pending = None
        self.frame = None
        self.frames = []
        self.proposals = []
        self.raw = None
        self.binding = None

    def bind(self, task_id):
        require(self.binding is not None and self.binding["task_id"] == task_id, "wrong task")
        self.session.bind(task_id)

    def advance(self, until=None):
        s = self.session
        while len(self.frames) < len(s.rows):
            i = len(self.frames)
            raw, arrived = s.rows[i]
            v = self.vision.push(raw, arrived, s.visibility_ns[i])
            self.frames.append(v)
            if raw is until:
                return v
        require(until is None, "foreign feedback")
        return None

    def observe(self):
        self.raw = self.session.observe()
        self.frame = self.advance(self.raw)
        if self.raw[29]:
            return self.raw
        require(self.frame.row is not None, "missing visual bootstrap")
        return self.frame.row

    def propose(self, row, packet, phase):
        require(row is self.frame.row, "unbound visual frame")
        p = self.pending
        if p is not None:
            require(
                (p.tick, p.phase, p.packet) == (self.frame.tick, phase, tuple(packet)),
                "wrong action or phase",
            )
        else:
            require(packet[0] in (0, 2, 4), "unowned task action")

        def finish(state, reason=None):
            self.proposals.append(
                dict(
                    tick=self.frame.tick,
                    phase=phase,
                    packet=list(packet),
                    source_tick=self.frame.source_tick,
                    proposal=asdict(p) if p else None,
                    state=state,
                    reason=reason,
                )
            )
            if p is not None:
                if state == "withdrawn":
                    self.policy.withdraw(p, reason)
                elif state == "unknown":
                    self.policy.unresolved(p)
                else:
                    self.policy.commit(p)
                self.pending = None

        try:
            self.session.propose(self.raw, packet, phase)
        except Withdrawn as exc:
            finish("withdrawn", str(exc))
            raise
        except Exception as exc:
            finish("unknown", type(exc).__name__)
            raise
        else:
            finish("sent" if packet[0] else "idle")

    def request_fence(self):
        self.session.request_fence()

    def fence(self, packet):
        self.session.fence(packet)


class PublicRun:
    """One managed XR session. No simulated RPC completion or receipt synthesis."""

    def __init__(self, cell, session, *, h2=None):
        req = request_for(cell)
        require(
            type(session) is System0Session and session.host is None and not session._bound,
            "exclusive session",
        )
        require(
            session.async_rt
            and session.scheduler == cell["scheduler"]
            and session.delay_ms == cell["delay_ms"],
            "frozen gate",
        )
        self.cell = cell
        self.s = session
        self.port = Port(cell, session, provider(req, cell["policy"], h2=h2))
        self.task = Runtime.mobile(req, self.port, lambda _: _Bridge(self.port))
        self.host = self.s.host = xr.XRHost(self.s.dispatch_callback)
        self.initial = None
        self.online = None

    def run(self, *, cancel_when=None):
        require(self.initial is None, "one task per session")
        with self.host:
            self.initial = self.port.binding = binding(
                self.cell, self.task.request, self.port.policy, self.s
            )
            self.online = self.task.run(cancel_when=cancel_when)
        if self.port.pending is not None:
            self.port.policy.unresolved(self.port.pending)
            self.port.pending = None
        return self.online

    def audit(self):
        require(
            self.initial is not None and self.online is not None and not self.s.thread.is_alive(),
            "unfinished session",
        )
        require(
            same(self.initial, binding(self.cell, self.task.request, self.port.policy, self.s))
            or (
                self.s.revocation
                and self.initial["owner"] == self.s.initial_owner
                and self.s.revocation["new_owner"] == self.s.host.owner
                and same(
                    self.initial,
                    dict(
                        binding(self.cell, self.task.request, self.port.policy, self.s),
                        owner=self.s.initial_owner,
                    ),
                )
            ),
            "changed binding",
        )
        self.port.advance()
        gates = verify_gates(self.s)
        return dict(
            binding=self.initial,
            online=asdict(self.online),
            trace=self.task.trace,
            policy=self.port.policy.summary(),
            vision=[v.audit() for v in self.port.frames],
            proposals=self.port.proposals,
            gate_sha256=fingerprint(gates),
            xr=self.s.host.evidence,
            source=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        )


def public_xr(cell, channel, key, folder, *, h2=None):
    """Only an existing local isolated System0 socket, never a hardware endpoint."""
    import socket

    require(
        isinstance(channel, socket.socket)
        and channel.family == socket.AF_UNIX
        and channel.type == socket.SOCK_SEQPACKET
        and not channel.getsockname()
        and not channel.getpeername(),
        "local anonymous pair only",
    )
    s = System0Session(
        channel, key, folder, async_rt=True, scheduler=cell["scheduler"], delay_ms=cell["delay_ms"]
    )
    return PublicRun(cell, s, h2=h2)
