"""One-shot deterministic generator for disjoint R42-B blocks.csv (zero overlap with all 285 historical seeds)."""

from __future__ import annotations

import csv
import hashlib
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = Path.home() / "rua-experiments"
SRC_BLOCKS = ROOT / "research/r42a/blocks.csv"
DST_BLOCKS = Path(__file__).resolve().parent / "blocks.csv"


def main() -> None:
    hist: set[int] = set()
    for lp in EXP.glob("*/ledger.csv"):
        with lp.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                if "vision_seed" in r and r["vision_seed"].isdigit():
                    hist.add(int(r["vision_seed"]))
    with SRC_BLOCKS.open(encoding="utf-8", newline="") as fh:
        orig = list(csv.DictReader(fh))
    for r in orig:
        hist.add(int(r["vision_seed"]))

    rng = random.Random(2026123042)
    used: set[int] = set()
    out: list[dict[str, str]] = []
    for r in orig:
        nr = dict(r)
        nr["block_id"] = r["block_id"].replace("R42A_", "R42B_")
        # R42B_S01 keeps C51 (Table B crash), R42B_S02 keeps A03 (WG v2),
        # R42B_S03 explicitly embeds C40 (Table A crash: SL 0ms, phase=1, shift=0, rel_rl=1)!
        if nr["block_id"] == "R42B_S03":
            nr["phase"] = "1"
            nr["shift"] = "0"
            nr["relative_rl_phase"] = "1"
            nr["xr_added_ms"] = "0"
        seed = rng.randrange(100_000_000, 2_000_000_000)
        while seed in hist or seed in used:
            seed = rng.randrange(100_000_000, 2_000_000_000)
        used.add(seed)
        nr["vision_seed"] = str(seed)
        out.append(nr)

    with DST_BLOCKS.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(out)

    sha = hashlib.sha256(DST_BLOCKS.read_bytes()).hexdigest()
    assert len(out) == 152
    assert len(used) == 152
    assert len(used & hist) == 0
    print(f"R42B_BLOCKS_OK: pairs={len(out)} hist_checked={len(hist)} overlap=0 sha256={sha}")


if __name__ == "__main__":
    main()
