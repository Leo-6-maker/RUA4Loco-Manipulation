"""Reuse the verified R25 standing-only observer. Change only the campaign identifiers."""

import hashlib
import json
import os
import shutil
from pathlib import Path


def digest(f):
    with f.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def setup(o, g):
    prior = g / "c06"
    assert (
        digest(g / "SHA256SUMS")
        == "b3e3dd48dfa7f3a11bcd7bab1f021cfaa09c585faf8975e1a81a2affffb4d020"
    )
    assert all((g / f"c{i:02d}" / "STOP").exists() for i in range(1, 7))
    folder = o / "observer"
    folder.mkdir()
    pin = json.loads((prior / "observer/pin.json").read_text())
    for name, sig in pin.items():
        src = prior / "observer" / name
        assert digest(src) == sig
        shutil.copyfile(src, folder / name)
    p = folder / "online25.py"
    s = p.read_text()
    assert s.count('("W1","W2")') == s.count("SYS0-R25.5") == 1
    p.write_text(s.replace('("W1","W2")', '("A1","A2","A3")').replace("SYS0-R25.5", "SYS0-R26"))
    pin[p.name] = digest(p)
    (folder / "pin.json").write_text(json.dumps(pin, indent=2))


if __name__ == "__main__":
    setup(Path(os.environ["O"]), Path(os.environ["G"]))
