"""Hold out two new entry phases for the continuous session, including drift controls."""

import os
import sys
from pathlib import Path

from campaign import batch
from paired import encode, obj
from session26 import score

if __name__ == "__main__":
    o = Path(os.environ["O"])
    d = o / "session"
    c = {}
    for k, v in obj(d / "design.json").items():
        name = "new_" + k
        c[name] = dict(
            v,
            generation=name,
            phase=3 if k.startswith("F") else 0,
            shift=-14 if k.startswith("F") else 30,
        )
    p = d / "confirmation.json"
    if not p.exists():
        p.write_text(encode(c))
    assert obj(p) == c
    batch(d, {k: c[k] for k in sys.argv[1:]} if sys.argv[1:] else c)
    score(o)
