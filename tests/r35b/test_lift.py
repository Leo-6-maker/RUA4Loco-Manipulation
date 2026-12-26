"""Archived R33 smoke counterexample. No new physical runs."""

import math
import socket

import pytest

from rua.backends.go2x5_socket import FEED_STRUCT, Go2X5SocketBackend
from rua.core.types import Command, FailureCode, Pose, SkillRequest
from rua.harness.checks import verify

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


@pytest.mark.xfail(strict=True, reason="G0: TCP close but object still short")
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
