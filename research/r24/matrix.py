"""Precommit paired blocks, preserving rejects."""

import json
import sys
from pathlib import Path

from launch import run


def matrix(group):
    for i, (prep, ph, shift) in enumerate(
        [([0, 0, -4], 1, 20), ([0, 0, 4], 3, -18), ([-1, 0, 0], 2, 32), ([0, 1, 0], 0, -28)]
    ):
        base = dict(kind="chain", phase=ph, shift=shift, prep=[prep])
        if group == "z":
            for name, s in [("up", 5), ("dn", -5)]:
                for m in ["fixed", "bias", "online"][:: 1 if i % 2 == 0 else -1]:
                    yield (
                        f"Z{i}_{name}_{m}",
                        dict(**base, moves=[[0, 0, s]] * 2, duration=1050, method=m),
                    )
        if group == "loop":
            for j, (a, b) in enumerate([([0, 0, 4], [1, 0, 0]), ([0, 0, -3], [0, 1, 0])]):
                moves = [a, b, [-x for x in a], [-x for x in b]]
                for m in ["fixed", "online"][:: 1 if i % 2 else -1]:
                    yield f"L{i}_{j}_{m}", dict(**base, moves=moves, duration=1750, method=m)
        if group == "axis":
            for name, d in [("side", [0.8, -0.5, 0]), ("slant", [-0.5, 0.7, 3.5])]:
                for m in ["direct", "cal"][:: 1 if i % 2 == 0 else -1]:
                    yield f"G{i}_{name}_{m}", dict(**base, moves=[d], duration=700, method=m)


def batch(o, group, rows):
    p = o / (group + ".json")
    if p.exists():
        assert json.loads(p.read_text()) == rows
    else:
        p.write_text(json.dumps(rows, indent=2))
    for name, s in rows.items():
        if (o / "pause").exists():
            break
        if (o / name).exists():
            record = [
                json.loads(x)
                for x in (o / "islands.jsonl").read_text().splitlines()
                if json.loads(x)["case"] == name
            ]
            assert len(record) == 1 and record[0]["completed"]
            continue
        run(o, name, s)


if __name__ == "__main__":
    for group in sys.argv[2:]:
        batch(Path(sys.argv[1]), group, dict(matrix(group)))
