"""One fixed simulation proposal per isolated owner. No transport or controller imports."""

import json
import math
import os
from dataclasses import dataclass
from time import monotonic_ns

from .revocation import Authority


@dataclass(frozen=True)
class Epoch:
    authority: Authority
    slot: str
    action: str
    version: str
    reset: str


@dataclass(frozen=True)
class Check:
    epoch: Epoch
    ack: tuple[str, str, bool] | None
    supported: bool
    exclusive: bool
    geometry: bool
    healthy: bool
    remaining: int
    wire: bytes

    def reason(self, p, now):
        """Only a correlated service completion can supply ack."""
        e = self.epoch
        if self.healthy is not True:
            return "PROTECT"
        if self.supported is not True or self.exclusive is not True:
            return "INTERFACE"
        if not e.reset or self.ack != (e.authority.boot, e.reset, True) or self.ack[2] is not True:
            return "RESET"
        if (
            e.action not in ("I7", "I14")
            or not e.slot
            or type(self.remaining) is not int
            or self.remaining != 1
        ):
            return "SCOPE"
        if not p.valid(e.authority, now) or p.version != e.version or p.body != self.wire:
            return "STALE"
        if self.geometry is not True:
            return "PREVIEW"
        return None


def install(g, p, prepared, clock, refresh, deliver):
    """Single serialized submit. Closure of the owner and downstream drain are separate."""
    if prepared.reason(p, clock()) or g.request(p, clock()) != "NEW" or not g.bind(p, clock()):
        return False

    def review():
        current = refresh()
        return current == prepared and current.reason(p, clock()) is None

    return g.tick(p, 1, clock, review, deliver)


def _mark(root, name, data):
    with (root / name).open("x") as f:
        json.dump(data, f, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    if os.name == "posix":
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def reserve(root, slot, data):
    """For a serialized, exclusively locked campaign. Recovery is read-only."""
    if (root / "STOP").exists() or slot not in "N1 I1 I2 N2 N3 I3 H1 C1 C2 H2".split():
        raise RuntimeError("closed")
    _mark(root, slot + ".reserved", data)


def stop(root, reason):
    _mark(root, "STOP", dict(ns=monotonic_ns(), reason=reason))


def score(measured, aligned):
    """Independent descriptive XYZ errors. The original motion scorer remains authoritative."""
    if (
        not measured
        or len(aligned) != len(measured)
        or any(
            len(p) != 3 or not all(map(math.isfinite, p))
            for seq in (measured, aligned)
            for p in seq
        )
    ):
        raise ValueError("need aligned finite xyz")
    errors = [math.dist(x, y) for x, y in zip(measured, aligned, strict=True)]
    return dict(
        n=len(errors),
        peak_m=max(errors),
        rms_m=math.sqrt(math.fsum(x * x for x in errors) / len(errors)),
        dz_m=measured[-1][2] - measured[0][2],
    )


def fixed_window(ee, grid, mount=None):
    """Read-only pose continuity on every sample, keeping the measured anchor."""
    from .continuous import angle

    dim = 7 if mount is None else 14
    if not grid or len(ee) != 7 or (mount is not None and len(mount) != 7):
        raise ValueError("missing pose")
    for ts, x in grid:
        if (
            len(ts) != len(x)
            or len(ts) < 2
            or not all(map(math.isfinite, ts))
            or any(b <= a for a, b in zip(ts, ts[1:], strict=False))
            or any(len(v) != dim or not all(map(math.isfinite, v)) for v in x)
        ):
            raise ValueError("malformed window")

    def metrics(p, j):
        if not all(map(math.isfinite, p)):
            raise ValueError("nonfinite measurement")
        v = grid[0][1]
        return dict(
            zero_m=math.dist(p[:3], v[0][j : j + 3]),
            first_jump_m=math.dist(v[0][j : j + 3], v[1][j : j + 3]),
            peak_m=max(math.dist(p[:3], r[j : j + 3]) for _, rows in grid for r in rows),
            peak_rad=max(angle(p[3:], r[j + 3 : j + 7]) for _, rows in grid for r in rows),
            adjacent_m=max(
                math.dist(a[j : j + 3], b[j : j + 3])
                for _, rows in grid
                for a, b in zip(rows, rows[1:], strict=False)
            ),
        )

    return dict(ee=metrics(ee, 0), mount=None if mount is None else metrics(mount, 7))
