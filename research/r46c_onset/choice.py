"""One offline decision on a visible SL prefix. No transport, authority or plant."""

import math
from dataclasses import dataclass

from research.r46c.reach import reach
from research.r46c.shadow import shadow


@dataclass(frozen=True)
class Decision:
    status: str
    s1: str = "NA"
    projection_m: float | None = None
    v: tuple | None = None
    f: tuple | None = None

    def action(self, arm):
        if self.status != "candidate":
            return None
        return {"V": self.v, "F": self.f, "S1": self.f if self.s1 == "soft_start" else self.v}[arm]


class Opportunity:
    """Consume even if this proposal will be vetoed. Never retry at a continuation."""

    def __init__(self):
        self.tag_tick = None
        self.spent = False

    def offer(self, proposal, frames, decision_ns):
        if self.spent or proposal is None:
            return None
        reason = proposal.reason or ""
        if any(x.startswith("walk:carry_a_to_b=") for x in reason.split("|")):
            self.tag_tick = proposal.tick
        elif any(x.startswith("walk:") for x in reason.split("|")):
            self.tag_tick = None
        p = tuple(proposal.packet)
        if self.tag_tick is None or not p or p[0] != 5:
            return None
        self.spent = True
        if (
            len(p) != 12
            or not all(math.isfinite(x) for x in p)
            or p[1] != proposal.cid
            or p[2] != proposal.epoch
            or p[1] <= 0
            or any(x != int(x) for x in p[1:3])
            or p[1] >= 2**31
            or any(p[7:])
        ):
            return Decision("invalid")
        if not math.hypot(p[3], p[4]):
            return Decision("zero_or_turn")
        if abs(p[3]) > 0.45 or abs(p[4]) > 0.32 or abs(p[5]) > 0.65 or not 0.15 <= p[6] <= 6:
            return Decision("outside_bounds")
        if decision_ns is None or len(frames) != 6 or any(x.arrival_ns is None for x in frames):
            return Decision("missing")
        check = shadow(
            frames,
            decision_ns=decision_ns,
            epoch=proposal.epoch,
            tick=proposal.tick,
            tag="carry_a_to_b",
            op=5,
            first=True,
        )
        if check.label not in ("unchanged", "soft_start"):
            return Decision("unverified")
        if frames[-1].row[4] != 2:
            return Decision("wrong_mode")
        projection, vote = reach([x.row for x in frames])
        if projection is None:
            return Decision("projection_missing")
        return Decision(
            "candidate", vote, projection, p, (*p[:3], p[3] * 0.75, p[4] * 0.75, *p[5:])
        )
