"""Feedback recovery after a scored miss. Paired direct cases remain separate."""

import sys

from agents27 import job, stage
from run27 import run


def cases():
    work = []
    for x, ph, offset in [("a", 0, -12), ("b", 2, 16), ("c", 1, -28)]:
        task = job("R_" + x, "compare", phase=ph, shift=offset, law=1)
        task.update(recover=True, duration=task["duration"] + 400)
        work.append(task)
    return work


if __name__ == "__main__":
    stage("agents")
    run(cases(), "recovery", sys.argv[1:], "agents")
