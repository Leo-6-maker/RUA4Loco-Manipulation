"""Run a recorded MuJoCo episode headlessly. A viewer is never required."""

import argparse
import math
import time
from pathlib import Path

from rua.backends.mobile import FAULTS
from rua.evaluation.record import encode, write_json
from rua.studio.session import CONFIG, TASKS, Session


def run(seed, task, fault, speed, root):
    session = Session(seed, fault)
    channel = root / "live"
    channel.mkdir(parents=True, exist_ok=True)
    epoch = None
    last = -1

    def publish(frame):
        nonlocal epoch, last
        if not speed:
            return
        if epoch is None:
            epoch = time.monotonic()
        due = epoch + frame["t"] / speed
        time.sleep(max(0, due - time.monotonic()))
        if frame["state"] == "running" and due - last < 0.035:
            return
        last = due
        # A separate file per publisher prevents interleaving concurrent episodes.
        path = channel / (frame["run"] + ".tmp")
        write_json(path, frame)
        path.replace(path.with_suffix(".json"))

    folder, metrics = session.execute(task, source="headless", root=root, emit=publish)
    print(encode({"folder": str(folder), **metrics}), flush=True)
    return metrics["task_success"] and metrics["reported"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--task", choices=TASKS, default=CONFIG["task"])
    p.add_argument("--fault", choices=FAULTS, default=CONFIG["fault"])
    seeds = p.add_mutually_exclusive_group()
    seeds.add_argument("--seed", type=int, default=42)
    seeds.add_argument("--suite", action="store_true", help="Run all configured seeds")
    p.add_argument("--speed", type=float, default=1, help="Live pace (0 = unpaced, archive only)")
    args = p.parse_args()
    if not math.isfinite(args.speed) or not (args.speed == 0 or 0.1 <= args.speed <= 10):
        p.error("Use speed 0 or 0.1 to 10")
    results = [
        run(seed, args.task, args.fault, args.speed, Path("outputs"))
        for seed in (CONFIG["seeds"] if args.suite else [args.seed])
    ]
    return int(not all(results))


if __name__ == "__main__":
    raise SystemExit(main())
