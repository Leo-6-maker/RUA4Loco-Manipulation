"""Run the paired mock benchmark."""

import argparse
from pathlib import Path

from rua.evaluation.experiment import Experiment, run_experiment
from rua.evaluation.replay import verify_run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args()
    folder, summary = run_experiment(Experiment.load(args.config), Path("outputs"))
    for method, group in summary.items():
        print("E0 mock", method, group["totals"])
    print(f"Verified {verify_run(folder)} mock episodes.")
    print(folder)


if __name__ == "__main__":
    main()
