"""Delayed packets and unresolved work at the replica receiver."""

import shutil
import sys

from agents27 import job, stage
from run27 import OUT, Y, run


def cases():
    return [job("Late_" + mode, mode) for mode in ("change", "same")]


if __name__ == "__main__":
    stage("study")
    root = OUT / "study"
    if not (root / "script_base.py").exists():
        shutil.copyfile(Y / "script27.py", root / "script_base.py")
    target = root / "script27.py"
    if target.read_bytes() == (Y / "script27.py").read_bytes():
        shutil.copyfile(Y / "probe27.py", target)
    assert target.read_bytes() == (Y / "probe27.py").read_bytes()
    run(cases(), "late", sys.argv[1:], "study")
