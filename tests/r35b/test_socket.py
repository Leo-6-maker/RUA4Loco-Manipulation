"""Locked R33 transport regressions. No simulator is invoked."""

import socket
import struct

import pytest

from rua.backends.go2x5_socket import Go2X5SocketBackend, Go2X5SocketConfig


@pytest.mark.xfail(strict=True, reason="G0: recv(384) silently accepts a 416-byte frame")
def test_r33_rejects_r34_packet():
    row = [0.0] * 52
    row[14] = row[48] = 1.0
    reader, writer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with reader, writer:
        writer.send(struct.pack("<52d", *row))
        backend = Go2X5SocketBackend(external_socket=reader)
        with pytest.raises(ValueError):
            backend.reset()


@pytest.mark.xfail(strict=True, reason="G0: legacy reset deletes a previous output directory")
def test_reject_previous_run_before_launch(tmp_path, monkeypatch):
    # A private empty test directory and intercept both destructive operations.
    previous = tmp_path / "sealed"
    previous.mkdir()
    backend = Go2X5SocketBackend(
        Go2X5SocketConfig(tmp_path, tmp_path, tmp_path, tmp_path, previous)
    )

    def forbidden(*args, **kwargs):
        pytest.fail("attempted deletion or launch")

    with monkeypatch.context() as patch:
        patch.setattr("shutil.rmtree", forbidden)
        patch.setattr("subprocess.Popen", forbidden)
        with pytest.raises((ValueError, FileExistsError)):
            backend.reset()
    assert previous.is_dir()
