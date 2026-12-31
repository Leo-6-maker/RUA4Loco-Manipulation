"""First XR+40 cross-run differences, separately from within-run vetoes."""

import csv
import struct
from pathlib import Path

from ..b2.intake import ORIGIN, ROOT, digest, load, require
from .clocks import SEALS, emit

RAW = Path.home() / "rua-experiments/r35b/b3-ce7f2a28-run"


def pair(index, seals):
    key = f"b3_xr_40_{index}"
    dirs = [RAW / f"{key}_R{i}" for i in (0, 1)]
    out = dict(pair_id=key)
    for i, d in enumerate(dirs):
        manifest = d / "hashes.json"
        require(not d.is_symlink() and digest(manifest) == seals[d.name], "foreign run")
        h = load(manifest)
        for name in ("decisions.csv", "events.csv", "gate_evidence.json", "states.bin"):
            require(digest(d / name) == h[name], "changed " + name)
        gates = load(d / "gate_evidence.json")["checks"].values()
        first = min(
            (g for g in gates if g["op"] == 1 and g["r0"] != g["r1"]), key=lambda g: g["gate_ns"]
        )
        out[f"vote_proposal_R{i}"] = first["proposal_tick"]
        out[f"vote_snapshot_R{i}"] = first["latest_tick"]

    for label, name, keys in (
        ("decision", "decisions.csv", ("tick", "phase")),
        ("rx", "events.csv", ("tick", "event", "id")),
    ):
        with (dirs[0] / name).open() as a, (dirs[1] / name).open() as b:
            for n, rows in enumerate(zip(csv.DictReader(a), csv.DictReader(b), strict=False), 1):
                if any(rows[0][k] != rows[1][k] for k in keys):
                    out[label + "_ordinal"] = n
                    for i, row in enumerate(rows):
                        for k in keys:
                            out[f"{label}_{k}_R{i}"] = row[k]
                    break
            else:
                raise ValueError("no first discrepancy")
    with (dirs[0] / "states.bin").open("rb") as a, (dirs[1] / "states.bin").open("rb") as b:
        for f in (a, b):
            f.seek(ORIGIN * 512)
        for j in range(ORIGIN, 9000):
            r, s = [struct.unpack("<64d", f.read(512)) for f in (a, b)]
            require(r[0] == s[0] == j, "state index")
            delta = max(abs(r[k] - s[k]) for k in (15, 16, 17))
            if delta > 1e-6:
                out.update(tcp_step=j, tcp_ms=2 * (j - ORIGIN), max_abs_axis_um=delta * 1e6)
                return out
    raise ValueError("no TCP crossing")


if __name__ == "__main__":
    seal = RAW / "matrix_seal.json"
    ledger = RAW / "runs.json"
    require(digest(seal) == SEALS["B3"] and digest(ledger) == load(seal)[ledger.name], "batch")
    seals = {c["run_id"]: c["seal"] for c in load(ledger)}
    emit(ROOT / "reports/r35b/b4/clocks", "early.csv", [pair(i, seals) for i in (1, 2, 3)])
