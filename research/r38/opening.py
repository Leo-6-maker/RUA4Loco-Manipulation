"""B: bound an opening delay to one natural H1 release, with the original G1 clock."""

from copy import deepcopy

from research.r36b.g1.provider import sha
from research.r37.choice import parcel_bottom
from rua.harness.mobile import IDLE, standing

from .policy import Method


def cue(previous, current, bottom):
    """Two adjacent, independently stamped z estimates. Heights are millimetres."""
    if previous is None or current is None or current[0] != previous[0] + 1:
        return False
    return abs(current[1] - previous[1]) > 2 or bottom is not None and bottom > 5


class Opening(Method):
    """Never reinterpret a downward step or delay a C2-generated release."""

    def __init__(self, request):
        super().__init__(request, "C2")
        self.method = "OPEN"
        self._binding["effect"].update(method=self.method, opening=sha(__file__))
        self.recent = (None, None)
        self.armed = self.domain = None
        self.seen = 0

    def ingest(self, frame, goal_version):
        s = super().ingest(frame, goal_version)
        row = frame.row
        if self.domain != self.scope or not row or row[4] != 2 or row[29]:
            self.domain = self.scope
            self.recent = (None, None)
            self.armed = None
        valid = bool(
            row
            and s.fresh
            and not s.gap
            and frame.tick - s.source == 3
            and 0 <= frame.vision_age_ms <= 30.000001
        )
        image = (s.source, 1000 * row[32]) if valid else None
        self.recent = self.recent[-1], image
        if self.armed is not None:
            if self.phase != "RELEASE" or row[36] != 3 or frame.tick >= self.armed["until"]:
                self.armed = None
            elif valid:
                self.seen += 1
                if self.seen >= 2:
                    self.armed = None
        return s

    def withdraw(self, p, reason):
        self.armed = None
        super().withdraw(p, reason)

    def _choose(self, before, after, row, packet, source, age_ms):
        base = super()._choose(before, after, row, packet, source, age_ms)
        t = int(row[0])
        if before.phase == "DESCEND_PLACE" and after.phase == "RELEASE" and not packet[0]:
            # Mark the original *empty* H1 transition. No shift of its retract timer.
            bottom = parcel_bottom(row[32], row[48:52])
            start = t if self._wait_start is None else self._wait_start
            until = min(4200, t + 6, start + 18)
            risk = cue(*self.recent, bottom)
            enabled = bool(risk and row[36] == 3 and self.choices[-1]["ready"] and until > t + 1)
            meta = dict(
                event=t,
                images=self.recent,
                bottom=bottom,
                start=start,
                until=until,
                dual=row[36] == 3,
                risk=risk,
                enabled=enabled,
            )
            self.choices[-1]["opening"] = meta
            if enabled:
                self.armed = meta
                self.seen = 0
            return base
        if (
            before.phase != "RELEASE"
            or packet[0] != 3
            or packet[7] < 0.035
            or before.phase_cmd_sent
        ):
            return base
        state = self.armed
        active = bool(
            state is not None
            and t < state["until"]
            and self.seen < 2
            and standing(row)
            and not row[7]
            and 0 <= row[1] - row[2] <= 0.025
            and row[36] == 3
        )
        self._pair(
            t,
            source,
            "OPEN",
            "WAIT_OPEN" if active else "OPEN",
            placement=self._placement,
            epoch=int(row[5]),
            version=self._version,
            base_packet=list(packet),
            actual_packet=list(IDLE if active else packet),
            visible=dict(trigger=state, new_sources=self.seen if state else None),
        )
        if not active:
            self.armed = None
            return base
        # The rejected speculative grip does not consume an ID. On the next
        # opportunity H1 runs again, including all its original terminal gates.
        m = deepcopy(before)
        m.stale_wait_ticks = 0
        return m, IDLE, self._waits + 1, "R38_WAIT_OPEN"
