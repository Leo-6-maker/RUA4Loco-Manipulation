"""The same Runtime, socket, scheduler and XR. Feed skipped publications into common v2."""

from research.r35b import xr
from research.r35b.b2.intake import require
from rua.backends.system0 import System0Session
from rua.harness.runtime import Runtime

from .. import runtime as base
from ..runtime import _Bridge, effective, request_for
from .provider import Common, sha


class Port(base.Port):
    def advance(self, until=None):
        start = len(self.frames)
        frame = super().advance(until)
        if until is not None:
            for f in self.frames[start:]:
                if not f.protected:
                    self.policy.ingest(f, effective(self.cell, f.tick)[1])
        return frame

    def propose(self, row, packet, phase):
        p = self.pending
        super().propose(row, packet, phase)
        if p and p.cid:
            self.policy.sent(p, self.session.sent[p.cid])


class PublicRun(base.PublicRun):
    """One managed XR session. No simulated RPC completion or receipt synthesis."""

    def __init__(self, cell, session, *, h2=None):
        req = request_for(cell)
        require(h2 is None or h2.fixture is False, "no live fixtures")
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
        self.port = Port(cell, session, Common(req, cell["policy"], h2=h2))
        self.task = Runtime.mobile(req, self.port, lambda _: _Bridge(self.port))
        self.host = self.s.host = xr.XRHost(self.s.dispatch_callback)
        self.initial = None
        self.online = None

    def audit(self):
        data = super().audit()
        return dict(
            data,
            binding=dict(data["binding"], contract="R36-B/G1"),
            source=sha(__file__),
            choices=self.port.policy.choices,
            clock_hash=base.fingerprint(self.port.policy.clocks),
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
