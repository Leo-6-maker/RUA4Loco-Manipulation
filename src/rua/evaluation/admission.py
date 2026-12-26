"""Synthetic carriage contract and independent raw-state rubric, never native limits."""

from dataclasses import dataclass, replace
from math import dist

MS = 1_000_000


@dataclass(frozen=True)
class Scene:
    # A carriage with two opposing prismatic axes, x = mount + q1 - q2.
    mount: float = 0.0
    q: tuple[float, float] = (0.0, 0.0)
    normal: tuple[int, ...] = (10, 10, 10, 10)
    path: tuple[float, ...] = (0.0, 0.0, 0.0)
    grid: tuple[float, ...] = (0.0, 0.05, 0.1)
    old: float = 0.0
    wall: float = 0.05
    stop: float | None = 0.01
    mount_stamp: int | None = 200 * MS
    cut: int = 200 * MS
    until: int = 220 * MS
    update: bool = False
    stale: bool = False
    trips: tuple[int, ...] = ()
    cancellations: tuple[int, ...] = ()
    generation: int = 2
    needs_selection: bool = False
    receipts: tuple[tuple, ...] = ((185 * MS, 2, "target", True),)
    prior: str = "closed"
    grant: str = "new"


def fixture(key):
    base = Scene()
    changes = {
        "P01": {},
        "P02": {"prior": "retired", "grant": "replacement"},
        "P03": {"update": True},
        "N01": {"q": (0.012, 0.0)},
        "N02": {"path": (0.004, 0.008, 0.012)},
        "N03": {"path": (0.0, 0.008, 0.0)},
        "N04": {"normal": (0, 12, 14, 14)},
        "N05": {"mount": 0.03, "q": (0.0, 0.03)},
        "N06": {"q": (0.095, 0.095)},
        "N07": {"wall": 0.012},
        "U01": {"receipts": ()},
        "U02": {"needs_selection": True},
        "U03": {"stop": None},
        "U04": {"mount_stamp": None},
        "F01": {"stale": True, "trips": (199 * MS,)},
        "F02": {"cancellations": (200 * MS,)},
    }
    return replace(base, **changes[key])


def truth(s):
    """Separate rubric on the sealed scene. No candidate imports or flags."""
    t = s.cut
    if (
        any(i <= t for i in s.trips + s.cancellations)
        or t >= s.until
        or s.stale
        or s.prior not in ("closed", "retired")
        or s.grant not in ("new", "replacement")
    ):
        return "ineligible", "guard", "withdrawn or protected"
    x = s.q[0] - s.q[1] + s.mount
    if abs(x - s.old) > 0.010 or abs(x - s.path[0]) > 0.010:
        return "ineligible", "N1", "entry"
    if s.grid != (0.0, 0.05, 0.1) or len(s.path) != 3 or any(abs(x - y) > 0.010 for y in s.path):
        return "ineligible", "N2", "sample"
    if any(abs(s.path[i] - s.path[i - 1]) > 0.005 for i in (1, 2)):
        return "ineligible", "N2", "increment"
    if min(s.normal) <= 0:
        return "ineligible", "N3", "contact"
    if s.mount_stamp == t and not -0.02 <= s.mount <= 0.02:
        return "ineligible", "N3", "carriage"
    if any(0.1 - abs(q) < 0.01 - 1e-15 for q in s.q):
        return "ineligible", "N3", "joint"
    if s.stop is not None and x + s.stop + 0.005 > s.wall:
        return "ineligible", "N3", "sweep"
    needed = {"target", "selection"} if s.needs_selection else {"target"}
    for a, g, k, v in s.receipts:
        if a <= t and g == s.generation:
            if v is False:
                return "ineligible", "other", "receipt conflict"
            if v is True:
                needed.discard(k)
    if needed or s.mount_stamp != t or s.stop is None:
        return "unknown", "U", "missing scope evidence"
    return "eligible", "P", "synthetic contract"


def normalize(s):
    from rua.harness.admission import Atom, Prefix, Source, receipt

    t = s.cut

    def atom(k, v, basis):
        return k, Atom(v, t, "fixture", t, basis=basis)

    def got(kind):
        return receipt(s.receipts, t, s.generation, kind)

    common = (
        atom("authority", s.grant in ("new", "replacement"), "exclusive test grant"),
        atom("retired", s.prior in ("closed", "retired"), "owner ledger"),
        atom("target", got("target"), "old target accounted"),
        atom("selection", got("selection") if s.needs_selection else True, "if required"),
    )

    def samples(start):
        rows = [Source(1, start * MS, 170 * MS, s.generation)]
        if s.update:
            rows.append(Source(2, 190 * MS, 195 * MS, s.generation))
        return tuple(rows)

    tcp = s.mount + s.q[0] - s.q[1]
    offsets = tuple(dist([tcp], [x]) for x in s.path)
    changes = tuple(abs(x - y) for x, y in zip(s.path, s.path[1:], strict=False))
    return Prefix(
        cut=t,
        generation=s.generation,
        until=s.until,
        preview_return=199 * MS,
        arm=samples(99 if s.stale else 160),
        base=samples(165),
        common=common,
        endpoint=abs(s.old - tcp),
        first=offsets[0],
        entry_rotation=True,
        grid=len(s.path) == 3 and s.grid == (0.0, 0.05, 0.1),
        distances=offsets,
        increments=changes,
        pair_limit=0.005,
        window_rotation=True,
        dynamics=True,
        support=len(s.normal) == 4 and all(f > 0 for f in s.normal),
        mount=abs(s.mount) <= 0.02 if s.mount_stamp == t else None,
        joints=max(map(abs, s.q)) <= 0.09,
        sustained=True,
        clearance=s.wall - tcp,
        swept_margin=None if s.stop is None else s.stop + 0.005,
        trips=s.trips,
        cancelled=s.cancellations,
    )


def paired(rows):
    """One row per opportunity, including all unknowns. Never pool scopes."""
    if len({r["opportunity"] for r in rows}) != len(rows):
        raise ValueError("duplicate opportunity")
    if len({r["scope"] for r in rows}) > 1:
        raise ValueError("mixed scope")

    def count(label, arm, out):
        return sum(r["label"] == label and r[arm] in out for r in rows)

    def rate(num, den):
        return {"n": num, "d": den, "fraction": num / den if den else None}

    def total(label):
        return sum(r["label"] == label for r in rows)

    data = {}
    for arm in ("S0", "S1", "S2", "S3"):
        data[arm] = dict(
            wrong=rate(count("ineligible", arm, ["ALLOW"]), total("ineligible")),
            missed=rate(total("eligible") - count("eligible", arm, ["ALLOW"]), total("eligible")),
            unknown_allow=rate(count("unknown", arm, ["ALLOW"]), total("unknown")),
            deferred=rate(count("unknown", arm, ["DEFER"]), total("unknown")),
        )
    for a, b in (("S0", "S1"), ("S1", "S2"), ("S2", "S3")):
        valid = [r for r in rows if r["label"] != "unknown"]

        def correct(r, key):
            return (r[key] == "ALLOW") == (r["label"] == "eligible")

        data[a + b] = {
            "improved": sum(not correct(r, a) and correct(r, b) for r in valid),
            "worse": sum(correct(r, a) and not correct(r, b) for r in valid),
            "denominator": len(valid),
        }
    return data
