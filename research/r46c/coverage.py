"""Public reconstruction of S0/S1 touches. These are NOT counterfactual outcomes."""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

from .archives import require, save


def counts(rows, method):
    c = Counter(r[method] for r in rows)
    selected = [r for r in rows if r[method] == "soft_start" and r["nonzero"] == "1"]
    other = [r for r in rows if r[method] == "unchanged" and r["nonzero"] == "1"]

    def hits(group):
        return dict(
            midgap=sum(r["outcome"] == "midgap" for r in group),
            at42=sum(r["outcome"] in {"J", "delivered_no_J"} for r in group),
            J=sum(r["outcome"] == "J" for r in group),
        )

    return dict(
        n=len(rows),
        outside=c["outside"],
        unknown=c["unknown"],
        soft=c["soft_start"],
        unchanged=c["unchanged"],
        differs_V=len(selected),
        **{"selected_" + k: v for k, v in hits(selected).items()},
        differs_F=len(other),
        **{"other_" + k: v for k, v in hits(other).items()},
    )


def summary(rows):
    ids = set()
    groups = defaultdict(list)
    for row in rows:
        key = row["cohort"], row["order"]
        require(key not in ids and row["arm"] == "V", "duplicate or wrong baseline")
        ids.add(key)
        for strata in [("all", "all"), (row["delay"], row["relative"])]:
            groups[(row["cohort"], row["template"], *strata)].append(row)
    return [
        dict(cohort=c, template=f, delay=d, relative=p, method=m, **counts(group, m))
        for (c, f, d, p), group in sorted(groups.items())
        for m in ("vote", "s1")
    ]


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("votes", type=Path)
    p.add_argument("output", type=Path)
    a = p.parse_args()
    with a.votes.open() as f:
        save(a.output, summary(list(csv.DictReader(f))))
