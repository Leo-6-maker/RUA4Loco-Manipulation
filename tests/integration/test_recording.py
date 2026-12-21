import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from rua.evaluation.experiment import Experiment, run_experiment


def test_episode_artifacts_and_matched_pairs(tmp_path):
    spec = Experiment.load(Path("configs/experiments/E001.yaml"))
    spec.seeds = [42]
    spec.faults = ["first_grasp_failure"]
    folder, report = run_experiment(spec, tmp_path)
    assert json.loads((folder / "summary.json").read_text()) == report
    initial = []
    for method in spec.methods:
        path = folder / method / spec.faults[0] / "42"
        meta = json.loads((path / "manifest.json").read_text())
        assert meta["seed"] == 42 and meta["experiment_id"] == "E001"
        assert meta["config"]["harness"] == spec.config(method).model_dump()
        assert {"git_commit", "git_dirty", "backend", "simulation_dt", "config_hash"} <= meta.keys()
        events = [json.loads(line) for line in (path / "events.jsonl").read_text().splitlines()]
        initial.append(events[0]["data"]["initial"])
        assert [e["timestamp"] for e in events] == sorted(e["timestamp"] for e in events)
        ids = [
            [e["data"]["request_id"] for e in events if e["kind"] == kind]
            for kind in ("request", "result")
        ]
        metrics = json.loads((path / "metrics.json").read_text())
        assert ids[0] == ids[1] and len(set(ids[0])) == metrics["skill_calls"]
        assert metrics["task_success"] == (method == "harness")
        assert metrics["task_success"] == events[-1]["data"]["task_success"]
        assert metrics["simulation_s"] > 0 and metrics["wall_s"] > 0
        assert metrics["false_success_events"] == (method == "baseline")
    assert initial[0] == initial[1]


def test_reject_unmatched_budget():
    data = Experiment.load(Path("configs/experiments/E001.yaml")).model_dump()
    data["methods"]["harness"]["max_calls"] = 100
    with pytest.raises(ValidationError, match="shared budget"):
        Experiment.model_validate(data)
