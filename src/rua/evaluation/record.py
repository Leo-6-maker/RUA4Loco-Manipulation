"""Reproducible JSON artifacts. Each invocation has its own directory."""

import hashlib
import json
import platform
import subprocess
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from rua.evaluation.runner import Episode


def encode(value: object) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False)


def write_json(path: Path, value: object) -> None:
    path.write_text(encode(value) + "\n", encoding="utf-8")


def run_dir(root: Path, experiment_id: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    folder = root / experiment_id / f"{stamp}_{uuid4().hex[:8]}"
    folder.mkdir(parents=True)
    return folder


def revision() -> dict:
    def git(*args):
        return subprocess.check_output(
            ["git", *args],
            text=True,
            stderr=subprocess.DEVNULL,
            cwd=Path(__file__).resolve().parent,
        ).strip()

    try:
        return {
            "git_commit": git("rev-parse", "HEAD"),
            "git_dirty": bool(git("status", "--porcelain")),
        }
    except (subprocess.CalledProcessError, OSError):
        return {"git_commit": None, "git_dirty": None}


def record(folder: Path, episode: Episode, config: dict, rev: dict) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(encode(config).encode()).hexdigest()
    manifest = {
        **rev,
        "experiment_id": config["experiment_id"],
        "seed": config["seed"],
        "backend": episode.backend,
        "simulation_dt": episode.dt,
        "config_hash": digest,
        "python": platform.python_version(),
        "config": config,
    }
    write_json(folder / "manifest.json", manifest)
    write_json(folder / "metrics.json", asdict(episode.result))
    with (folder / "events.jsonl").open("w", encoding="utf-8") as events:
        for event in episode.events:
            events.write(encode(asdict(event)) + "\n")
