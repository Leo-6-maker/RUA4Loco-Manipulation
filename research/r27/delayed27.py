"""Two fresh physical trials with an independent ten-second planner wait."""

import shutil
import sys

from agents27 import job, stage
from run27 import OUT, Y, run


def cases():
    batch = []
    for kind in ("direct", "xr"):
        x = job("Sleep_" + kind, "adaptive", kind)
        x["at"][1] = 1390
        x["duration"] = 2170
        batch.append(x)
    return batch


if __name__ == "__main__":
    stage("xrdelay")
    root = OUT / "xrdelay"
    if not (root / "script_base.py").exists():
        shutil.copyfile(Y / "script27.py", root / "script_base.py")
    target = root / "script27.py"
    if target.read_bytes() == (Y / "script27.py").read_bytes():
        shutil.copyfile(Y / "pause27.py", target)
    assert target.read_bytes() == (Y / "pause27.py").read_bytes()
    run(cases(), "delay", sys.argv[1:], "xrdelay")
