"""Re-use local build settings and libraries, with a dedicated output path."""

import shlex
import subprocess
from pathlib import Path

from check_e005 import sha
from reach_backend import WS

from rua.evaluation.record import revision, run_dir, write_json

ROOT = Path("outputs/SYS0-R4")

if __name__ == "__main__":
    out = run_dir(ROOT, "predict-build").resolve()
    print(out, flush=True)
    b = WS / "build/ocs2_mobile_manipulator_ros"
    target = b / "CMakeFiles/mobile_manipulator_mpc_node.dir"
    flags = [
        v
        for s in (target / "flags.make").read_text().splitlines()
        if s.startswith("CXX_")
        for v in shlex.split(s.split(" = ", 1)[1])
    ]
    link = shlex.split((target / "link.txt").read_text())
    src = Path("scripts/native/grasp_predict.cpp").resolve()
    args = [
        link[0],
        *flags,
        "-O0",
        str(src),
        "-o",
        str(out / "node"),
        *link[link.index("-o") + 2 :],
    ]
    write_json(out / "build.json", dict(source=sha(src), args=args, revision=revision()))
    with (out / "compiler.log").open("x") as f:
        subprocess.run(args, cwd=b, stdout=f, stderr=subprocess.STDOUT, check=True, timeout=180)
    print(sha(out / "node"))
