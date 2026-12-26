"""Batch cold, isolated deterministic HOLD continuations. No live command endpoint."""

import concurrent.futures
import json
import os
import subprocess
from pathlib import Path

s = json.loads(Path("scenario.json").read_text())
env = os.environ


def one(index):
    d = Path(str(index))
    d.mkdir()
    e = dict(env, ROUNDS="1", BRAKE=str(index))
    with (d / "process.log").open("xb") as f:
        p = subprocess.run(
            [
                e[k]
                for k in (
                    "EXE",
                    "SCENE",
                    "TASK",
                    "OCS2_CODEGEN_DIR",
                    "URDF",
                    "PH",
                    "SHIFT",
                    "DURATION",
                )
            ],
            env=e,
            stdout=f,
            stderr=f,
            cwd=d,
        )
    log = (d / "process.log").read_text(errors="replace")
    mark = (d / "markers.csv").read_text()
    tag = (
        "complete"
        if p.returncode == 0 and "simulation_end" in mark
        else "B"
        if "TERMINATED: B bounds" in log and "HOLD" in mark
        else "limit"
        if "TERMINATED: actuator limit" in log and "HOLD" in mark
        else "error"
    )
    return [index, p.returncode, tag]


with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
    results = list(executor.map(one, s["ids"]))
Path("outcomes.json").write_text(json.dumps(results))
assert all(row[2] != "error" for row in results)
