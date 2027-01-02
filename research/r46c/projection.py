"""Apply S1 strictly to the S0-validated proprioceptive prefix, never to truth."""

import argparse
import csv
from pathlib import Path
from struct import Struct

from .archives import cases, digest, load, pause_if_busy, require, save
from .reach import reach
from .visible import comparison

FEED = Struct("<52dQ")


def project(d, validated):
    if validated["vote"] not in ("unchanged", "soft_start"):
        return dict(reach_mm=None, s1=validated["vote"])
    require(
        digest(d / "hashes.json") == validated["seal"]
        and digest(d / "feed.bin") == load(d / "hashes.json")["feed.bin"],
        "source changed",
    )
    t = int(validated["proposal"])
    # VisionStream copies indices 0,8,15 unchanged. All other values masked off.
    rows = []
    with (d / "feed.bin").open("rb") as f:
        while len(rows) < 6:
            sample = FEED.unpack(f.read(FEED.size))
            if sample[0] < t - 5:
                continue
            require(sample[0] == t - 5 + len(rows), "noncontiguous")
            masked = [None] * 52
            masked[8], masked[15] = sample[8], sample[15]
            rows.append(masked)
    size, vote = reach(rows)
    return dict(reach_mm=round(1000 * size, 5), s1=vote)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("source", nargs="+", type=Path)
    a = p.parse_args()
    active = {
        (k["cohort"], k["order"]): (k, d) for k, d, r, _ in cases(a.root, "all") if r["arm"] == "V"
    }
    active.update({(k["cohort"], k["order"]): (k, d) for k, d, r, _ in comparison(a.root)})
    ans = []
    for source in a.source:
        with source.open() as f:
            for r in csv.DictReader(f):
                k, d = active.pop((r["cohort"], r["order"]))
                require(all(r[field] == v for field, v in k.items()), "wrong assignment")
                pause_if_busy()
                ans.append(dict(**r, **project(d, r)))
    save(a.output, ans)


if __name__ == "__main__":
    main()
