"""Run one scripted E0 episode. A task failure is a recorded outcome."""

import argparse
from dataclasses import asdict
from pathlib import Path

from rua.backends.mock import Fault
from rua.evaluation.experiment import Experiment
from rua.evaluation.record import encode, record, revision, run_dir
from rua.evaluation.runner import run_episode
from rua.tasks import TASKS


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=["mock"], default="mock")
    parser.add_argument("--task", choices=TASKS, default="mobile_pick")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--fault", choices=[f.value for f in Fault], default="none")
    parser.add_argument("--method", choices=["baseline", "harness"], default="harness")
    args = parser.parse_args()
    config = Experiment.load(Path("configs/experiments/E001.yaml")).config(args.method)
    episode = run_episode(args.task, args.seed, Fault(args.fault), config)
    folder = run_dir(Path("outputs"), "demo")
    record(
        folder,
        episode,
        dict(experiment_id="demo", **vars(args), harness=config.model_dump()),
        revision(),
    )
    print(f"E0 mock | {args.task} | {args.method} | seed {args.seed} | {args.fault}")
    for event in episode.events:
        data = event.data
        if event.kind == "request":
            print(f"{event.timestamp:5.2f}  {data['skill_name']:18s}", end=" ")
        if event.kind == "result":
            print(data["status"], data["failure_code"] or "")
        if event.kind in {"recovery", "replan", "false_success"}:
            print("       ", event.kind, encode(data))
    print(encode(asdict(episode.result)))
    print(folder)


if __name__ == "__main__":
    main()
