"""Build an additional time-paced, graph-free copy and a 3.6 s matched synchronous comparator."""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def replace(src, old, new):
    assert src.count(old) == 1, old
    return src.replace(old, new)


def stage(o):
    y = Path(__file__).resolve().parent
    d = o / "paced"
    d.mkdir()
    for name in ("cal.json", "build.py", "async_driver.hpp", "solver.cpp"):
        shutil.copy(y / name, d / name)
    a = (y / "agent.py").read_text()
    (d / "agent.py").write_text(a.replace("350", "360"))
    src = (y / "plant.cpp").read_text()
    src = replace(src, "int main(", '#include "async_driver.hpp"\nint main(')
    src = replace(src, "int seq = 0", "Pipeline pipe(api);\n  int seq = 0")
    src = replace(
        src,
        "solve(api, data->time, s, install ? ref : nullptr, step, u);",
        "pipe.pump(drive-entry,data->time,s,install,ref,step,u);",
    )
    src = replace(src, "finish_solver(api);", "pipe.drain();\n  finish_solver(api);")
    (d / "plant.cpp").write_text(src)
    launcher = replace(
        (y / "launch.py").read_text(),
        'EXE=o / "build/testbed",',
        'EXE=o / ("paced/build/testbed" if spec["async"] else "build/testbed"),',
    )
    (d / "launch_paced.py").write_text(launcher)
    subprocess.run([sys.executable, d / "build.py", os.environ["W"], d / "build"], check=True)


if __name__ == "__main__":
    stage(Path(sys.argv[1]))
