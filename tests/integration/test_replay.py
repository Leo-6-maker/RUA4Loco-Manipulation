from pathlib import Path

import pytest

from rua.evaluation.experiment import Experiment, run_experiment
from rua.evaluation.replay import verify_run


def test_replay_detects_modified_events(tmp_path):
    spec = Experiment.load(Path("configs/experiments/E001.yaml"))
    spec.seeds = [42]
    spec.faults = ["first_grasp_failure", "target_displacement"]
    folder, _ = run_experiment(spec, tmp_path)
    assert verify_run(folder) == 4
    location = folder / "harness" / "first_grasp_failure" / "42"
    assert verify_run(location) == 1
    with (location / "events.jsonl").open("a") as stream:
        stream.write("{}\n")
    with pytest.raises(ValueError, match="event sequence"):
        verify_run(folder)
