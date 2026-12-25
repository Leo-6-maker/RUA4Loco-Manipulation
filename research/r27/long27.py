"""Diagnostic 10 s comparison. Two new start offsets locked after direct success on f."""

import sys

from agents27 import job, stage
from run27 import run


def cases():
    work = []
    for suffix, ph, sh in [("g", 0, 30), ("h", 2, -26)]:
        for arm in ["fixed", "direct", "via"] if suffix == "g" else ["via", "direct", "fixed"]:
            t = job(
                "L_" + arm + suffix, "adaptive" if arm == "via" else "compare", phase=ph, shift=sh
            )
            t["at"][1] = 1360
            t["duration"] = 2140
            if arm == "fixed":
                t["correction"] = [0, 0, 0]
            work.append(t)
    return work


if __name__ == "__main__":
    stage("agents")
    run(cases(), "long", sys.argv[1:], "agents")
