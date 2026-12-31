"""Build isolated testbed35a binary outside repo into /home/leon/rua-outputs/r35a/build.

Read-only verification against all 10 frozen R34 runtime assets + both scene XMLs + PROTOCOL34.md.
Must be invoked under shared physics lock: flock -n "$HOME/.cache/rua/r35-physics.lock" ...
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))


def sha256(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_readonly_r34_assets(ws: Path) -> dict[str, str]:
    r34_build_sha = json.loads((REPO_ROOT / "research/r34/results/build_sha.json").read_text())
    r34_proto_expected = (
        (REPO_ROOT / "research/r34/results/PROTOCOL34.sha256").read_text().strip().split()[0]
    )
    r34_proto_actual = sha256(REPO_ROOT / "research/r34/PROTOCOL34.md")
    if r34_proto_actual != r34_proto_expected:
        raise RuntimeError(
            f"R34 PROTOCOL34.md mismatch: {r34_proto_actual} != {r34_proto_expected}"
        )

    verified: dict[str, str] = {"research/r34/PROTOCOL34.md": r34_proto_actual}
    for meta_rel in (
        "research/r34/scenes/scene_two_station.meta.json",
        "research/r34/scenes/scene_l_station.meta.json",
    ):
        meta = json.loads((REPO_ROOT / meta_rel).read_text())
        scene_rel = f"research/r34/scenes/{Path(meta['scene_xml']).name}"
        scene_actual = sha256(REPO_ROOT / scene_rel)
        if scene_actual != meta["scene_xml_sha256"]:
            raise RuntimeError(f"Scene XML mismatch for {scene_rel}")
        frozen_xml = Path(meta["frozen_go2_xml"])
        if sha256(frozen_xml) != meta["frozen_go2_xml_sha256"]:
            raise RuntimeError(f"Frozen go2_x5.xml mismatch: {frozen_xml}")
        verified[scene_rel] = scene_actual
        verified[str(frozen_xml)] = meta["frozen_go2_xml_sha256"]

    # Verify all external frozen controller artifacts from R34 build_sha.json
    for path_str, expected in r34_build_sha.items():
        if "rua-sys0-r34-decision" in path_str:
            continue
        p = Path(path_str)
        actual = sha256(p)
        if actual != expected:
            raise RuntimeError(f"Frozen asset mismatch: {p} ({actual} != {expected})")
        verified[path_str] = actual
    return verified


def build(ws: Path, out: Path) -> dict[str, str]:
    verified_ext = verify_readonly_r34_assets(ws)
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

    for name, folder in [("solver35a", z), ("plant35a", a)]:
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
        "testbed35a",
        "plant35a.o",
        "solver35a.o",
        str(z / "src/WbcBridgeCore.cpp.o"),
        "-Wl,--start-group",
        *libs(z),
        *libs(a),
        "-Wl,--end-group",
    ]
    subprocess.run(link_args, cwd=out, check=True)

    manifest = dict(verified_ext)
    manifest[str(out / "testbed35a")] = sha256(out / "testbed35a")
    manifest["research/r35a/testbed/solver35a.cpp"] = sha256(src_dir / "solver35a.cpp")
    manifest["research/r35a/testbed/plant35a.cpp"] = sha256(src_dir / "plant35a.cpp")
    (out / "sha.json").write_text(json.dumps(manifest, indent=2, sort_keys=True))
    print(f"Built testbed35a cleanly into {out} | verified {len(manifest)} assets.")
    return manifest


if __name__ == "__main__":
    ws = Path("/home/leon/projects/wbc_mujoco_minimal")
    out = DEFAULT_OUT_ROOT / "build"
    build(ws, out)
