"""Deterministic *synthetic* CPU stimuli. No snapshots from a future physical batch."""

from research.r36b.allocation import allocations
from research.r36b.g1.loop import timestamps
from research.r36b.loopback import placement_tape
from research.r36b.policy import borderline_frames


def group(delay=40):
    cells = allocations()
    block = next(c["block_id"] for c in cells if c["template"] == "F1" and c["delay_ms"] == delay)
    return {c["arm"]: c for c in cells if c["block_id"] == block}


def tape(name):
    if name in ("start", "race"):
        return borderline_frames()
    template = list(placement_tape())
    if name == "D2":
        return tuple(template)
    if name == "extended":
        count = 73
    elif name == "stall":
        count = 146
    elif name in ("arm", "base", "hold", "late_arm", "neutral"):
        count = 136
    else:
        raise ValueError(name)
    result = []
    for i in range(count):
        r = list(template[min(i, 56)])
        t = i
        if name in ("late_arm", "hold") and i >= 88:
            t = (3114 if name == "late_arm" else 3264) + i - 88
        r[0] = float(t)
        r[3] = 1_000_000_000.0 + 10_000_000 * t
        if name == "stall":
            if i >= 50:
                r[32] = 0.522
            if i >= 52:
                r[10] = 0.5448
            # Only the special echo receiver may expose these IDs, and only
            # after it has actually received the matching candidate on the socket.
            if 53 <= i <= 98:
                r[6:8] = 1003.0, float(i < 98)
            if 99 <= i <= 143:
                r[6:8] = 1004.0, float(i > 98)
            if i >= 144:
                r[6:8] = 1004.0, 0.0
        elif name != "extended":
            if i >= 50:
                r[32] = 0.522
            if 52 <= i < 63:
                r[7] = 1.0
            if i >= 67:
                r[24:26] = 0.044, 0.044
                r[44] = 0.0
                r[31] = 0.9 if name == "neutral" else 1.12 if name == "base" else 0.96
            if i >= 88:
                r[8:11] = 0.38, 0.9, 0.625
        result.append(tuple(r))
    return tuple(result)


def preview(cell, name):
    """CPU identity test, no transport. Use only actual causal proposals."""
    from research.r36b.g1.probes import commit
    from research.r36b.g1.provider import Common
    from research.r36b.runtime import request_for
    from research.r36b.vision import VisionStream

    from .lock import plugin

    m = Common(request_for(cell), cell["policy"], h2=plugin(cell))
    stream = VisionStream(cell["vision_seed"])
    result = []
    for row in timestamps(cell, tape(name)):
        f = stream.push(row, int(row[3]))
        m.ingest(f, 1)
        p = m.propose(
            f.row,
            goal_xy=(0.425, 0.9),
            goal_version=1,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )
        if p.cid or p.phase != m.phase or p.reason.startswith("H2_"):
            result.append((p.tick, p.phase, p.cid, int(p.packet[0]), p.reason))
        commit(m, p)
    return result, [x["action"] for x in m.choices]
