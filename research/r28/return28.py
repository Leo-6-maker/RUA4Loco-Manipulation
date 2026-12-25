"""Historical and fresh anchors always scored separately."""

import os
import sys
from pathlib import Path

from matrix28 import invoke, spec

tasks = {f"R{j}_{w}": spec(j, w, rounds=2) for w in (14, 28, 44) for j in (7, 14)}

if __name__ == "__main__":
    invoke(Path(os.environ["O"]) / "lab", "return", tasks, sys.argv[1:])
