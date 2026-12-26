"""Link the original local simulation libraries in a fresh directory. No controller build."""

import hashlib
import json
import shlex
import subprocess
import sys
from pathlib import Path


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(ws, out, units):
    y = Path(__file__).resolve().parent
    z = ws / "build/go2_x5_ocs2/CMakeFiles/go2_x5_ocs2_node.dir"
    d = ws / "build/mujoco"
    a = d / "CMakeFiles/rl_sim_mujoco.dir"
    out.mkdir(parents=True, exist_ok=True)

    def flags(folder):
        return [
            v
            for r in (folder / "flags.make").read_text().splitlines()
            if r.startswith("CXX_")
            for v in shlex.split(r.split(" = ", 1)[1])
        ]

    def libs(folder):
        args = shlex.split((folder / "link.txt").read_text())
        return [
            str(d / v) if v.startswith("lib") and v.endswith(".a") else v
            for v in args[args.index("-o") + 2 :]
        ]

    for k, folder in [("solver", z), ("plant", a)]:
        if k in units:
            cmd = [
                "/usr/bin/c++",
                *flags(folder),
                "-O1",
                "-c",
                str(y / (k + ".cpp")),
                "-o",
                k + ".o",
            ]
            (out / (k + ".build.json")).write_text(json.dumps(cmd))
            subprocess.run(cmd, cwd=out, check=True)
    if "link" not in units:
        return
    args = [
        "/usr/bin/c++",
        "-Wl,--disable-new-dtags",
        "-o",
        "testbed",
        "plant.o",
        "solver.o",
        str(z / "src/WbcBridgeCore.cpp.o"),
        "-Wl,--start-group",
        *libs(z),
        *libs(a),
        "-Wl,--end-group",
    ]
    (out / "link.json").write_text(json.dumps(args))
    subprocess.run(args, cwd=out, check=True)
    paths = [Path(k) for k in args if k.startswith("/") and Path(k).is_file()]
    paths += [
        out / "testbed",
        *y.glob("*.cpp"),
        Path(__file__),
        a / "flags.make",
        z / "flags.make",
        a / "link.txt",
        z / "link.txt",
    ]
    (out / "sha.json").write_text(json.dumps({str(p): sha(p) for p in paths}, indent=2))


if __name__ == "__main__":
    build(
        Path(sys.argv[1]).resolve(),
        Path(sys.argv[2]).resolve(),
        sys.argv[3:] or ["solver", "plant", "link"],
    )
