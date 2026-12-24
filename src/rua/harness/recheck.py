"""Revalidate a prepared test-only reference, never relabel a past snapshot."""

from dataclasses import dataclass

from .continuous import barrier


@dataclass(frozen=True)
class Review:
    epoch: str
    geometry: bytes
    until: int
    window: tuple[float, ...]

    def resolve(self, now, epoch, geometry, current_window, *, healthy, cancelled, pending):
        if healthy is not True:
            return "PROTECT"
        if cancelled is not False or self.epoch != epoch:
            return "RETIRED"
        if type(now) is not int or now >= self.until:
            return "TIMEOUT"
        if pending is not False or not self.geometry or self.geometry != geometry:
            return "REOBSERVE"
        if any(not w or barrier(w[0], w, 0.01) for w in (self.window, current_window)):
            return "GEOMETRY"
        return "TEST_ONLY"


@dataclass(frozen=True)
class Release:
    """Evidence required from the test endpoint for the requested successor."""

    request: str
    retired: bool | None
    pending: bool | None
    effect: bool | None
    selection_required: bool = False
    previous_unselected: bool | None = None
    protected: bool | None = None

    def decide(self, previous, *, locally_closed, enabled, scope):
        from .revocation import judges

        if scope not in ("fixture", "frozen_target"):
            return "OUT_OF_SCOPE"
        if self.protected is not False:
            return "PROTECT"
        if not previous or previous != self.request or self.retired is not True:
            return "OWNER_UNCONFIRMED"
        if self.pending is not False:
            return "PENDING"
        if self.selection_required is not False and self.previous_unselected is not True:
            return "SELECTION_UNRESOLVED"
        if not judges(True, enabled, locally_closed, True, self.effect, self.protected)[-1]:
            return "EFFECT_UNCONFIRMED"
        return "TEST_ONLY"
