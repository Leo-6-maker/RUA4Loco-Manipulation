"""Deterministic paired schedules. Each episode uses a separate model, controller and directory."""

import argparse
import hashlib
import json
import platform
import traceback
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

import mujoco
import numpy as np
import pydantic

from rua.backends.mobile import FAULTS
from rua.evaluation.physical import episode
from rua.evaluation.record import encode, revision, run_dir, write_json


def hash_paths(folder):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.iterdir())
        if p.is_file()
    }


def trial(args):
    folder, *params = args
    folder.mkdir()
    try:
        result = episode(folder, *params)
        status = "complete"
    except Exception:
        (folder / "error.txt").write_text(traceback.format_exc())
        result = {}
        status = "technical_error"
    write_json(folder / "sha256.json", hash_paths(folder))
    return dict(run=folder.name, status=status, **result)


def batch(group, jobs):
    cfg = Path("configs/experiments/E005.json")
    config = json.loads(cfg.read_text())
    rev = revision()
    if rev["git_dirty"]:
        raise RuntimeError("Freeze before collecting")
    root = run_dir(Path("outputs"), "E005")
    print(root, flush=True)
    rev.update(protocol_sha256=hashlib.sha256(cfg.read_bytes()).hexdigest())
    cases = FAULTS if group == "development" else config["cases"]
    order = []
    for seed, case, arm in product(config[group], cases, config["arms"]):
        order.append((seed, case, arm))
    directories = [
        root / "runs" / f"{root.name}_{group}_{seed}_{case}_{arm}" for seed, case, arm in order
    ]
    (root / "runs").mkdir()
    write_json(
        root / "schedule.json",
        dict(
            **rev,
            python=platform.python_version(),
            mujoco=mujoco.__version__,
            numpy=np.__version__,
            pydantic=pydantic.__version__,
            jobs=jobs,
            config=config,
            group=group,
            slots=order,
        ),
    )
    errors = []
    with (
        (root / "results.jsonl").open("x", buffering=1) as f,
        ProcessPoolExecutor(max_workers=jobs) as pool,
    ):
        items = [(d, config, group, *spec, rev) for d, spec in zip(directories, order, strict=True)]
        for i, (spec, row) in enumerate(zip(order, pool.map(trial, items), strict=True)):
            seed, case, arm = spec
            f.write(encode(dict(seed=seed, case=case, arm=arm, **row)) + "\n")
            if row["status"] != "complete":
                errors.append(row["run"])
            if (i + 1) % 60 == 0:
                print(i + 1, len(errors), flush=True)
    write_json(
        root / "seal.json",
        dict(
            files=hash_paths(root),
            runs={
                d.name: hashlib.sha256((d / "sha256.json").read_bytes()).hexdigest()
                for d in directories
            },
            errors=errors,
        ),
    )
    print(len(order), len(errors))
    if errors:
        raise RuntimeError(errors[:3])


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("group", choices=["development", "pilot", "confirmation"])
    p.add_argument("--jobs", type=int, choices=range(1, 5), default=3)
    args = p.parse_args()
    batch(args.group, args.jobs)
