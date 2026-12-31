"""No run key, controller output, trial metadata or labels sent to the scorer."""

import csv
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import blind


def project_events(path, destination):
    """Exclude busy rows, IDs, monotonic stamps and unused command fields."""
    keys = ("step", "tick", "sim_time", "event", "grip", "dz")
    with destination.open("x", newline="") as f:
        writer = csv.DictWriter(f, keys, lineterminator="\n")
        writer.writeheader()
        for row in blind._csv(path, keys):
            if row["event"] in ("grip", "submit") or row["event"].startswith("safety_stop:"):
                writer.writerow({key: row[key] for key in keys})


def anonymous_score(folder, goals):
    with tempfile.TemporaryDirectory(prefix="anon-") as temp:
        for name in blind.FILES:
            f = folder / name
            if not f.is_file() or f.is_symlink():
                raise ValueError("missing or linked physical source")
            if name == "events.csv":
                project_events(f, Path(temp) / name)
            else:
                shutil.copyfile(f, Path(temp) / name)
        data = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(blind.__file__).resolve())],
            input=json.dumps(goals, allow_nan=False).encode(),
            stdout=subprocess.PIPE,
            cwd=temp,
            check=True,
            close_fds=True,
            env={"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "LANG": "C.UTF-8"},
            timeout=90,
        )
    return json.loads(data.stdout)
