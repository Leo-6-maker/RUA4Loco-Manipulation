"""Paired deterministic timing blocks. Each case starts with a fresh model."""

import json
import sys
from pathlib import Path

from experiment import run

BLOCKS = [(0, 0), (1, -24), (2, 20), (3, 36)]
MAIN = {
    "H": (-1, 0),
    "M": (2, 0),
    "Zp": (2, 10),
    "Zn": (2, -10),
    "Xp": (0, 10),
    "Xn": (0, -10),
    "Yp": (1, 10),
    "Yn": (1, -10),
}


def grid():
    for j, (phase, shift) in enumerate(BLOCKS):
        for label, (axis, mm) in MAIN.items():
            yield [f"g{j}{label}", phase, axis, mm, shift]
    yield ["repeatZ", 0, 2, 10, 0]


if __name__ == "__main__":
    dest = Path(sys.argv[1]).resolve()
    with (dest / "grid.json").open("x") as file:
        json.dump(list(grid()), file)
    for cell in grid():
        run(dest, *cell)
