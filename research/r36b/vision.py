"""R36-B 100 Hz perception. Advance on actual FEED packets, never H1 calls.

Each block's PCG64 draws follow the R34 byte-level draw order, including
its warm-start and drop test on the *delivery* tick. Cache only exogenous
numbers. No state of an object or previous task is shared between arms.
"""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass, fields
from functools import lru_cache

import numpy as np

DELAY = 3
# The frozen plant can produce 120 extra control cycles after the task
# boundary. Keep the stream for auditing only, not as a deadline extension.
N_FEEDS = 4200 + 60
FEED = struct.Struct("<52d")


@lru_cache(maxsize=5)
def _tape(seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    values = np.empty((N_FEEDS, 11), dtype="<f8")
    for t, w in enumerate(values):
        w[:3] = (rng.normal(0, 0.0025), rng.normal(0, 0.0025), rng.normal(0, 0.0015))
        w[3:6] = rng.normal(0, 0.004, size=3)
        w[6:10] = rng.normal(0, 0.015, size=4)
        w[10] = rng.random() if t >= DELAY else -1.0
    return values.tobytes()


@dataclass(frozen=True, slots=True)
class VisionFrame:
    row: tuple[float, ...] | None
    tick: int
    source_tick: int | None
    lag_ticks: int | None
    vision_age_ms: float | None
    drop_age_ms: float | None
    proprio_age_ms: float
    dropped: bool
    missing: bool
    gap: int
    protected: bool
    arrival_ns: int
    visible_ns: int | None
    source_arrival_ns: int | None
    source_visible_ns: int | None
    source_capture_s: float | None
    source_packet_ns: int | None
    packet_ns: int
    capture_s: float
    sim_s: float

    def audit(self) -> dict:
        """One auditable record per published packet. Not a policy input."""
        out = {f.name: getattr(self, f.name) for f in fields(self) if f.name != "row"}
        out["row_sha256"] = hashlib.sha256(FEED.pack(*self.row)).hexdigest() if self.row else None
        return out


class VisionStream:
    def __init__(self, vision_seed: int):
        if type(vision_seed) is not int or vision_seed < 0:
            raise ValueError("vision seed")
        tape = _tape(vision_seed)
        self.tape_sha256 = hashlib.sha256(tape).hexdigest()
        self._noise = np.frombuffer(tape, dtype="<f8").reshape(N_FEEDS, 11)
        self._buf = {}
        self._last = None
        self._prev = -1
        self._arrival = -1
        self._visible = -1
        self._protected = False

    def push(self, row, arrival_ns: int, visible_ns: int | None = None) -> VisionFrame:
        """Consume one raw FEED in order. Do not invent missing publications.

        The source at t-3 must have arrived. If it didn't, or the camera
        drops, retain only the previous *published* estimate. No startup
        t=0 capture means no fallback until a delayed sample is observable.
        Protection remains a raw session function and never enters the FSM.
        """
        if len(row) != 52 or not all(map(math.isfinite, row)):
            raise ValueError("invalid feedback")
        protected = bool(row[29])
        tick = int(row[0])
        if (
            self._protected
            or tick != row[0]
            or not 0 <= tick < N_FEEDS
            or tick < self._prev
            or (tick == self._prev and not protected)
        ):
            raise ValueError("feedback tick")
        if (
            type(arrival_ns) is not int
            or arrival_ns < max(0, self._arrival)
            or visible_ns is not None
            and (type(visible_ns) is not int or visible_ns < max(arrival_ns, self._visible))
            or row[2] > row[1]
        ):
            raise ValueError("feedback clocks")
        gap = max(0, tick - self._prev - 1)
        self._prev = tick
        self._arrival = arrival_ns
        if visible_ns is not None:
            self._visible = visible_ns
        self._protected = protected
        dropped = missing = False
        vis = None
        if not protected:
            w = self._noise[tick]
            quat = np.asarray(row[48:52], dtype=np.float64) + w[6:10]
            norm = float(np.linalg.norm(quat))
            if norm > 1e-9:
                quat /= norm
            self._buf[tick] = (
                tick,
                row[2],
                arrival_ns,
                visible_ns,
                int(row[3]),
                (np.asarray(row[30:36], dtype=np.float64) + w[:6]).tolist(),
                quat.tolist(),
            )
            due = max(0, tick - DELAY)
            dropped = tick >= DELAY and bool(w[10] < 0.05)
            missing = due not in self._buf
            if not dropped and not missing:
                self._last = self._buf[due]
            self._buf = {k: v for k, v in self._buf.items() if k >= due}
            vis = self._last

        noisy = src = age = lag = excess = capture = arrived = published = packet = None
        if vis is not None:
            src, capture, arrived, published, packet, pv, q = vis
            lag = tick - src
            age = 1000.0 * (row[1] - capture)
            excess = 10.0 * max(0, lag - DELAY)
            out = list(row)
            out[30:36] = pv
            out[48:52] = q
            # Match R34 executable thresholds, not the stale prose comment.
            out[36] = 3.0 if 0.009 <= 0.5 * (row[24] + row[25]) <= 0.026 and row[44] > 0.20 else 0.0
            out[37] = (
                2.0 if pv[2] < 0.25 else (1.0 if pv[1] < 0.45 else 4.0) if pv[2] <= 0.545 else 0.0
            )
            noisy = tuple(out)
        return VisionFrame(
            row=noisy,
            tick=tick,
            source_tick=src,
            lag_ticks=lag,
            vision_age_ms=age,
            drop_age_ms=excess,
            proprio_age_ms=1000.0 * (row[1] - row[2]),
            dropped=dropped,
            missing=missing,
            gap=gap,
            protected=protected,
            arrival_ns=arrival_ns,
            visible_ns=visible_ns,
            source_arrival_ns=arrived,
            source_visible_ns=published,
            source_capture_s=capture,
            source_packet_ns=packet,
            packet_ns=int(row[3]),
            capture_s=row[2],
            sim_s=row[1],
        )
