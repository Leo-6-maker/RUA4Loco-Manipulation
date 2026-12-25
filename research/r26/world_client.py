"""One fixed world goal for two lifecycle routes. Only the isolated bench consumes it."""

import base_client as base
import numpy as np
from physical_handoff import Observation, Release, advise
from settle import facts


class World(base.Client):
    def act(self, k, x, mode, arm):
        if k < 0:
            return super().act(k, x, mode, arm)
        if self.dead:
            return 0, base.zero
        same = self.s["method"] == "same"
        if k == 1:
            self.goal = self.last + np.array(self.s["delta"])
            self.log(
                k,
                "request",
                goal=self.goal.tolist(),
                before=self.last.tolist(),
                route=self.s["method"],
            )
            self.prior_complete = bool(
                len(self.last_prior) >= 101
                and max(np.linalg.norm(y - self.prior_goal) for y in self.last_prior[-101:]) <= 0.5
            )
            self.done_at = None
        assert self.prior_complete and mode == (2 if same else 3)
        if same and k != 10:
            return 0, base.zero
        if not same:
            self.t.append(k / 100)
            self.x.append(x)
            self.q.append(arm)
            m = facts(self.t, self.x, self.q)
            if m is None or not m["measured"]:
                self.done_at = None
                return 0, base.zero
            if self.done_at is None:
                self.done_at = k * 0.01
                self.log(k, "stable", measured=m)
                return 0, base.zero
        # Synchronous copy has no other producer or in-flight calls. The previous skill
        # has ended. The server independently enforces its timing and support guards.
        key = self.s["generation"]
        proof = Release(
            key,
            "normal" if same else "cancel",
            True,
            True,
            True,
            True,
            completed=self.prior_complete,
            continuity_allowed=same,
            hold_confirmed=not same,
            settled=not same,
            settled_at=self.done_at,
        )
        obs = Observation(key, k * 0.01, tuple(x / 1000), True)
        answer = advise(
            proof,
            obs,
            now=k * 0.01,
            max_age=0.1,
            deadline=2.0,
            frame="world",
            value_m=tuple(self.goal / 1000),
            reach_m=0.005,
        )
        self.log(
            k,
            "decision",
            result=answer.disposition,
            x=x.tolist(),
            goal=self.goal.tolist(),
            epoch=key,
        )
        if answer.disposition == "REPLAN":
            self.dead = True
            return 0, base.zero
        assert answer.disposition == "CHECK_PROVIDER" and same
        u = base.local(np.array(answer.step_m) * 1000)
        self.log(k, "send", goal=self.goal.tolist(), x=x.tolist(), u=u.tolist(), same_session=True)
        return 1, u


if __name__ == "__main__":
    base.Client = World
    base.main()
