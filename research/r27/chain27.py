"""A common set of world goals, early return to origin, both Z directions. No recovery."""

import sys

from run27 import run, spec

C = [0.00031, 0.00006, 0.0]


def chains():
    path = [4, 1, 0, 3, 0, -2, 2, -1, 2, 0]
    jobs = []
    for n in (3, 5, 10):
        for suffix, ph, sh in [("c", 0, 22), ("d", 2, -20)]:
            s = spec(f"K{n:02d}{suffix}", path[:n], 0, 2, ph, sh)
            s["correction"] = C
            jobs.append(s)
    for name, first, law in [("raw", 0, 0), ("fixed", 2, 1), ("fresh", 2, 2)]:
        for suffix, ph, sh in [("c", 0, 22), ("d", 2, -20)]:
            jobs.append(spec(name + suffix, path[:5], 0, law, ph, sh, first=first))
    return jobs


if __name__ == "__main__":
    run(chains(), "chains", sys.argv[1:])
