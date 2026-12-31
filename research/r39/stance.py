"""One first-approach stance test, before creating a pending transaction."""

from copy import deepcopy

from research.r36b.g1.provider import sha
from research.r37.records import check
from research.r38.policy import Method
from research.r38.recovery import Recovery
from rua.harness.mobile import IDLE, standing

COMMON = "S30"


def select(req, arm):
    if arm in ("S0", "S30"):
        return Approach(req, arm)
    from .overlap import Monitor

    return Monitor(req, arm, COMMON)


def eligible(row):
    return (
        row[0] < 4200
        and row[4] == 2
        and not row[7]
        and not row[29]
        and 0 <= row[1] - row[2] <= 0.025
    )


def action(start, cap, epoch_ok, row):
    """One elapsed interval. Skip over t0+30 and the opportunity has expired."""
    t = int(row[0])
    if row[29]:
        return "protection"
    if row[4] != 2 or not epoch_ok:
        return "revoked"
    if t >= 4200:
        return "deadline"
    if row[1] - row[2] > 0.025:
        return "stale"
    if row[7]:
        return "busy"
    if t - start <= cap and standing(row):
        return "recompute"
    return "wait" if t - start < cap else "reject"


class Approach(Recovery):
    def __init__(self, request, arm, stance=None):
        super().__init__(request)
        posture = stance or arm
        check(posture in ("S0", "S30"), "unregistered stance")
        self.cap = 30 if posture == "S30" else 0
        self.method = arm
        self.allow_rec = arm in ("P01", "P11")
        self._binding["effect"].update(
            method=arm, stance=posture, pre_grasp=sha(__file__), allow_rec=self.allow_rec
        )
        self.examined = False
        self.since = None
        self.origin = None
        self.closed = False
        self.invalidated = False

    def ingest(self, frame, goal_version):
        sample = super().ingest(frame, goal_version)
        if self.since is not None and not self.closed and frame.row:
            if frame.row[4] != 2 or self.scope != self.origin:
                self.invalidated = True
        return sample

    def _decline(self, before, row, why):
        t = int(row[0])
        m = deepcopy(before)
        m.aborted = True
        m.abort_reason = "r39_pre_grasp_" + why
        m.claimed_success = False
        m.done_tick = t
        m._decide(t, "refusal", "stance_latched", reason=m.abort_reason)
        m._go("ABORTED", t)
        self.since = None
        self.closed = True
        return self._finish(m, row)

    def _finish(self, m, row):
        # A refusal is final. OP_RELEASE still needs the current stance and R1.
        if eligible(row) and standing(row) and not self.invalidated and self.origin == self.scope:
            m.cid += 1
            out = self._common.release_pkt(m.cid, int(row[5]), m.token)
            return m, out, 0, "R39_DECLINE_RELEASE"
        return m, IDLE, 0, "R39_DECLINE"

    def _choose(self, before, after, row, packet, source, age_ms):
        if self.allow_rec:
            base = super()._choose(before, after, row, packet, source, age_ms)
        else:
            base = Method._choose(self, before, after, row, packet, source, age_ms)
        if self.closed:
            if not before.aborted:
                # A write-gate withdrawal rolled back the not-yet-sent release.
                return self._decline(before, row, "expired")
            return self._finish(deepcopy(before), row)
        if before.phase != "PRE_GRASP" or before.sub_iters or self.examined:
            return base
        t = int(row[0])
        if self.since is None:
            if not (
                packet[0] == 1
                and eligible(row)
                and self._applied == self._version
                and not self._halted
                and not self._unresolved
                and not self._writing
                and sum(phase == "PRE_GRASP" for _, phase in before.trace) == 1
            ):
                return base
            self.origin = self.scope
            if standing(row):
                self.examined = True
                return base
            self.since = t
        why = action(self.since, self.cap, not self.invalidated and self.scope == self.origin, row)
        self.shadow.append(
            dict(
                kind="stance",
                tick=t,
                start=self.since,
                cap=self.cap,
                reason=why,
                source=source,
                cid_before=before.cid,
                candidate=list(packet),
                speed=row[43],
                stable=row[45],
                feet=row[28],
                walk_busy=row[38],
                yaw_rate=row[41],
                epoch=int(row[5]),
            )
        )
        if why == "recompute":
            self.since = None
            self.examined = True
            return base
        if why == "wait":
            return deepcopy(before), IDLE, 0, "R39_OBSERVE"
        return self._decline(before, row, why)
