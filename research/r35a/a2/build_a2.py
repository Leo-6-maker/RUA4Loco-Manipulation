"""Isolated Builder for Dedicated A2 Plant Binary (`~/rua-outputs/r35a/build_a2/testbed35a_a2`).

Reuses frozen R34 assets and G0-locked solver35a.cpp untouched; compiles `plant35a_a2.cpp` into
`~/rua-outputs/r35a/build_a2/` (never overwriting G0/G2 `build/testbed35a`).
MUST be invoked under the shared physical lock (`flock -n "$HOME/.cache/rua/r35-physics.lock"`).
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_DIR = R35A_DIR / "a2"
DEFAULT_OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))

if str(R35A_DIR / "testbed") not in sys.path:
    sys.path.insert(0, str(R35A_DIR / "testbed"))

from build35a import verify_readonly_r34_assets  # noqa: E402


def sha256_file(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _sanitize_key(k: str) -> str:
    if k.startswith("research/"):
        return k
    p = Path(k)
    if p.name == "policy.pt":
        return f"frozen:{p.parent.name}/{p.name}"
    return f"frozen:{p.name}"


def build_a2(ws: Path, out: Path) -> dict[str, object]:
    verified_ext = verify_readonly_r34_assets(ws)
    z = ws / "build/go2_x5_ocs2/CMakeFiles/go2_x5_ocs2_node.dir"
    d = ws / "build/mujoco"
    a = d / "CMakeFiles/rl_sim_mujoco.dir"
    out.mkdir(parents=True, exist_ok=True)

    def flags(folder: Path) -> list[str]:
        return [
            v
            for r in (folder / "flags.make").read_text(encoding="utf-8").splitlines()
            if r.startswith("CXX_")
            for v in shlex.split(r.split(" = ", 1)[1])
        ]

    def libs(folder: Path) -> list[str]:
        args = shlex.split((folder / "link.txt").read_text(encoding="utf-8"))
        return [
            str(d / v) if v.startswith("lib") and v.endswith(".a") else v
            for v in args[args.index("-o") + 2 :]
        ]

    src_solver = R35A_DIR / "testbed/solver35a.cpp"
    src_plant = A2_DIR / "plant35a_a2.cpp"

    for obj_name, src, folder in [
        ("solver35a.o", src_solver, z),
        ("plant35a_a2.o", src_plant, a),
    ]:
        cmd = [
            "/usr/bin/c++",
            *flags(folder),
            "-O2",
            "-c",
            str(src),
            "-o",
            obj_name,
        ]
        subprocess.run(cmd, cwd=out, check=True)

    link_args = [
        "/usr/bin/c++",
        "-Wl,--disable-new-dtags",
        "-o",
        "testbed35a_a2",
        "plant35a_a2.o",
        "solver35a.o",
        str(z / "src/WbcBridgeCore.cpp.o"),
        "-Wl,--start-group",
        *libs(z),
        *libs(a),
        "-Wl,--end-group",
    ]
    subprocess.run(link_args, cwd=out, check=True)

    bin_path = out / "testbed35a_a2"
    sanitized_assets = {_sanitize_key(k): v for k, v in sorted(verified_ext.items())}
    meta: dict[str, object] = {
        "binary_name": "testbed35a_a2",
        "binary_sha256": sha256_file(bin_path),
        "plant35a_a2_cpp_sha256": sha256_file(src_plant),
        "solver35a_cpp_sha256": sha256_file(src_solver),
        "frozen_assets_sha256": sanitized_assets,
    }
    (out / "build_a2_sha.json").write_bytes(
        (json.dumps(meta, indent=2, sort_keys=True) + "\n").encode("utf-8")
    )
    print(f"Built testbed35a_a2 cleanly into {out} | sha256={meta['binary_sha256']}")
    return meta


if __name__ == "__main__":
    ws = Path(os.environ.get("RUA_WBC_WS", str(Path.home() / "projects/wbc_mujoco_minimal")))
    out = DEFAULT_OUT_ROOT / "build_a2"
    build_a2(ws, out)
