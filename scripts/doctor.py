"""Print a portable diagnostic without usernames, environment values or credentials."""

import importlib.metadata
import os
import platform
import shutil
import sys
from pathlib import Path

from rua.evaluation.record import encode, revision


def main():
    packages = {}
    for name in ("rua-loco-mani", "pydantic", "pyyaml", "numpy", "mujoco", "ruff", "pytest"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    report = {
        "python": platform.python_version(),
        "os": platform.system(),
        "machine": platform.machine(),
        "venv": sys.prefix != sys.base_prefix,
        "cpus": os.cpu_count(),
        "free_disk_gib": shutil.disk_usage(".").free // 2**30,
        "tools": {
            k: bool(shutil.which(k)) for k in ("uv", "git", "gh", "gh.exe", "nvidia-smi", "nvcc")
        },
        "packages": packages,
        "display_set": bool(os.getenv("DISPLAY")),
        "rendering": "not_tested",
        "physics": "not_tested",
        "legacy_backend": "not_integrated",
        "scene": Path("assets/mujoco/drop.xml").is_file(),
        **revision(),
    }
    print(encode(report))
    if not report["scene"] or not all(packages.values()) or sys.version_info[:2] != (3, 11):
        raise SystemExit("Run uv sync from the project root")


if __name__ == "__main__":
    main()
