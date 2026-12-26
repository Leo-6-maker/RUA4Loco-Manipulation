"""Run with a Windows interpreter and the desktop requirements installed."""

import argparse
import os
import subprocess
import sys
from pathlib import Path, PurePosixPath


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--distro", required=True)
    parser.add_argument("--project", required=True, type=PurePosixPath)
    parser.add_argument("--user")
    args = parser.parse_args()
    if not args.project.is_absolute():
        parser.error("Expected an absolute Linux project path")
    wsl = ["wsl.exe", "-d", args.distro]
    if args.user:
        wsl.extend(["-u", args.user])
    wsl.extend(["--cd", str(args.project), "--exec"])
    subprocess.run(
        [*wsl, "/bin/true"], check=True, timeout=35, creationflags=subprocess.CREATE_NO_WINDOW
    )
    root = Path("//wsl.localhost/" + args.distro + str(args.project))
    sys.path.insert(0, str(root / "src"))
    from rua.studio.desktop import main as desktop
    from rua.studio.native import SCENE

    scene = root.parent / "wbc_mujoco_minimal" / SCENE
    if scene.exists():
        os.environ.setdefault("RUA_GO2_SCENE", str(scene))

    desktop([*wsl, str(args.project / ".venv/bin/python"), "-u", "-m", "rua.studio.worker"])


if __name__ == "__main__":
    main()
