"""No network or robot endpoint. Execute only the private simulation."""

import json
import os
import subprocess
from pathlib import Path

env = os.environ
s = json.loads(Path("scenario.json").read_text())
assert s["study"] in (0, 7, 14) and 0 <= s["axis"] <= 6 and s["window"] >= 10
assert not Path("/dev/input").exists() and 1 <= s["rounds"] <= 6
subprocess.run(
    [
        env["EXE"],
        env["SCENE"],
        env["TASK"],
        str(Path.cwd() / "cache"),
        env["URDF"],
        env["PH"],
        env["SHIFT"],
        env["DURATION"],
    ],
    env={**env, **{k.upper(): str(s[k]) for k in ["study", "window", "rounds", "axis", "dist"]}},
    check=True,
)
