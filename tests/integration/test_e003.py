"""Offline evidence checks with synthetic telemetry. External robot assets stay local."""

import json
import os
from pathlib import Path

import numpy as np
import pytest

from rua.evaluation.native import check_motion, compare_starts, rates
from rua.studio.archive import catalogue, replay
from rua.studio.native import SCENE, NativeModel
from rua.studio.native_stream import Reader, reference, snapshot

CFG = json.loads(Path("configs/experiments/E003.json").read_text())


class ReadOnly:
    digest = "test"

    def read(self, q):
        return dict(tcp=q[:7].tolist())


def test_reference_does_not_flip_quaternion_sign():
    a = [0, 0, 0, 0, 0, 0, 1]
    b = [0.01, 0, 0, 0, 0, 0, -1]
    assert reference(([0, 2], [a, b]), 1) == pytest.approx([0.005, 0, 0, 0, 0, 0, 1])
    assert reference(([], []), 1) is None


def test_stale_or_disarmed_policy_is_not_an_active_reference():
    q = np.zeros(25)
    win = [[0], [[1, 0, 0, 0, 0, 0, 1]]]
    last = {"ee": (1, [1, [0] * 7]), "policy": (1, 0), "policy_window": (1, win)}

    def snap(t, mode):
        return snapshot(ReadOnly(), q, t, 0.3, last, "test", "B_hold", mode)

    assert snap(1.01, "WBC")["err"] == 1000
    assert snap(1.01, "HOLD")["err"] is None
    assert snap(2, "WBC")["desired"] is None


def test_partial_rows_and_causal_alignment(tmp_path):
    row = np.zeros(32, dtype="<f8")
    row[:2] = [1, 0.002]
    raw = tmp_path / "sim.bin"
    raw.write_bytes(row.tobytes()[:-1])
    log = tmp_path / "ros.jsonl"
    log.write_text('[0.9,"mode","HOME"]\n[1.1,"mode","WBC"]\n')
    reader = Reader(tmp_path, ReadOnly())
    assert not list(reader.read())
    raw.write_bytes(row.tobytes())
    assert next(reader.read())["mode"] == "HOME"
    row[:2] = [1.2, 0.05]
    with raw.open("ab") as stream:
        stream.write(row.tobytes())
    assert next(reader.read())["mode"] == "WBC"
    assert not list(reader.read())


def test_clock_rates_are_not_configuration_values():
    rows = np.zeros((101, 32))
    rows[-1, :3] = [1.0, 0.8, 40.0]
    m = rates(rows, [], 0.002)
    assert (m["control_hz"], m["rl_hz"], m["physics_hz"], m["rtf"]) == (100, 40, 400, 0.8)


def test_policy_match_alone_cannot_qualify_motion():
    anchor = [0, 0, 0, 0, 0, 0, 1]
    w = [[0, 1], [anchor, [0, 0, 0.01, 0, 0, 0, 1]]]
    events = [
        (0, "send", {"ee": {"waypoints": [{"position": anchor[:3]}]}}),
        (0.1, "target_window", w),
        (0.2, "policy_window", w),
    ]
    rows = np.zeros((2, 32))
    rows[:, 0] = [0.2, 4]
    frames = [
        dict(
            wall=t,
            tcp=[0, 0, z],
            mode="WBC",
            mount=anchor,
            controller_time=t,
            err=0.0,
            desired=anchor[:3],
        )
        for t, z in ((0.2, 0), (4, 0.01))
    ]
    assert not check_motion(frames, events, rows, CFG)["qualified"]
    rows[1, 4] = 1
    assert check_motion(frames, events, rows, CFG)["qualified"]
    frames[1]["err"] = 30
    assert not check_motion(frames, events, rows, CFG)["qualified"]
    assert not check_motion(frames, events[:-1], rows, CFG)["qualified"]


def test_archive_rejects_a_different_native_scene(tmp_path):
    d = tmp_path / "E003" / "trial"
    d.mkdir(parents=True)
    (d / "metrics.json").write_text('{"trial":"track","reported":false}')
    (d / "manifest.json").write_text('{"model":"abc"}')
    f = dict(source="native", run="trial", model="abc", q=[0] * 25)
    (d / "frames.jsonl").write_text(json.dumps(f))
    assert not catalogue(tmp_path)[str(d)][-1]
    assert replay(d, "E003") == [f]
    (d / "manifest.json").write_text('{"model":"def"}')
    with pytest.raises(ValueError):
        replay(d, "E003")


def test_restart_cannot_compare_same_folder_or_changed_schema(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    with pytest.raises(ValueError):
        compare_starts(a, a)
    for path in (a, b):
        (path / "manifest.json").write_text(json.dumps({"model": "a", "config": path.name}))
    with pytest.raises(ValueError):
        compare_starts(a, b)


@pytest.mark.skipif(not os.getenv("RUA_SIM_ROOT"), reason="External native MJCF opt-in")
def test_installed_native_frames():
    model = NativeModel(Path(os.environ["RUA_SIM_ROOT"]) / SCENE)
    assert model.model.nmesh == 25
    assert model.mapping["FL_hip_joint"] == 7
    assert model.drives[0] == "FR_hip_joint"
    f = model.read(model.model.qpos0)
    np.testing.assert_allclose(f["tcp"][:3], [0.2901, 0, 0.6566057], atol=1e-7)
    np.testing.assert_allclose(np.subtract(f["mount"][:3], f["imu"][:3]), [0.07557, 0, 0.05768])
    assert model.data.time == 0
