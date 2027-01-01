"""One offline vote at the first carry proposal. Never emits a command."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Vote:
    label: str
    xy_multiplier: float | None
    reasons: tuple[str, ...]


def shadow(frames, *, decision_ns, epoch, tick, tag, op, first):
    """Consume the last six consecutive published VisionFrames ending at the proposal."""
    if not first or tag != "carry_a_to_b" or op != 5:
        return Vote("outside", None, ())
    if len(frames) != 6 or not 5 <= tick < 4200:
        return Vote("unknown", None, ("history",))
    prev_visible = -1
    for t, frame in enumerate(frames, start=tick - 5):
        row = frame.row
        if (
            frame.protected
            or frame.gap
            or frame.tick != t
            or row is None
            or len(row) != 52
            or row[0] != t
            or row[5] != epoch
            or row[29]
            or row[38]
            or frame.visible_ns is None
            or frame.source_visible_ns is None
            or not prev_visible <= frame.visible_ns <= decision_ns
            or not 0 <= frame.arrival_ns <= frame.visible_ns
            or not 0 <= frame.source_visible_ns <= frame.visible_ns
            or frame.source_tick is None
            or not 0 <= frame.source_tick <= t - 3
            or frame.vision_age_ms is None
            or not 0 <= frame.vision_age_ms <= 90
            or not all(math.isfinite(row[i]) for i in (10, 24, 25, 28, 41, 43, 45))
        ):
            return Vote("unknown", None, ("clock_or_visibility",))
        prev_visible = frame.visible_ns
    # No object truth, contact truth, event bits, episode identifier, or scheduler input.
    rows = [f.row for f in frames]
    reasons = []
    if any(r[28] != 15 or r[45] < 55 or r[43] >= 0.035 or abs(r[41]) >= 0.08 for r in rows):
        reasons.append("base_motion")
    if abs(rows[-1][10] - rows[0][10]) >= 0.0025:
        reasons.append("tcp_vertical_motion")
    if any(max(r[i] for r in rows) - min(r[i] for r in rows) >= 0.001 for i in (24, 25)):
        reasons.append("finger_motion")
    if reasons:
        return Vote("soft_start", 0.75, tuple(reasons))
    return Vote("unchanged", 1.0, ())
