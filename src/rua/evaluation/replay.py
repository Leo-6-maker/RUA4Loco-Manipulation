"""Recompute deterministic outputs and check the archived event stream."""

import hashlib
import json
from dataclasses import asdict
from math import isclose
from pathlib import Path

from rua.backends.mock import Fault
from rua.core.types import HarnessConfig
from rua.evaluation.experiment import Experiment
from rua.evaluation.record import encode
from rua.evaluation.runner import run_episode


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(ok: bool, path: Path, reason: str) -> None:
    if not ok:
        raise ValueError(f"{path}: {reason}")


def replay(folder: Path) -> dict:
    m = read(folder / "manifest.json")
    cfg = m["config"]
    require(
        hashlib.sha256(encode(cfg).encode()).hexdigest() == m["config_hash"], folder, "config hash"
    )
    require(
        m["seed"] == cfg["seed"]
        and m["experiment_id"] == cfg["experiment_id"]
        and cfg["backend"] == "mock",
        folder,
        "manifest",
    )
    run = run_episode(
        cfg["task"], cfg["seed"], Fault(cfg["fault"]), HarnessConfig.model_validate(cfg["harness"])
    )
    require(m["backend"] == run.backend and m["simulation_dt"] == run.dt, folder, "backend")
    expected = [encode(asdict(event)) for event in run.events]
    actual = (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
    require(expected == actual, folder, "event sequence")
    metrics = read(folder / "metrics.json")
    elapsed = metrics.pop("wall_s")
    require(elapsed >= 0, folder, "wall time")
    computed = asdict(run.result)
    computed.pop("wall_s")
    require(computed == metrics, folder, "metrics")
    return metrics


def verify_run(folder: Path) -> int:
    if (folder / "manifest.json").exists():
        replay(folder)
        return 1
    spec = Experiment.model_validate(read(folder / "config.json"))
    report = read(folder / "summary.json")
    count = 0
    previous = {}
    commits = set()
    fields = (
        "task_success",
        "false_success_events",
        "skill_calls",
        "retries",
        "replans",
        "simulation_s",
    )
    for method in spec.methods:
        totals = []
        for fault in spec.faults:
            rows = []
            for seed in spec.seeds:
                location = folder / method / fault / str(seed)
                manifest = read(location / "manifest.json")
                commits.add((manifest["git_commit"], manifest["git_dirty"]))
                cfg = manifest["config"]
                require(
                    cfg
                    == dict(
                        experiment_id=spec.experiment_id,
                        method=method,
                        task=spec.task,
                        seed=seed,
                        fault=fault,
                        harness=spec.config(method).model_dump(),
                        backend=spec.backend,
                    ),
                    location,
                    "effective config",
                )
                rows.append(replay(location))
                with (location / "events.jsonl").open(encoding="utf-8") as log:
                    initial = json.loads(next(log))["data"]["initial"]
                require(
                    previous.setdefault((seed, fault), initial) == initial,
                    location,
                    "unmatched initial state",
                )
                count += 1
            totals.extend(rows)
            check_summary(folder, report[method]["faults"][fault], rows, fields)
        check_summary(folder, report[method]["totals"], totals, fields)
    require(len(commits) == 1, folder, "mixed revisions")
    require(len(list(folder.glob("*/*/*/manifest.json"))) == count, folder, "extra episodes")
    return count


def check_summary(folder, group, rows, fields):
    require(group["episodes"] == len(rows), folder, "episode count")
    for field in fields:
        require(isclose(group[field], sum(row[field] for row in rows), abs_tol=1e-9), folder, field)
