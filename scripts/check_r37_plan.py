"""Read-only R37 contract checks. This module cannot grant or start a simulation."""

import csv
import hashlib
import io
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PERMIT = "f79de6d2432626c647512e487908ac034a759121ff3f6e072e2b7b736d462244"
OLD = "41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a"
FAMILIES = ("F1", "F2", "F3", "F4", "F6", "SL")


def require(condition, label):
    if not condition:
        raise ValueError(label)


def checked(path, expected):
    raw = path.read_bytes()
    require(not path.is_symlink() and hashlib.sha256(raw).hexdigest() == expected, path.name)
    return raw.decode("utf-8")


def table(path, sha):
    return list(csv.DictReader(io.StringIO(checked(path, sha))))


def verify(base=ROOT):
    config = json.loads(checked(base / "reports/audit_r37/CONDITIONAL.json", PERMIT))
    previous = base / "reports/audit_r36/PILOT32.csv"
    if not previous.exists():
        previous = base / "reports/r36b/inputs/PILOT32.csv"
    old = table(previous, OLD)
    used = {(int(b["phase"]), int(b["shift"])) for b in old}
    seeds = {int(b["vision_seed"]) for b in old}
    arms = config["scope"]["arms"]
    result = {}
    for spec in config["phases"]:
        stage = spec["stage"]
        rows = table(base / spec["path"], spec["sha256"])
        require(len(rows) == spec["blocks"] == spec["cells"] // 4, "size")
        balance = Counter()
        for i, b in enumerate(rows, 1):
            key = f"{stage}{i:02d}"
            family, ms = b["template"], int(b["xr_added_ms"])
            require(b["block_id"] == key and b["physical_authorized"] == "0", "assignment")
            require(family in FAMILIES and ms in (0, 40), "scenario")
            tier = "standard" if family in ("F1", "F2") else "challenge"
            require(b["stratum"] == tier, "tier")
            phase, shift = int(b["phase"]), int(b["shift"])
            require(phase in range(4) and shift in range(-40, 41, 2), "phase")
            digest = hashlib.sha256(f"rua-r37-20261229/{key}".encode()).hexdigest()
            seed = int(digest[:8], 16) & 0x7FFFFFFF
            require(seed == int(b["vision_seed"]) and seed not in seeds, "seed")
            require((phase, shift) not in used, "phase reuse")
            seeds.add(seed)
            used.add((phase, shift))
            order = [b[f"arm_{j}"] for j in range(1, 5)]
            require(sorted(order) == arms, "arm")
            balance.update((ms, pos, arm) for pos, arm in enumerate(order))
        require(len(balance) == 32 and set(balance.values()) == {len(rows) // 8}, "balance")
        if stage == "V":
            counts = Counter((b["template"], int(b["xr_added_ms"])) for b in rows)
            require(len(counts) == 12 and set(counts.values()) == {2}, "coverage")
        result[stage] = rows
    return config, result


def required_seconds(stage, cell_seconds=75):
    """Minimum time until the hard plant deadline, including the dispatch buffer."""
    require(stage in ("D", "V") and type(cell_seconds) is int and cell_seconds >= 75, "budget")
    return (32 if stage == "D" else 96) * cell_seconds + 300


if __name__ == "__main__":
    permit, matrix = verify()
    for name, blocks in matrix.items():
        latest = permit["session"]["plant_exit_by_s"] - required_seconds(name)
        print(f"{name}: {len(blocks)} blocks, {4 * len(blocks)} cells, latest T+{latest}s at 75s")
    print("Design only. No runtime approval, consumption, simulation or resume.")
