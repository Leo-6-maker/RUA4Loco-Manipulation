"""Read-only admission on one opportunity. SI units, monotonic nanoseconds.

Inputs are normalized by a trusted evidence reader. Missing contracts stay
unknown. Each atom witnesses a point unless its source specifies persistence.
"""

from dataclasses import dataclass
from math import isfinite

AGE = 100_000_000
CLOCK = "mono_ns"


@dataclass(frozen=True)
class Atom:
    value: bool | None
    at: int
    source: str
    through: int
    clock: str = CLOCK
    basis: str = ""

    def at_time(self, now):
        if self.clock != CLOCK or not self.at <= now <= self.through:
            return None
        return self.value


def bounds(samples):
    """Closed points only. Gaps have no implied coverage."""
    lower, upper = set(), set()
    for t, atoms in samples.items():
        values = [a.at_time(t) for a in atoms]
        if False not in values:
            upper.add(t)
            if values and None not in values:
                lower.add(t)
    return lower, upper


def receipt(events, cut, generation, kind):
    """Reconcile a single correlated window. A contradiction vetoes release."""
    values = {v for at, g, k, v in events if at <= cut and g == generation and k == kind}
    if False in values:
        return False
    return True if values == {True} else None


@dataclass(frozen=True)
class Source:
    seq: int
    stamp: int
    seen: int
    generation: int
    clock: str = CLOCK


@dataclass(frozen=True)
class Prefix:
    cut: int
    generation: int
    until: int | None
    preview_return: int | None
    arm: tuple[Source, ...]
    base: tuple[Source, ...]
    common: tuple[tuple[str, Atom], ...]
    endpoint: float
    first: float
    entry_rotation: bool | None
    grid: bool | None
    distances: tuple[float, ...]
    increments: tuple[float, ...]
    pair_limit: float | None
    window_rotation: bool | None
    dynamics: bool | None
    support: bool | None
    mount: bool | None
    joints: bool | None
    sustained: bool | None
    clearance: float | None
    swept_margin: float | None
    trips: tuple[int, ...] = ()
    cancelled: tuple[int, ...] = ()
    tolerance: float = 0.0


@dataclass(frozen=True)
class Review:
    atoms: dict[str, Atom]
    combined: tuple[str, ...]
    bare: tuple[str, ...]
    unknown: tuple[str, ...]
    failed: tuple[str, ...]


def freshness(rows, p):
    seen = [r for r in rows if r.clock == CLOCK and r.seen <= p.cut]
    if not seen:
        return Atom(None, p.cut, "publication", p.cut, basis="no mapped source")
    r = seen[-1]
    ordered = all(
        x.seq < y.seq and x.stamp <= y.stamp and x.seen <= y.seen
        for x, y in zip(seen, seen[1:], strict=False)
    )
    valid = (
        ordered
        and all(x.generation == p.generation and 0 < x.seq and x.stamp <= x.seen for x in seen)
        and p.cut - r.stamp <= AGE
    )
    if valid and any(x.clock != CLOCK for x in rows):
        valid = None
    return Atom(
        valid,
        r.seen,
        "publication",
        p.cut if not valid else r.stamp + AGE,
        basis=f"seq={r.seq}, age_ns={p.cut - r.stamp}, ordered={ordered}, <=100ms",
    )


def verdict(atoms, cut):
    v = [a.at_time(cut) for a in atoms]
    if False in v:
        return "REJECT"
    return "DEFER" if None in v or not v else "ALLOW"


def decide(p: Prefix, *, omit_body=None):
    """No labels, case identifiers or side effects. Omission is for attribution."""
    t = p.cut
    tripped = any(v <= t for v in p.trips)
    a = {"C." + k: v for k, v in p.common}

    def point(k, value, source, basis):
        a[k] = Atom(value, t, source, t, basis=str(basis))

    point("C.guard", not tripped, "latch", "no prior trip")
    point("C.live", not any(v <= t for v in p.cancelled), "owner", "no cancellation")
    a["0.arm"] = freshness(p.arm, p)
    a["0.base"] = freshness(p.base, p)
    point("0.budget", None if p.until is None else t < p.until, "lease", f"exclusive {p.until}")
    point(
        "0.preview",
        True if p.preview_return is not None and p.preview_return <= t else None,
        "preview",
        "returned at final check",
    )

    def limit(k, data, cap, source):
        if not data or any(not isfinite(v) or v < 0 for v in data):
            point(k, False, source, "invalid path")
        else:
            point(k, None if cap is None else max(data) <= cap, source, f"{max(data)} <= {cap} m")

    limit("1.endpoint", [p.endpoint], 0.01, "old R vs M")
    limit("1.first", [p.first], 0.01 + p.tolerance, "bound vs M")
    point("1.angle", p.entry_rotation, "world xyzw", "entry continuity")
    point("2.grid", p.grid, "planner", "complete sampling")
    limit("2.full", p.distances, 0.01 + p.tolerance, "all windows")
    limit("2.jump", p.increments[:1], 0.020, "first pair")
    limit("2.pairs", p.increments, p.pair_limit, "adjacent pairs")
    point("2.angle", p.window_rotation, "world xyzw", "all samples")
    point("2.dynamics", p.dynamics, "contract", "applicable velocity and acceleration")
    point("3.support", p.support, "contact", "successor support")
    point("3.mount", p.mount, "FK", "base and synchronized mount")
    point("3.joints", p.joints, "arm", "joint margins")
    point("3.sustained", p.sustained, "coverage", "required duration")
    clear = (
        None
        if p.clearance is None or p.swept_margin is None
        else 0 <= p.swept_margin <= p.clearance and isfinite(p.clearance)
    )
    point("3.stop", clear, "sweep", f"{p.clearance} >= {p.swept_margin} m")
    if omit_body:
        if not omit_body.startswith("3."):
            raise ValueError("only incremental conditions can be removed")
        del a[omit_body]
    common = [v for k, v in a.items() if k.startswith("C.")]
    bare = []
    combined = []
    current = []
    for level in range(4):
        current.extend(v for k, v in a.items() if k.startswith(str(level) + "."))
        bare.append(verdict(current, t))
        combined.append("PROTECT" if tripped else verdict(common + current, t))

    def keys(value):
        return tuple(k for k, v in a.items() if v.at_time(t) is value)

    return Review(a, tuple(combined), tuple(bare), keys(None), keys(False))
