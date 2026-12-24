"""Follow-up. Learn only the previous measured segment's local offset, never its label."""

import sys
from pathlib import Path

import numpy as np
from agent import Chain, D, J, move_ee_relative, norm, zero
from transport import Consumer


def innovation(start, end, command):
    # Predicted affine constant during the next segment.
    bias = end - start - J @ command
    if not np.isfinite(bias).all() or norm(bias) > 1.5:
        raise ValueError("disturbance")
    return bias


class AdaptiveChain(Chain):
    def adjust(self, i, t, x, u):
        # Same first command at the task boundary, no preparation used for estimation.
        if i > self.n:
            estimate = innovation(self.last, x, self.last_u)
            u = u + np.linalg.solve(J, D - estimate)
            if not np.isfinite(u).all() or norm(u) > 10:
                raise ValueError("reference envelope")
            self.log(t, "adjusted", bias=estimate.tolist(), u=u.tolist())
        self.last = x.copy()
        self.last_u = u.copy()
        return u


class Maintenance(Consumer):
    """Explicit opt-in to one bounded correction of the still-authorized successor."""

    def act(self, t, x, r):
        a, u = super().act(t, x, r)
        if a == 1 and self.active == "new":
            self.entered = t
            self.u = u.copy()
        if (
            t == 790
            and not a
            and self.retired
            and self.revoked
            and not self.active
            and not self.mail
            and not self.queue
            and getattr(self, "entered", t) + 350 <= t
        ):
            d = self.origin + [0, 0, 6] - x
            if norm(d) <= 0.1:
                return 0, zero
            est = innovation(self.samples[self.entered], self.samples[self.entered + 350], self.u)
            try:
                u = move_ee_relative(d * 0.001, adjustment=np.linalg.solve(J, D - est))
            except ValueError as exc:
                self.log(t, "deny", packet="maintain", reason=str(exc))
                return 0, zero
            self.log(
                t,
                "consume",
                packet="maintain",
                d=d.tolist(),
                x=x.tolist(),
                u=u.tolist(),
                bias=est.tolist(),
            )
            self.busy = t + 350
            self.active = "maintain"
            return 1, u
        return a, u


def scenarios():
    from handoffs import rows
    from matrix import matrix

    for name, s in matrix("loop"):
        if s["method"] == "online":
            yield name.replace("online", "adaptive"), dict(**s, variant="adaptive")
    for name, s in rows():
        if s["method"] == "XS" and s["case"] in ("pre", "late"):
            yield name.replace("XS", "maintain"), dict(**s, variant="maintain")
    # Independent follow-up at a new phase/shift and cancel lag, both arms.
    for case in ["late", "pre"]:
        for variant in ["maintain", "XS"]:
            yield (
                f"C2_{case}_{variant}",
                dict(
                    kind="handoff",
                    case=case,
                    method="XS",
                    duration=1150,
                    variant=variant,
                    phase=2,
                    shift=-14,
                    lag=4,
                ),
            )


if __name__ == "__main__":
    from matrix import batch

    batch(Path(sys.argv[1]), "adaptive", dict(scenarios()))
