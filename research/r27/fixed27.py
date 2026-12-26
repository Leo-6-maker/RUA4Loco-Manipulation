"""Fixed p0+5 -> p0+2. Holdout opposite phasing, frozen R23 coefficients."""

import sys

from run27 import run, spec


def allocation():
    jobs = []
    for w in [10, 0, 200, 50, 100, 500, 1000]:
        for suffix, phase, shift in [("a", 1, 8), ("b", 3, -14)]:
            stem = f"P{w:04d}{suffix}"
            jobs.append(spec(stem, wait=w, phase=phase, shift=shift))
            if w in (10, 200):
                jobs.append(spec(stem + "S", wait=w, phase=phase, shift=shift, silent=True))
        if w in (10, 200, 1000):
            jobs.append(spec(f"open{w:04d}", wait=w, law=1))
    for suffix, phase, shift in [("a", 1, 8), ("b", 3, -14)]:
        jobs.append(
            spec(
                "relative" + suffix,
                goals=(5, -3),
                wait=200,
                phase=phase,
                shift=shift,
                relative=True,
            )
        )
    return jobs


if __name__ == "__main__":
    run(allocation(), "primary", sys.argv[1:])
