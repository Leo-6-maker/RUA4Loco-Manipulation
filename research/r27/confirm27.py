"""Frozen calibration, unseen phase/shift combinations, paired recovery vs. one direct step."""

import sys

from agents27 import job, stage
from chain27 import C
from run27 import run, spec

PHASES = [("e", 1, -32), ("f", 3, 36)]


def plans(group):
    result = []
    for suffix, phase, shift in PHASES:
        if group == "extend":
            for label, path, wait in [
                ("K10", [4, 1, 0, 3, 0, -2, 2, -1, 2, 0], 0),
                ("Half", [5, 2], 50),
            ]:
                t = spec(label + suffix, path, wait, 2, phase, shift)
                t["correction"] = C
                result.append(t)
        elif group == "replan":
            for arm in ("short", "via", "direct") if suffix == "e" else ("short", "direct", "via"):
                t = job(
                    "M_" + arm + suffix,
                    "compare" if arm == "direct" else "adaptive",
                    phase=phase,
                    shift=shift,
                )
                t["at"][1] = 560 if arm == "short" else 1360
                t["duration"] = t["at"][1] + 780
                result.append(t)
        else:
            raise ValueError(group)
    return result


if __name__ == "__main__":
    label = sys.argv[1]
    stage("agents")
    run(plans(label), label, sys.argv[2:], "rig" if label == "extend" else "agents")
