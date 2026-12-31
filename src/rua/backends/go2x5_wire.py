"""Versioned little-endian Go2-X5 SEQPACKET transport. No simulator dependencies."""

from __future__ import annotations

import math
import socket
import struct

FORMATS = {33: struct.Struct("<48d"), 34: struct.Struct("<52d")}
MAX_FRAME_BYTES = max(f.size for f in FORMATS.values())


class FrameError(ValueError):
    """The peer did not provide one valid telemetry record."""


class SafetyStop(RuntimeError):
    """A correctly sized native protection record, potentially without a pose."""

    def __init__(self, row: tuple[float, ...]) -> None:
        self.row = row
        super().__init__(f"plant protection at tick {row[0]}")


def frame_format(version: int) -> struct.Struct:
    if version not in FORMATS:
        raise FrameError(f"unknown telemetry version {version!r}")
    return FORMATS[version]


def parse_frame(raw: bytes, version: int) -> tuple[float, ...]:
    fmt = frame_format(version)
    if len(raw) != fmt.size:
        raise FrameError(f"R{version} requires {fmt.size} bytes, received {len(raw)}")
    row = fmt.unpack(raw)
    if row[29] > 0.5:
        raise SafetyStop(row)
    if row[29] != 0 or not all(map(math.isfinite, row)):
        raise FrameError("invalid protection flag or non-finite telemetry")
    return row


def receive_frame(sock: socket.socket, version: int) -> tuple[float, ...]:
    """Read exactly one packet. A clipped 416-byte packet is never a valid R33 record."""
    frame_format(version)
    raw, _, flags, _ = sock.recvmsg(MAX_FRAME_BYTES)
    if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
        raise FrameError("truncated SEQPACKET message")
    if not raw:
        raise EOFError("plant socket closed")
    row = parse_frame(raw, version)
    for q in (row[11:15], row[48:52]) if version == 34 else (row[11:15],):
        if not math.isclose(math.hypot(*q), 1.0, abs_tol=1e-5):
            raise FrameError("invalid pose quaternion")
    return row


def world_to_body(dx: float, dy: float, yaw: float) -> tuple[float, float]:
    """Rotate a world displacement into forward/left components at the current yaw."""
    c, s = math.cos(yaw), math.sin(yaw)
    return c * dx + s * dy, -s * dx + c * dy


def body_to_world(forward: float, left: float, yaw: float) -> tuple[float, float]:
    return world_to_body(forward, left, -yaw)
