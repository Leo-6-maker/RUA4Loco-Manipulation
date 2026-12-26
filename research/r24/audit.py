"""Verify actual pair prefixes and report task versus execution outcomes separately."""

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
from score import eq, lines, load, mm, read


def audit(o):
    rows = lines(o / "islands.jsonl")
    names = [r["case"] for r in rows]
    assert len(set(names)) == len(rows)
    results = {x["name"]: x for x in read(o / "scores.json")}
    assert set(results) == {r["case"] for r in rows if r["completed"]}
    assert all(r["post"] == {"released_after_check": 3, "processes": []} for r in rows)
    for p in ["z", "axis", "loop", "adaptive", "timing", "handoffs"]:
        for k, s in read(o / (p + ".json")).items():
            assert k in names and s == read(o / k / "scenario.json")
    assert sum(x["absolute_pass"] for x in results.values()) == 0
    paired = defaultdict(list)
    gaps = []
    for n, r in results.items():
        assert r.get("gate_mismatch", 0) == 0
        if n[0] in "ZGLC":
            paired["_".join(n.split("_")[:2])].append(n)
        if n[0] == "C":
            a, b = load(o / n)
            b = b[b[:, 2] > 0]
            srv = a[b[1500:1701, 0].astype(int), 91:94]
            assert max(mm((srv - a[int(b[1000, 0]), 91:94]) * 1000 - [0, 0, 5])) <= 0.5
            assert r["gate"] <= 0.5
            if r.get("cut"):
                assert r["retired"] >= r["cut"] + 100 and r["new"] >= r["retired"]
            if r.get("new") is not None:
                assert r["cancel"] is not None
                if r["method"] in ("XD", "XG", "XS", "maintain"):
                    assert r["retired"] <= r["new"]
            if r.get("case") == "legal":
                assert r["old"] == 350 and not r["veto"] and not r["cut"]
        if n.startswith("P"):
            records = read(o / n / "scenario.json")
            if records.get("moves") and len(records["moves"]) == 2:
                h = n.split("_")[0] + "_hold_" + n.split("_")[-1]
                if h not in results:
                    h += "_v2"
                hold = results[h]
                gaps.append(
                    dict(
                        name=n,
                        relative_z=r["reached"][2],
                        hold_z=hold["reached"][2],
                        difference_z=r["reached"][2] - hold["reached"][2],
                        rms=r["rms"],
                        age=r["max_age"],
                    )
                )
    matches = {}
    for key, block in paired.items():
        n = block[0]
        sc = read(o / n / "scenario.json")
        step = (2300 + sc["shift"]) * 5 // 2 + 1750
        a, _ = load(o / n)
        for k in block[1:]:
            b, _ = load(o / k)
            eq(a[:step, :], b[:step, :])
        matches[key] = [step, block]
    timing = {}
    for n, r in results.items():
        if n.startswith("C"):
            p = np.load(o / n / "paths.npz")["p"]
            ix = (r["new"] if r["new"] is not None else r["old"]) + 350
            last = max(mm(p[(ix - 100) * 5 : ix * 5 + 1] - r["goal"]))
            timing[n] = [float(last), r["window"]]
    stats = dict(
        attempts=len(rows),
        complete=len(results),
        failures=[n for n in names if n not in results],
        steps=sum(r["steps"] for r in results.values()),
        installations=sum(r["installations"] for r in results.values()),
        prefixes=matches,
        gaps=gaps,
        initial_and_full=timing,
    )
    (o / "paired.json").write_text(json.dumps(stats, indent=2))
    print(stats["attempts"], stats["complete"], stats["failures"], stats["steps"], len(matches))


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
