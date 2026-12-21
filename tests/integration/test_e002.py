"""Physical reach and independent studio tests. No OpenGL context required."""

import json
from math import dist
from threading import Event, Thread

import mujoco as mj
import numpy as np
import pytest

from rua.backends.mobile import MobileBackend, inverse
from rua.core.types import FailureCode as F
from rua.core.types import HarnessConfig
from rua.harness.runtime import Runtime
from rua.studio.archive import catalogue, replay
from rua.studio.session import CONFIG, Session, load_frames
from rua.studio.worker import Clock


@pytest.mark.parametrize("seed", CONFIG["seeds"])
def test_repeatable_reach(seed):
    s = Session(seed)
    initial = s.backend.observe()
    assert initial.timestamp == 0
    assert dist(initial.robot.base.xyz, initial.objects["red_cube"].pose.xyz) > 0.67
    _, result = s.execute("mobile_reach")
    assert result["task_success"] and result["reported"]
    assert result["tcp_cube_mm"] <= 15 and not result["failures"]
    final = s.backend.data.qpos.copy()
    assert s.backend.reset(seed) == initial
    s.execute("mobile_reach")
    np.testing.assert_array_equal(final, s.backend.data.qpos)


@pytest.mark.parametrize(
    "base,point",
    [
        ((0.58, 0.0), (0.94, -0.11, 0.23)),
        ((0.61, 0.09), (0.94, 0.14, 0.35)),
        ((0.3, -0.08), (0.62, 0.01, 0.30)),
    ],
)
def test_world_to_joint_roundtrip(base, point):
    b = MobileBackend()
    b.data.qpos[:2] = base
    b.data.qpos[2:7] = inverse(base, point)
    mj.mj_forward(b.model, b.data)
    np.testing.assert_allclose(b.observe().robot.ee.xyz, point, atol=1e-8)
    np.testing.assert_allclose(b.data.qpos[12:16], (1, 0, 0, 0), atol=1e-8)


def test_native_limits_and_time():
    b = MobileBackend()
    r = Runtime(b, HarnessConfig(precondition_check=False))
    assert r.call("reach", {"object_id": "red_cube"}).failure_code == F.TARGET_UNREACHABLE
    assert r.call("move_base", {"x": 1.0}).failure_code == F.TARGET_UNREACHABLE
    assert r.call("move_base", {"x": 0.56}).failure_code == F.TIMEOUT
    assert b.pending is None
    b.reset(42)
    b.data.qpos[11] = 0.10
    assert r.call("observe", {}).failure_code == F.SAFETY_STOP
    assert r.call("observe", {}).failure_code == F.SAFETY_STOP
    assert not b.reset(42).robot.safety_stop


def test_isolated_manual_actions():
    a, b = Session(), Session()
    initial = b.backend.data.qpos.copy()
    for skill in ("move_base", "reach", "grasp", "lift"):
        assert a.execute(skill)[1]["reported"]
    assert len(a.backend.contacts()) == 2 and a.backend.data.qpos[11] > 0.31
    assert not a.execute("move_base")[1]["reported"]
    assert not a.execute("retract")[1]["reported"]
    assert a.execute("place")[1]["reported"]
    assert a.execute("retract")[1]["reported"]
    assert not a.backend.contacts()
    np.testing.assert_array_equal(b.backend.data.qpos, initial)
    assert b.backend.data.time == 0


@pytest.mark.parametrize(
    "fault,code,success",
    [
        ("none", None, True),
        ("first_grasp_failure", F.GRASP_FAILED, True),
        ("persistent_grasp_failure", F.GRASP_FAILED, False),
        ("target_displacement", F.TARGET_MOVED, True),
        ("object_slip", F.OBJECT_SLIPPED, True),
    ],
)
def test_physical_record_and_replay(tmp_path, fault, code, success):
    s = Session(fault=fault)
    folder, m = s.execute("pick_place", source="headless", root=tmp_path)
    assert m["task_success"] == m["reported"] == success
    if code:
        assert m["failures"][0] == code and 0 < m["retries"] <= 2
    frames = replay(folder, "skills")
    assert frames[-1]["metrics"] == m
    assert frames[0]["t"] == 0
    assert all(f["model"] == frames[0]["model"] for f in frames)
    if success:
        assert max(f["q"][11] for f in frames if f["held"]) > 0.315
        assert not frames[-1]["held"] and m["cube_goal_mm"] < 15
    assert catalogue(tmp_path)[str(folder)][-1] == success
    manifest = json.loads((folder / "manifest.json").read_text())
    manifest["model"] = "unknown"
    (folder / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Model"):
        load_frames(folder)


def test_local_controls_and_cancel(tmp_path):
    c = Clock()
    c.control("pause")
    s = Session()
    out = []
    first, step = Event(), Event()

    def observe(f):
        (step if f["t"] > 0 else first).set()

    def execute():
        out.append(s.execute("mobile_reach", root=tmp_path, emit=observe, gate=c.tick))

    t = Thread(target=execute, daemon=True)
    t.start()
    assert first.wait(3)
    assert not step.wait(0.07)
    c.control("step")
    assert step.wait(2)
    c.control("stop")
    t.join(2)
    folder, metrics = out[0]
    assert metrics["duration"] == pytest.approx(0.02)
    assert metrics["failures"] == [F.CANCELLED]
    assert load_frames(folder)[-1]["state"] == "cancelled"
    assert not s.backend.pending
    assert folder.parent.name == "playground"


def test_disabling_verification_does_not_change_scoring():
    s = Session(
        fault="persistent_grasp_failure",
        options={"outcome_verification": False, "local_recovery": False},
    )
    assert not s.execute("mobile_pick")[1]["task_success"]
    assert s.backend.data.qpos[11] < 0.24
