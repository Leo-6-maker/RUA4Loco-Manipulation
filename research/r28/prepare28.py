"""R28 natural observation. Keep every release, clock, frame and stop check unchanged."""

import hashlib
import json
import os
import shutil
from pathlib import Path


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def main(o):
    g = Path(os.environ["G"])
    f = Path(os.environ["F"])
    b = Path(os.environ["B"])
    assert (f / "STOP").is_file() and (o / "r27_check.log").read_text() == "3978 SHA256SUMS\n"
    assert (
        sha(b.parent / "SHA256SUMS")
        == "0f7fa4e4e13bf138203933b47b319464e759c8a50ebe49487d052db0f3b1a428"
    )
    assert json.loads((b / "identity.json").read_text())["previous_seal"] == sha(
        f.parent / "SHA256SUMS"
    )
    assert json.loads((f / "identity.json").read_text())["previous_seal"] == sha(g / "SHA256SUMS")
    assert (f / "prior_replay.log").read_bytes().find(b"Identical") >= 0
    for name in ("prior_replay.log", "previous.log", "causes.json"):
        shutil.copyfile(f / name, o / name)
    path = o / "observer"
    path.mkdir()
    for p in (f / "observer").glob("*"):
        if p.is_file():
            shutil.copyfile(p, path / p.name)
    pin = json.loads((path / "pin.json").read_text())
    for k, v in pin.items():
        assert sha(path / k) == v
    s = path / "online25.py"
    assert s.read_text().count("SYS0-R26") == 1
    s.write_text(s.read_text().replace("SYS0-R26", "SYS0-R28"))
    pin[s.name] = sha(s)
    (path / "pin.json").write_text(json.dumps(pin, indent=2))


if __name__ == "__main__":
    main(Path(os.environ["O"]))
