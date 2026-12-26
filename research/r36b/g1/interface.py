"""R36 common v2. Immutable local choice, no policy or robot launch dependencies."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, fields

VERSION = "R36/common-v2"
ACTIONS = {"D2": ("H1", "WAIT", "RELEASE", "POLISH"), "D3": ("H1", "ARM", "BASE", "HOLD")}
TOTAL, STALE, REQUIRED = 18, 8, 6


@dataclass(frozen=True, slots=True)
class Sample:
    tick: int
    source: int | None
    published: int | None
    support: int | None
    speed_m_s: float | None
    dropped: bool
    missing: bool
    gap: int
    startup: bool
    fresh: bool
    streak: int


@dataclass(frozen=True, slots=True)
class Descent:
    cid: int
    epoch: int
    version: int
    tick: int
    start_xyz_m: tuple[float, ...]
    ref_delta_m: tuple[float, ...]
    active_tick: int | None = None
    accepted: bool | None = None
    first_drive_step: int | None = None
    complete: bool | None = None


@dataclass(frozen=True, slots=True)
class View:
    contract: str
    phase: str
    row: tuple[float, ...]
    goal_xy: tuple[float, float]
    goal_version: int
    vision_tick: int | None
    publication_tick: int | None
    source_age_ticks: int | None
    held_age_ticks: int | None
    vision_age_ms: float | None
    selected_skip: int
    history: tuple[Sample, ...]
    stable_count: int
    previous: tuple[int, int, int, str] | None
    last_observed_active: tuple[int, int, int] | None
    descent: Descent | None
    remaining_ticks: int
    sub_iters: int
    attempts: int
    wait_count: int
    wait_elapsed_ticks: int
    stale_elapsed_ticks: int
    last_cmd_tick: int
    phase_enter_tick: int
    baseline_phase: str
    baseline_packet: tuple[float, ...]
    available: tuple[str, ...]


class Sources:
    """Feed every publication up to the selected tick, including skipped decisions."""

    def __init__(self):
        self.history = ()
        self._last = self._published = self._scope = None

    def push(self, f, scope):
        t, s, row = f.tick, f.source_tick, f.row
        if self.history and t <= self.history[-1].tick or s is not None and not 0 <= s <= t:
            raise ValueError("noncausal history")
        if scope != self._scope:
            self.history = ()
            self._scope = scope
        fresh = s is not None and not (f.dropped or f.missing) and s != self._last
        if fresh:
            if self._last is not None and s <= self._last or s != max(0, t - 3):
                raise ValueError("unexpected source")
            self._published = t
            self._last = s
        elif s != self._last:
            raise ValueError("foreign held image")
        support = int(row[37]) if row else None
        speed = math.hypot(*row[33:36]) if row else None
        n = 0
        if fresh and row and support == 4 and speed < 0.025:
            n = 1
            if self.history:
                prev = self.history[-1]
                if prev.tick + 1 == t and not f.gap and prev.source == s - 1:
                    n += prev.streak
        item = Sample(
            t, s, self._published, support, speed, f.dropped, f.missing, f.gap, t < 3, fresh, n
        )
        self.history = (*self.history[-17:], item)
        return item


def fields_table():
    return dict(
        contract=VERSION,
        select="select(view) -> str",
        options=ACTIONS,
        limits=dict(total=TOTAL, stale=STALE, consecutive=REQUIRED),
        types={
            cls.__name__: {x.name: x.type for x in fields(cls)} for cls in (View, Sample, Descent)
        },
    )


def replay():
    """Deterministic clock counterexamples. Use the same reducer as the public port."""
    from types import SimpleNamespace

    cases = {}
    for name, drops, skipped in (
        ("normal_drop", {11}, set()),
        ("held", set(range(5, 26)), set()),
        ("one_in_nine", {t for t in range(4, 30) if t % 9}, set()),
        ("source_gap", set(), {8}),
        ("version", set(), set()),
        ("speed", set(), set()),
    ):
        stream = Sources()
        out = []
        s = last = None
        for t in range(30):
            if t in skipped:
                continue
            due = max(0, t - 3)
            if t not in drops and due not in skipped:
                s = due
            row = [0.0] * 52
            row[37] = 4
            if name == "speed" and t == 12:
                row[33] = 0.025
            f = SimpleNamespace(
                tick=t,
                source_tick=s,
                row=row,
                dropped=t in drops,
                missing=due in skipped,
                gap=t - last - 1 if last is not None else 0,
            )
            v = stream.push(f, (1, 1 + int(name == "version" and t >= 12)))
            out.append([t, s, v.published, t - s, t - v.published, v.streak])
            last = t
        cases[name] = out
    return dict(
        columns=["t", "s", "u", "source_age_ticks", "held_age_ticks", "stable_count"], cases=cases
    )


if __name__ == "__main__":
    import sys

    print(json.dumps(fields_table() if "--fields" in sys.argv else replay(), sort_keys=True))
