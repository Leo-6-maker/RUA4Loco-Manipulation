"""One XR callback can wait for a *published* frame. No read from the plant log."""

import time
from pathlib import Path

from rua.backends.system0 import COMMAND

from ..b2.intake import digest, load, require

DESIGN = Path(__file__).with_name("B4_CONTACT_DESIGN.json")
DESIGN_SHA = "f9863b5e9f3e2fa6696604606be54efaa079392660401c3e61e1fd45432047a9"
GUARD_NS = 1_000_000
STALE_NS = 100_000_000
DESC = "DESCEND_GRASP"


def allocations():
    require(digest(DESIGN) == DESIGN_SHA, "B4 design")
    return [
        dict(
            c,
            run_id=f"b4_{c['order']:02}",
            pair_id=f"b4-{c['pair']}",
            transport="xr",
            task="F1",
            family="F1",
            obs_mode="oracle",
            layout="parallel",
            seed=0,
            async_rt=True,
            delay_ms=0,
        )
        for c in load(DESIGN)["cells"]
    ]


def ordinal(decisions, withdrawn):
    """Last proposal only. Reconstruct committed phase, counting even local vetoes."""
    active = False
    count = 0
    for i, (_, _, _, staged, p) in enumerate(decisions):
        if active and p[0] == 1:
            count += 1
            if i == len(decisions) - 1:
                return count
        if p[0] and int(p[1]) in withdrawn:
            continue
        if active and staged != DESC:
            break
        active = staged == DESC
    return None


class PhaseDispatch:
    """Loopback endpoint. Enter the unmodified one-shot writer even on a fence.

    Non-target callbacks have zero injected delay. No condition waits while
    holding the receiver mutex, no reissues or new ownership on a veto.
    """

    def __init__(self, session, cell):
        require(
            session.async_rt and session.delay_ms == 0 and session.scheduler == cell["scheduler"],
            "schedule",
        )
        self.s = session
        self.cell = cell
        self.trace = []

    def _wait(self, rec, epoch, raw):
        s = self.s
        trigger = rec["trigger_tick"]
        with s.cv:
            while True:
                frame, arrived = s.rows[-1]
                tick = int(frame[0])
                visible = s.visibility_ns[-1]
                now = time.monotonic_ns()
                stale = arrived + STALE_NS
                if (
                    s._revoked
                    or s._interrupt.is_set()
                    or s.peer_eof
                    or s.terminal
                    or frame[29]
                    or frame[5] != epoch
                    or tick >= 4200
                    or now >= stale
                ):
                    status = "interrupted"
                elif tick > trigger:
                    status = "late"
                elif tick == trigger and now >= visible + GUARD_NS:
                    status = "released"
                else:
                    due = visible + GUARD_NS if tick == trigger else stale
                    s.cv.wait((min(due, stale) - now) / 1e9)
                    continue
                rec.update(
                    status=status, release_tick=tick, release_visible_ns=visible, release_ns=now
                )
                if status == "interrupted":
                    # Re-enter the original zero-delay writer under the same
                    # Condition RLock. A late frame cannot erase the stall.
                    return s.dispatch_callback(raw)
                break
        return s.dispatch_callback(raw)

    def __call__(self, raw):
        s = self.s
        op, cid, epoch = map(int, COMMAND.unpack(raw)[:3])
        t, _, _, _, p = s.decisions[-1]
        require(raw == s._pending and (op, cid, epoch) == tuple(p[:3]), "dispatch mismatch")
        n = ordinal(s.decisions, s.withdrawn) if op == 1 else None
        if n == self.cell["arm_ordinal"]:
            require(not self.trace, "repeated target")
            rec = dict(
                cid=cid,
                ordinal=n,
                proposal_tick=t,
                enter_ns=time.monotonic_ns(),
                trigger_tick=t + self.cell["rx_target_minus_proposal_ticks"] - 1,
            )
            self.trace.append(rec)
            return self._wait(rec, epoch, raw)
        return s.dispatch_callback(raw)
