"""Independent, serialized simulation islands. No ROS, no physical interface."""

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from matrix28 import invoke, spec
from paired import obj

here = Path(__file__).parent
root = Path(os.environ["O"])
design = obj(here / "design.json")
base = Path(os.environ["P28"]) / "lab"
lab = root / "fork"


def setup():
    lab.mkdir()
    for f, h in obj(base / "build/sha.json").items():
        assert hashlib.sha256(Path(f).read_bytes()).hexdigest() == h
    for f in (
        "agent.py",
        "build.py",
        "launch.py",
        "cal.json",
        "intents.hpp",
        "async_driver.hpp",
        "solver.cpp",
    ):
        shutil.copyfile(base / f, lab / f)
    s = (base / "plant.cpp").read_text()
    assert s.count("if(n==1002)") == 1
    s = s.replace("if(n==1002)", 'if(n==std::stoi(std::getenv("BRAKE")))')
    (lab / "plant.cpp").write_text(s)
    (lab / "build").mkdir()
    shutil.copyfile(base / "build/solver.o", lab / "build/solver.o")
    subprocess.run(
        [sys.executable, lab / "build.py", os.environ["W"], lab / "build", "plant", "link"],
        check=True,
    )


def cases(key):
    def one(label, p, shift, brake=1002):
        return dict(spec(dict(N=0, I=7, P=14)[label], 14, p, shift), brake=brake)

    if key == "forks":
        z = {f"{x}{p}": one(x, p, s) for p, s, order in design["static"] for x in order}
        p, s, order = design["repeat"]
        z.update({f"{x}{p}r": one(x, p, s) for x in order})
        return z
    assert key == "tails"
    return {f"T{j}": one("P", 0, -32, j) for j in design["aborts"]}


if __name__ == "__main__":
    for label in sys.argv[1:]:
        if label == "build":
            setup()
        else:
            invoke(lab, label, cases(label), [])
