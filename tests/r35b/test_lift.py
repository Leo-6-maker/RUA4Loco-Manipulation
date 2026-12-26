"""Archived R33 smoke counterexample. No new physical runs."""

import math
import socket

import pytest

from rua.backends.go2x5_socket import CMD_STRUCT, FEED_STRUCT, OP_MOVE_ARM, Go2X5SocketBackend
from rua.core.types import Command, FailureCode, HarnessConfig, Pose, SkillRequest
from rua.harness.checks import verify
from rua.harness.runtime import Runtime

# smoke_summary.json SHA256 15a4371bbfe9d0f8817541b1470c5314ec3044b53205fc71050b5963500ef1ea
HISTORY = dict(
    observe_status="verified",
    reach_status="verified",
    grasp_status="verified",
    lift_status="failed",
    final_obj_z=0.587,
    final_held=True,
    safety_stop=False,
    live_smoke_passed=True,
)
# Reconstructed lift entry k=7485 and sample k=8190 from states.bin, zero-based.
# Markers/events were truncated. The archive did not retain the final failure code.
START = (0.4350123903116664, 0.0007624930819821805, 0.5218746525214798)
OBJ = (0.43317244236598285, 0.0024586212103362925, 0.5870163469264433)
TCP = (0.43389094162561637, 0.001006914738176829, 0.5959705999247826)
GOAL = Pose(START[0], START[1], START[2] + 0.08)
CMD = Command(SkillRequest("lift", "lift", {"object_id": "target_cube", "height": 0.08}), GOAL)


def sample(obj=OBJ, tcp=TCP, held=True, tick=488):
    row = [0.0] * 48
    row[:3] = [tick, 11.5 + tick * 0.01, 11.5 + tick * 0.01]
    row[4] = 2
    row[8:11] = tcp
    row[14] = 1.0
    row[28] = 15
    row[30:33] = obj
    row[36] = 3 if held else 0
    row[45] = 100
    return FEED_STRUCT.pack(*row)


def test_historical_false_smoke():
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        writer.send(sample())
        backend = Go2X5SocketBackend(external_socket=reader)
        after = backend.reset()
        assert math.dist(TCP, GOAL.xyz) < 0.012
        assert math.dist(OBJ, GOAL.xyz) > 0.015
        assert verify(CMD, after) == FailureCode.EFFECT_MISSING
        old_verdict = all(
            HISTORY[k + "_status"] == "verified" for k in ("observe", "reach", "grasp")
        )
        old_verdict = old_verdict and not after.robot.safety_stop and OBJ[2] > 0.55
        assert old_verdict == HISTORY["live_smoke_passed"] is True
        assert HISTORY["lift_status"] == "failed"
        assert HISTORY["final_held"] == after.objects["target_cube"].held
        assert HISTORY["final_obj_z"] == round(OBJ[2], 4)


def test_lift_keeps_correcting_before_backend_completion():
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        writer.send(sample())
        writer.send(sample(tick=489))
        backend = Go2X5SocketBackend(external_socket=reader)
        backend.reset()
        assert backend.start(CMD) is None
        result = backend.step()
        assert not result.completed and result.failure is None
        pkt = CMD_STRUCT.unpack(writer.recv(96))
        assert pkt[0] == OP_MOVE_ARM
        assert pkt[5] == pytest.approx((GOAL.z - OBJ[2]) * 1.45)


@pytest.mark.parametrize("empty,slip", [(True, False), (False, True), (False, False)])
def test_object_not_tcp_and_slip_on_confirmation(empty, slip):
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        reader.settimeout(0.05)
        writer.send(sample(obj=START, held=not empty, tick=0))
        if not empty:
            writer.send(sample(obj=GOAL.xyz, tick=1))
            writer.send(sample(obj=GOAL.xyz, held=not slip, tick=2))
            writer.send(sample(obj=GOAL.xyz, held=not slip, tick=3))
        backend = Go2X5SocketBackend(external_socket=reader)
        backend.reset()
        rt = Runtime(backend, HarnessConfig(max_obs_age_s=0.025))
        result = rt.call("lift", CMD.request.arguments)
        if empty:
            assert result.failure_code == FailureCode.GRASP_FAILED
            writer.setblocking(False)
            with pytest.raises(BlockingIOError):
                writer.recv(96)
        elif slip:
            assert result.failure_code == FailureCode.OBJECT_SLIPPED
        else:
            assert result.effect_verified is True
        assert result.verified == (not empty and not slip)


@pytest.mark.parametrize("z,stopped", [(0.602, False), (0.586, False), (0.602, True)])
def test_score_independently_reconstructs_lift_target(tmp_path, z, stopped):
    from pathlib import Path
    from runpy import run_path

    module = run_path(str(Path(__file__).resolve().parents[2] / "research/r35b/lift.py"))
    STATE, physical_evidence = module["STATE"], module["physical_evidence"]

    (tmp_path / "markers.csv").write_text(
        "step,cycle,event\n0,0,origin\n20,8,HOLD\n"
        + ("21,9,SAFETY_STOP:overdue_solve\n" if stopped else "")
        + "END,56,simulation_end\n"
    )
    (tmp_path / "events.csv").write_text("step,event\n20,release\n")
    with (tmp_path / "states.bin").open("wb") as stream:
        for i in range(140):
            s = [0.0] * 64
            s[0] = i
            s[2] = 3 if i >= 20 else 2
            s[4] = 15
            s[15:18] = s[49:52] = (0.435, 0, 0.522)
            s[59] = 3 if i >= 15 else 0
            if i >= 20:
                s[51] = z
                s[17] = 0.602
            stream.write(STATE.pack(*s))
    skills = {
        name: {"start_tick": i, "end_tick": i + 1}
        for i, name in enumerate(("observe", "reach", "grasp", "lift"))
    }
    evidence = physical_evidence(tmp_path, skills, 2 if stopped else 0)
    assert evidence["verified"] == (z == 0.602 and not stopped)
    assert evidence["skills"]["lift"]["error_mm"] == pytest.approx(1000 * abs(z - 0.602))
    assert not physical_evidence(tmp_path, skills, 1)["verified"]
