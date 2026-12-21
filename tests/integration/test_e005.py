import inspect
import json
from dataclasses import replace
from pathlib import Path

import pytest

from rua.evaluation.physical import episode
from rua.evaluation.placement import score
from rua.harness import adaptive, strategies
from rua.harness.adaptive import PublicState, choose
from rua.harness.motion import MotionWindow, StopEvidence
from rua.studio.archive import replay

CONFIG = json.loads(Path("configs/experiments/E005.json").read_text())


def test_decision_boundary():
    for module in (adaptive, strategies):
        source = inspect.getsource(module)
        for token in (
            "seed",
            "fault",
            "inject",
            "scorer",
            "backend",
            "qpos",
            "truth",
            "placement",
            "case",
        ):
            assert token not in source
    x = PublicState(0.002, 0.1, 0.002, False, 0.23, False)
    assert choose(x, "grasp", 0, 4) == ("grasp",)
    assert choose(replace(x, speed=0.2), "reach", 0, 4) == ("observe",)
    assert choose(replace(x, speed=0.2), "reach", 2, 4) == ()
    assert choose(replace(x, gap=0.06), "lift", 0, 5) == ("reach", "grasp", "lift")
    assert choose(replace(x, gap=0.06), "lift", 0, 2) == ()
    assert choose(replace(x, stopped=True), "grasp", 0, 4) == ()
    assert choose(x, "approach_object", 0, 4) == ()


def test_physical_oracle():
    tail = [
        dict(t=0.02 * i, xyz=[0.94, 0.14, 0.23], velocity=[0.0, 0.0, 0.0], table=True, pad=False)
        for i in range(25)
    ]
    cfg = CONFIG["scorer"]
    assert score(tail, False, cfg)
    assert not score(tail, True, cfg)
    assert not score(tail[1:], False, cfg)
    for bad in [
        dict(t=0.05),
        dict(table=False),
        dict(pad=True),
        dict(xyz=[1.0, 0.0, 0.0]),
        dict(velocity=[0.01, 0, 0]),
    ]:
        assert not score([tail[0] | bad, *tail[1:]], False, cfg)


def test_prefix_causality():
    m = MotionWindow()
    assert m.feed(0, [0, 0, 0]).speed is None
    assert m.feed(0.02, [0.01, 0, 0]).speed == 0.5
    with pytest.raises(ValueError):
        m.feed(0.02, [0, 0, 0])
    assert m.feed(0.4, [0, 0, 0]).speed is None
    v = StopEvidence(0, 2.0, 1.5, 0.03)
    assert v.feed(0.1, "ack", True)["old_stopped"] == "UNKNOWN"
    assert v.feed(0.11, "use", True)["old_stopped"] == "FAIL"
    v.feed(0.12, "tcp", [0, 0, 0])
    assert v.feed(0.14, "tcp", [0, 0, 0.04])["world_pose"] == "FAIL"
    assert StopEvidence(0, 2.0, 1.5, 0.03).feed(2.1, "cycle", None)["ack"] == "FAIL"


@pytest.mark.parametrize("arm", CONFIG["arms"])
def test_studio_record(arm, tmp_path):
    r = episode(tmp_path, CONFIG, "development", 42, "first_grasp_failure", arm, {})
    frames = replay(str(tmp_path), "skills")
    assert r["task_success"] == (arm not in ("direct", "check"))
    assert frames[-1]["metrics"]["task_success"] == r["task_success"]
    assert all(len(f["q"]) == 16 for f in frames)
    assert not r["safety_stop"] and r["calls"] <= 24


def test_sealed_catalogue(tmp_path):
    import hashlib

    from rua.studio.archive import catalogue

    root = tmp_path / "E005" / "test"
    run = root / "runs" / "test_case"
    run.mkdir(parents=True)
    (root / "schedule.json").write_text(json.dumps(dict(group="confirmation")))
    results = json.dumps(
        dict(
            run="test_case",
            arm="adaptive",
            case="nominal",
            status="complete",
            seed=42,
            reported=True,
            task_success=True,
        )
    )
    (root / "results.jsonl").write_text(results)
    assert not catalogue(tmp_path)
    (root / "seal.json").write_text(
        json.dumps(
            dict(
                files={"results.jsonl": hashlib.sha256(results.encode()).hexdigest()},
                runs=dict(test_case="invalid"),
            )
        )
    )
    assert catalogue(tmp_path)[str(run)][1] == "E005"
    (run / "sha256.json").write_text("{}")
    with pytest.raises(ValueError):
        replay(str(run), "E005")
    (root / "results.jsonl").write_text("changed")
    assert not catalogue(tmp_path)
