"""Locked R33 transport regressions. No simulator is invoked."""

import math
import socket
import struct

import pytest

from rua.backends.go2x5_socket import (
    CMD_STRUCT,
    OP_WALK,
    Go2X5SocketBackend,
    Go2X5SocketConfig,
    decode_feed_packet,
    encode_cmd_packet,
    reserve_run_dir,
)
from rua.backends.go2x5_wire import (
    FrameError,
    SafetyStop,
    body_to_world,
    receive_frame,
    world_to_body,
)
from rua.core.types import Command, FailureCode, Pose, SkillRequest


def test_r33_rejects_r34_packet():
    row = [0.0] * 52
    row[14] = row[48] = 1.0
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        writer.send(struct.pack("<52d", *row))
        backend = Go2X5SocketBackend(external_socket=reader)
        with pytest.raises(ValueError):
            backend.reset()


def test_reject_previous_run_before_launch(tmp_path, monkeypatch):
    # A private empty test directory and intercept both destructive operations.
    previous = tmp_path / "sealed"
    previous.mkdir()
    backend = Go2X5SocketBackend(
        Go2X5SocketConfig(tmp_path, tmp_path, tmp_path, tmp_path, previous, output_root=tmp_path)
    )

    def forbidden(*args, **kwargs):
        pytest.fail("attempted deletion or launch")

    with monkeypatch.context() as patch:
        patch.setattr("shutil.rmtree", forbidden)
        patch.setattr("subprocess.Popen", forbidden)
        with pytest.raises((ValueError, FileExistsError)):
            backend.reset()
    assert previous.is_dir()


def packet(version, *, tick=0, yaw=0.0, fault=False, bad=None, held=True):
    n = {33: 48, 34: 52}[version]
    row = [0.0] * n
    if fault:
        row[29] = 1.0
    else:
        row[:3] = tick, 11.5 + tick / 100, 11.5 + tick / 100
        row[4] = 2.0
        row[14] = 1.0
        row[15:18] = [0.12, -0.21, 0.32]
        row[28] = 15
        row[36] = 3 if held else 0
        row[42] = yaw
        row[45] = 55
        if version == 34:
            row[48:52] = 0.5, -0.5, 0.5, 0.5
    if bad:
        row[bad[0]] = bad[1]
    return struct.pack(f"<{n}d", *row)


@pytest.mark.parametrize("version", [33, 34])
def test_exact_mapping(version):
    raw = packet(version)
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        writer.send(raw)
        backend = Go2X5SocketBackend(external_socket=reader, version=version)
        obs = backend.reset()
        saved, meta = decode_feed_packet(raw, version=version)
        assert saved == obs and meta["pad_contacts"] == 3
        assert obs.robot.ee.xyzw == (0, 0, 0, 1)
        assert obs.objects["target_cube"].pose.xyzw == (
            (0, 0, 0, 1) if version == 33 else (-0.5, 0.5, 0.5, 0.5)
        )
        assert obs.robot.base.xyz == (0.12, -0.21, 0.32)
        with pytest.raises(FrameError):
            decode_feed_packet(raw, version=67 - version)


@pytest.mark.parametrize("version", [33, 34])
def test_truncated_oversize_or_invalid_packet(version):
    full = packet(version)
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        for raw in (
            packet(67 - version),
            full[:-1],
            full + b"x",
            bytes(700),
            bytes(len(full)),
            packet(version, bad=(8, math.nan)),
            packet(version, bad=(3, math.inf)),
        ):
            writer.send(raw)
            with pytest.raises(FrameError):
                receive_frame(reader, version)
        writer.close()
        with pytest.raises(EOFError):
            receive_frame(reader, version)


@pytest.mark.parametrize("version", [33, 34])
def test_priority_and_latch(version):
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        raw = packet(version, fault=True, bad=(20, math.nan))
        writer.send(raw)
        with pytest.raises(SafetyStop) as exc:
            receive_frame(reader, version)
        assert exc.value.row[29] == 1.0
        writer.send(packet(version))
        writer.send(packet(version, fault=True))
        backend = Go2X5SocketBackend(external_socket=reader, version=version)
        backend.reset()
        cmd = Command(SkillRequest("o", "observe"))
        assert backend.start(cmd) is None
        assert backend.step().failure == FailureCode.SAFETY_STOP
        writer.recv(96)
        backend.cancel()
        assert backend.start(cmd) == FailureCode.SAFETY_STOP
        assert not backend.release_hold()
        writer.setblocking(False)
        with pytest.raises(BlockingIOError):
            writer.recv(96)


@pytest.mark.parametrize(
    "failure", ["closed", "timeout", "eof", "repeated", "gap", "invalid", "nan"]
)
def test_no_writes_after_wire_failure(failure):
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        reader.settimeout(0.01)
        writer.send(packet(33))
        backend = Go2X5SocketBackend(external_socket=reader)
        backend.reset()
        cmd = Command(SkillRequest("r", "reach"), Pose(0.43, 0, 0.52))
        backend.start(cmd)
        if failure == "closed":
            writer.close()
        elif failure == "eof":
            writer.shutdown(socket.SHUT_WR)
        elif failure == "repeated":
            writer.send(packet(33))
        elif failure == "gap":
            writer.send(packet(33, tick=2))
        elif failure == "invalid":
            writer.send(packet(34, tick=1))
        elif failure == "nan":
            writer.send(packet(33, tick=1, bad=(30, math.nan)))
        assert backend.step().failure == FailureCode.BACKEND_ERROR
        assert backend.fault
        assert backend.start(cmd) == FailureCode.BACKEND_ERROR
        backend.cancel()
        assert not backend.release_hold()
        if failure != "closed":
            assert len(writer.recv(96)) == 96
            writer.setblocking(False)
            with pytest.raises(BlockingIOError):
                writer.recv(96)


def test_directory_fence(tmp_path):
    root = tmp_path / "private"
    root.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(root)
    for directory, run in (
        (None, root / "x"),
        (root, tmp_path / "x"),
        (alias, alias / "x"),
        (root, root / "sub" / "x"),
        (root, root / ".."),
        (root, root / ".." / "other"),
    ):
        with pytest.raises(ValueError):
            reserve_run_dir(directory, run)
    assert not (tmp_path / "other").exists()
    (root / "dangling").symlink_to(tmp_path / "absent")
    with pytest.raises(FileExistsError):
        reserve_run_dir(root, root / "dangling")
    run = root / "new"
    reserve_run_dir(root, run)
    (run / "evidence").write_text("sealed")
    with pytest.raises(FileExistsError):
        reserve_run_dir(root, run)
    assert (run / "evidence").read_text() == "sealed"


@pytest.mark.parametrize("yaw", [0.0, math.pi / 2, -1.38, math.pi - 0.01])
def test_nonzero_global_goal_and_body_velocity(yaw):
    xb, yb = world_to_body(0.21, -0.11, yaw)
    assert body_to_world(xb, yb, yaw) == pytest.approx((0.21, -0.11))
    if yaw == math.pi / 2:
        assert (xb, yb) == pytest.approx((-0.11, -0.21))
    goal = math.remainder(yaw + 0.1, math.tau)
    p = Pose(0.33, -0.32, 0.0, (0, 0, math.sin(goal / 2), math.cos(goal / 2)))
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        writer.send(packet(34, yaw=yaw))
        writer.send(packet(34, tick=1, yaw=yaw))
        backend = Go2X5SocketBackend(external_socket=reader, version=34)
        backend.reset()
        cmd = Command(SkillRequest("m", "move_base", {"x": p.x, "y": p.y, "yaw": goal}), p)
        assert backend.start(cmd) is None
        assert backend.step().failure is None
        sent = CMD_STRUCT.unpack(writer.recv(96))
        assert sent[0] == OP_WALK
        assert sent[3] * xb > 0 and sent[4] * yb > 0
        assert sent[5] == pytest.approx(0.18)


def test_wire_rejects_invalid_command_or_version():
    with pytest.raises(FrameError):
        Go2X5SocketBackend(version=35)
    with pytest.raises(ValueError):
        encode_cmd_packet(OP_WALK, 1, 0, 7, v0=math.nan)


@pytest.mark.parametrize("tail", [0, 2, 23, 24])
def test_sync_hold_drains_exact_tail_no_motion_after_release(tail):
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        reader.settimeout(0.05)
        writer.send(packet(33))
        for tick in range(1, tail + 1):
            hold = bytearray(packet(33, tick=tick))
            struct.pack_into("<2d", hold, 32, 3, 1)
            writer.send(hold)
        writer.shutdown(socket.SHUT_WR)
        backend = Go2X5SocketBackend(external_socket=reader)
        backend.reset()
        assert backend.release_hold() == (tail > 0)
        assert not backend.release_hold()
        assert backend.drain_hold() == (tail == 23)
        assert (backend.fault is None) == (tail == 23)
        assert CMD_STRUCT.unpack(writer.recv(96))[0] == 4
        for _ in range(tail):
            assert CMD_STRUCT.unpack(writer.recv(96))[0] == 0
