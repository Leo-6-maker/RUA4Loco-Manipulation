"""Common XR adapter for R37. No SDK, owner, socket or scheduling substitutes."""

import socket
from dataclasses import asdict

from research.r35b import xr
from research.r35b.b13_gates import verify_gates
from research.r36b.g1.port import Port
from research.r36b.runtime import _Bridge, fingerprint
from rua.harness.runtime import Runtime

from .design import request_for
from .provider import Placement
from .records import check, digest, sha
from .terminal import WitnessSession

CONTRACT = "R37/placement-v1"


class Execution:
    def __init__(self, cell, channel, key, folder):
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
        if cell.get("campaign"):
            from research.r38.camera import managed_port

            self.port = managed_port(cell, self.s, req)
        else:
            self.port = Port(cell, self.s, Placement(req, cell["rule"]))
        self.task = Runtime.mobile(req, self.port, lambda _: _Bridge(self.port))
        self.host = self.s.host = xr.XRHost(self.s.dispatch_callback)
        self.initial = self.online = None

    def binding(self, owner):
        s = self.s
        req = self.task.request
        policy = self.port.policy.identity()
        check(
            req == request_for(self.cell)
            and s.scheduler == self.cell["scheduler"] == "R1"
            and s.async_rt
            and s.delay_ms == self.cell["delay_ms"]
            and policy["kind"] == self.cell["policy"] == "H1"
            and policy["skill"] == "G1"
            and policy["progress"]["rule"] == self.cell["rule"]
            and policy["task_id"] == req.task_id
            and s.origin == self.cell["origin_step"],
            "public request does not match the assignment",
        )
        return dict(
            task_id=req.task_id,
            request=asdict(req),
            policy=policy,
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
            and digest(self.initial) == digest(self.binding(s.initial_owner))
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
            **(self.port.study() if self.cell.get("campaign") else {}),
        )
