"""Read published frames only. Rebuild the old sync camera from recorded data."""

import hashlib
import math
import struct
from dataclasses import dataclass

import numpy as np

from research.r36b.vision import VisionStream
from research.r37.records import check, rows


@dataclass(frozen=True)
class Snapshot:
    tick: int
    source: int
    selected: bool
    pos: tuple
    speed: float
    width: float
    force: float
    support: int
    pads: int

    @property
    def z(self):
        return self.pos[2] * 1000


def project(t, src, chosen, pv, width, force):
    pad = 3 if 0.009 <= width <= 0.026 and force > 0.20 else 0
    support = 2 if pv[2] < 0.25 else (1 if pv[1] < 0.45 else 4) if pv[2] <= 0.545 else 0
    return Snapshot(
        t,
        src,
        chosen,
        tuple(map(float, pv[:3])),
        math.hypot(*pv[3:6]) * 1000,
        float(width) * 1000,
        float(force),
        support,
        pad,
    )


def camera(tag, folder, cell, r, s, origin):
    """Determine each source before any grouping. No future or ground-truth contact in predictions."""
    if tag["group"] == "R34":
        # Exact draw order of the synchronous camera. The historical frame
        # stream was not saved, so this remains a reconstructed measurement.
        seed = int(hashlib.sha256(("obs_" + cell["scenario_key"]).encode()).hexdigest()[:8], 16)
        rng = np.random.default_rng(seed)
        src = 0
        noisy = []
        frames = {}
        for t, k in enumerate(range(origin, len(s), 5)):
            err = [rng.normal(0, 0.0025), rng.normal(0, 0.0025), rng.normal(0, 0.0015)]
            noisy.append([*(s[k, 49:52] + err), *(s[k, 56:59] + rng.normal(0, 0.004, 3))])
            rng.normal(0, 0.015, 4)
            if t >= 3 and rng.random() >= 0.05:
                src = t - 3
            frames[t] = project(t, src, True, noisy[src], s[k - 1, 45:47].mean(), s[k, 60])
        return frames
    # The R36/37 vision module only decodes delayed 100 Hz packets from bytes.
    # Verify the inputs and existing audit hashes including capture/visibility.
    chosen = {int(q["tick"]): int(q["decision_ns"]) for q in rows(folder / "decisions.csv")}
    check(list(chosen) == [v["tick"] for v in r["proposals"]], "selected clock")
    stream = VisionStream(cell["vision_seed"])
    feed = struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes())
    frames = {}
    for raw, obs in zip(feed, r["vision"], strict=True):
        f = stream.push(raw[:-1], raw[-1], obs["visible_ns"])
        check(f.audit() == obs, "published packet")
        if f.protected:
            continue
        t = f.tick
        k = origin + 5 * t
        check(
            k < len(s)
            and abs(raw[1] - s[k, 1]) < 1e-8
            and np.array_equal(raw[30:33], s[k, 49:52])
            and np.array_equal(raw[33:36], s[k, 56:59])
            and np.array_equal(raw[24:26], s[k - 1, 45:47])
            and raw[44] == s[k, 60],
            "observation clock",
        )
        if f.row is None:
            continue
        check(
            f.source_tick <= t
            and f.source_visible_ns <= f.visible_ns
            and (t not in chosen or f.visible_ns <= chosen[t]),
            "future",
        )
        v = f.row
        frames[t] = project(t, f.source_tick, t in chosen, v[30:36], 0.5 * (v[24] + v[25]), v[44])
        check(frames[t].pads == v[36] and frames[t].support == v[37], "different sensor")
    check(chosen.keys() <= frames.keys(), "incomplete decision feed")
    return frames


def target(template, tick):
    if template == "F4":
        return (1060, (0.425, 0.740)) if tick >= 1060 else (0, (0.425, 1.180))
    return 0, (0.425, 1.12 if template == "SL" else 0.9)


def archive_traces(tag, r):
    policy = r if tag["group"] == "R34" else r["policy"]
    return policy["trace"], policy["decisions"]
