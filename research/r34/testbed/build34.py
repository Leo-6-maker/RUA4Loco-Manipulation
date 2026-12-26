"""Compile and link testbed34 against frozen Go2-X5 MuJoCo + OCS2 + RL libraries."""

from __future__ import annotations

import hashlib
import json
import shlex
import subprocess
from pathlib import Path


def sha256(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def build(ws: Path, out: Path) -> None:
    src_dir = Path(__file__).resolve().parent
    z = ws / "build/go2_x5_ocs2/CMakeFiles/go2_x5_ocs2_node.dir"
    d = ws / "build/mujoco"
    a = d / "CMakeFiles/rl_sim_mujoco.dir"
    out.mkdir(parents=True, exist_ok=True)

    def flags(folder: Path) -> list[str]:
        return [
            v
            for r in (folder / "flags.make").read_text().splitlines()
            if r.startswith("CXX_")
            for v in shlex.split(r.split(" = ", 1)[1])
        ]

    def libs(folder: Path) -> list[str]:
        args = shlex.split((folder / "link.txt").read_text())
        return [
            str(d / v) if v.startswith("lib") and v.endswith(".a") else v
            for v in args[args.index("-o") + 2 :]
        ]

    for name, folder in [("solver34", z), ("plant34", a)]:
        cmd = [
            "/usr/bin/c++",
            *flags(folder),
            "-O2",
            "-c",
            str(src_dir / f"{name}.cpp"),
            "-o",
            f"{name}.o",
        ]
        subprocess.run(cmd, cwd=out, check=True)

    link_args = [
        "/usr/bin/c++",
        "-Wl,--disable-new-dtags",
        "-o",
        "testbed34",
        "plant34.o",
        "solver34.o",
        str(z / "src/WbcBridgeCore.cpp.o"),
        "-Wl,--start-group",
        *libs(z),
        *libs(a),
        "-Wl,--end-group",
    ]
    subprocess.run(link_args, cwd=out, check=True)

    bench = Path(
        "/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec"
    )
    task = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
    urdf = ws / "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
    policy = ws / "src/ctrl/rl_sar/policy/go2_x5/N1_s29_175632/policy.pt"
    base_yaml = ws / "src/ctrl/rl_sar/policy/go2_x5/base.yaml"

    tracked = [
        out / "testbed34",
        src_dir / "solver34.cpp",
        src_dir / "plant34.cpp",
        z / "src/WbcBridgeCore.cpp.o",
        bench / "go2_x5.xml",
        bench / "scene.xml",
        task,
        urdf,
        policy,
        base_yaml,
    ]
    manifest = {str(p): sha256(p) for p in tracked if p.is_file()}
    (out / "sha.json").write_text(json.dumps(manifest, indent=2))
    print("Built testbed34 cleanly. Tracked frozen runtime files:", len(manifest))


if __name__ == "__main__":
    ws = Path("/home/leon/projects/wbc_mujoco_minimal")
    out = Path("/home/leon/projects/rua-sys0-r34-decision/outputs/SYS0-R34/build")
    build(ws, out)
