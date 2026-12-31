"""Local, read-only action counterfactuals. Stop on the first different packet.

Only the recorded stream is real. Never attach any physical result to a shadow.
Independent state/receipt verification is in measure.py and mechanisms.py.
This diagnostic deliberately reuses E's actual policy implementations.
"""

from __future__ import annotations

import hashlib
import struct
from functools import lru_cache

from .audit_io import check, encode
from .mechanisms import FEEDBACK, OPS, packet_payload


@lru_cache(maxsize=1)
def selector():
    from research.r36_joint.lock import plugin
    from research.r36b.allocation import allocations

    return plugin(next(c for c in allocations() if c["arm"] == "10"))


def shadow(folder, c, r):
    from research.r36b.g1.provider import Common
    from research.r36b.runtime import effective, request_for
    from research.r36b.vision import VisionStream

    alternate = "H2" if c["policy"] == "H1" else "H1"
    model = Common(request_for(c), alternate, h2=selector() if alternate == "H2" else None)
    stream = VisionStream(c["vision_seed"])
    source = iter(FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
    next_index = 0
    digest = hashlib.sha256()
    result = dict(
        policy=c["policy"],
        alternative=alternate,
        matched=0,
        matched_active=0,
        first_phase_tick=None,
        first_packet_tick=None,
        first_phase_status=None,
        actual_op=None,
        alternative_op=None,
        actual_payload=None,
        alternative_payload=None,
        actual_phase=None,
        alternative_phase=None,
        actual_reason=None,
        alternative_reason=None,
        end="prefix_exhausted",
    )
    for row in r["proposals"]:
        t = row["tick"]
        if row["proposal"] is None:
            if t > 4200:
                break
            check(not row["packet"][0], "external action in selector prefix")
            continue
        while next_index <= t:
            raw = next(source)
            item = r["vision"][next_index]
            f = stream.push(raw[:-1], raw[-1], item["visible_ns"])
            check(
                f.tick == next_index and f.audit()["row_sha256"] == item["row_sha256"],
                "shadow input mismatch",
            )
            digest.update(bytes.fromhex(item["row_sha256"]))
            model.ingest(f, effective(c, next_index)[1])
            next_index += 1
        xy, version = effective(c, t)
        q = model.propose(
            f.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )
        digest.update(struct.pack("<I", t))
        if result["first_phase_tick"] is None and q.phase != row["phase"]:
            result.update(first_phase_tick=t, first_phase_status=[row["phase"], q.phase])
        if q.packet != tuple(row["packet"]):
            result.update(
                first_packet_tick=t,
                actual_op=OPS[int(row["packet"][0])],
                alternative_op=OPS[int(q.packet[0])],
                actual_payload=packet_payload(row["packet"]),
                alternative_payload=packet_payload(q.packet),
                actual_phase=row["phase"],
                alternative_phase=q.phase,
                actual_reason=row["proposal"]["reason"],
                alternative_reason=q.reason,
                end="first_packet_difference",
            )
            break
        state = row["state"]
        result["matched"] += 1
        result["matched_active"] += int(q.cid is not None)
        digest.update(encode([row["packet"], state, row["reason"]]))
        if state == "withdrawn":
            model.withdraw(q, row["reason"])
        else:
            check(state in ("idle", "sent"), "unknown in prefix")
            model.commit(q)
            if q.cid is not None:
                info = r["sent"][str(q.cid)]
                digest.update(encode(info))
                model.sent(q, info)
        if q.packet[0] == 4 and state == "sent":
            result["end"] = "authority_released"
            break
    result.update(
        visible_prefix_sha256=digest.hexdigest(),
        source_frames=next_index,
        alternatives_examined=len(model.choices),
        alternative_waits=sum(x["action"] == "WAIT" for x in model.choices),
    )
    return result
