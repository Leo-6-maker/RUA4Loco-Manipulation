"""Design and paired readout only. No seeds, executable allocations, or execution entry."""

import argparse
import csv
from collections import Counter
from math import comb
from pathlib import Path
from random import Random

from .archives import require, save


def design():
    rows = []
    for rep in range(3):
        for i in range(8):
            j = (3 * i + rep) % 8
            delay, phase = 40 * (j // 4), j % 4
            base = "VFS" if (phase + delay // 40) % 2 == 0 else "VSF"
            offset = (rep + phase) % 3
            seq = base[offset:] + base[:offset]
            for position, arm in enumerate(seq, 1):
                rows.append(
                    dict(
                        block=f"DRAFT{len(rows) // 3 + 1:02d}",
                        delay=delay,
                        relative=phase,
                        position=position,
                        arm=arm,
                    )
                )
    return rows


def exact(wins, losses):
    n = wins + losses
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(wins, losses) + 1)) / 2**n)


def contrast(groups, left, right, endpoint, stopped):
    by = {}
    lo = hi = 0
    counts = Counter()
    for (delay, phase, _), arms in groups.items():
        a, b = arms[left][endpoint], arms[right][endpoint]
        lo += (0 if a == "NA" else int(a)) - (1 if b == "NA" else int(b))
        hi += (1 if a == "NA" else int(a)) - (0 if b == "NA" else int(b))
        if "NA" in (a, b):
            continue
        d = int(a) - int(b)
        by.setdefault((delay, phase), []).append(d)
        counts[d] += 1
    n = counts.total()
    out = dict(
        comparison=left + "-" + right,
        endpoint=endpoint,
        allocated=len(groups),
        known=n,
        wins=counts[1],
        ties=counts[0],
        losses=counts[-1],
        known_pp=100 * (counts[1] - counts[-1]) / n if n else None,
        lower_pp=100 * lo / len(groups),
        upper_pp=100 * hi / len(groups),
        exact_two_sided=None,
        bootstrap_low_pp=None,
        bootstrap_high_pp=None,
    )
    if not stopped and n == len(groups):
        out["exact_two_sided"] = exact(counts[1], counts[-1])
        rng = Random(4603)
        draws = sorted(
            100 * sum(rng.choice(v) for v in by.values() for _ in v) / n for _ in range(20000)
        )
        out.update(bootstrap_low_pp=draws[499], bootstrap_high_pp=draws[19499])
    return out


def paired(rows, stopped):
    plan = design()
    require(len(rows) == len(plan), "keep unstarted allocations")
    groups = {}
    for actual, item in zip(rows, plan, strict=True):
        require(all(str(actual[k]) == str(v) for k, v in item.items()), "changed allocation")
        require(all(actual[k] in {"0", "1", "NA"} for k in ("at42", "J")), "endpoint")
        require(actual["J"] != "1" or actual["at42"] == "1", "invalid J")
        groups.setdefault((item["delay"], item["relative"], item["block"]), {})[item["arm"]] = (
            actual
        )
    return [
        contrast(groups, a, b, m, stopped) for m in ("at42", "J") for a, b in ("SV", "SF", "FV")
    ]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--closed-ledger", type=Path)
    p.add_argument("--stopped", action="store_true")
    a = p.parse_args()
    if a.closed_ledger:
        with a.closed_ledger.open() as f:
            save(a.output, paired(list(csv.DictReader(f)), a.stopped))
    else:
        save(a.output, design())
