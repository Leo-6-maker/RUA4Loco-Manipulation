import socket
import struct
from concurrent.futures import ThreadPoolExecutor

import pytest

from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest, primitive
from rua.harness.receipts import Journal, Unresolved
from rua.harness.runtime import Runtime


def frame(tick=0, epoch=1, feet=15):
    row = [0.0] * 52
    row[:6] = [tick, 1 + tick / 100, 1 + tick / 100, 0, 2, epoch]
    row[14] = row[48] = 1.0
    row[28] = feet
    row[45] = 55
    return tuple(row)


def test_journal_lost_ack_restart(tmp_path):
    path = tmp_path / "db"
    cmd = primitive(2, 1001, 1)
    sent = []

    def timeout():
        sent.append(cmd)
        raise TimeoutError

    kw = dict(owner="a", epoch=1, tick=4, send=timeout)
    j = Journal(path, "task")
    with pytest.raises(TimeoutError):
        j.issue(cmd, **kw)
    j.close()
    j = Journal(path, "task")
    for cid in (1001, 1002):
        with pytest.raises(Unresolved):
            j.issue(primitive(2, cid, 1), **kw)
    entries, unknown = j.reconcile([dict(id=1001, epoch=2, event="cancel", accepted=True)])
    assert (
        sent == [cmd]
        and entries[0]["received"]
        and entries[0]["state"] == "unknown"
        and not unknown
    )
    assert not j.reconcile([dict(id=1001, epoch=1, event="cancel", accepted=True)])[0][0][
        "received"
    ]
    j.close()


def test_duplicate_conflict_wrong_epoch_or_false_send(tmp_path):
    path = tmp_path / "db"
    j = Journal(path, "task")
    calls = []
    kw = dict(owner="a", epoch=1, tick=4, send=lambda: calls.append(1) or True)
    cmd = primitive(2, 1001, 1)
    assert j.issue(cmd, **kw) == "sent"
    assert j.issue(cmd, **kw) == "duplicate"
    for conflict in (primitive(4, 1001, 1), primitive(2, 1002, 0)):
        with pytest.raises(ValueError):
            j.issue(conflict, **kw)
    with pytest.raises(Unresolved):
        j.issue(primitive(4, 1002, 1), **{**kw, "send": lambda: False})
    assert calls == [1] and j.entries()[1]["state"] == "unknown"
    j.close()


class Policy:
    phase = "pick"
    walk_is_carry = False

    def __init__(self, _):
        pass

    def step(self, row):
        return primitive(1, 1001, int(row[5]), (0.01, 0.0, 0.0), 0.5)

    def summary(self):
        return dict(claimed_success=False, aborted=False)


def setup(tmp_path):
    sock, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    session = System0Session(sock, 12, tmp_path)
    task = Runtime.mobile(MobileRequest("t"), session, Policy)
    return session, peer, task


@pytest.mark.parametrize("problem", ["eof", "stop", "unsteady", "stale"])
def test_no_motion_on_bad_input(tmp_path, problem):
    session, peer, task = setup(tmp_path)
    with peer:
        row = list(frame(feet=0 if problem == "unsteady" else 15))
        if problem == "stop":
            row = [0.0] * 52
            row[29] = 1
        if problem == "stale":
            row[2] -= 0.026
        if problem != "eof":
            peer.send(struct.pack("<52d", *row))
        peer.shutdown(socket.SHUT_WR)
        result = task.run()
        assert result.status == ("safety" if problem == "stop" else "unknown")
        assert not result.verified and not session.sent
        if problem == "eof":
            assert task.reconcile(exit_code=0, score={}, receipts_ok=True).status == "unknown"
        session.close()
        assert not peer.recv(96)


def test_simultaneous_cancel_single_write_then_settle(tmp_path):
    session, peer, task = setup(tmp_path)
    with peer, ThreadPoolExecutor(4) as pool:
        assert all(pool.map(lambda _: task.cancel(), range(10)))
        for t in range(3):
            row = list(frame(t, epoch=1 if t == 0 else 2))
            if t == 1:
                row[45] = 54
            peer.send(struct.pack("<52d", *row))
        peer.shutdown(socket.SHUT_WR)
        result = task.run()
        assert task.run() == result and not task.cancel() and not result.verified
        assert [struct.unpack("<12d", peer.recv(96))[0] for _ in range(3)] == [2, 0, 4]
        assert task.trace[-1]["steps"] == 55
        assert (
            task.reconcile(
                exit_code=0,
                score=dict(safe=True, control_ok=True, hold_step=10, hold_frames=40, cancel_step=1),
                receipts_ok=True,
            ).status
            == "cancelled"
        )
        session.close()


def test_expired_callback_cannot_write(tmp_path):
    session, peer, _ = setup(tmp_path)
    with peer:
        with pytest.raises(PermissionError):
            session.dispatch_callback(bytes(96))
        session.close()
        assert peer.recv(96) == b""


@pytest.mark.parametrize(
    "bad", [{"goal_xy": (0, 0)}, {"max_retries": 4}, {"deadline_s": 43}, {"task_id": ""}]
)
def test_unvalidated_contract_rejected(bad):
    with pytest.raises(ValueError):
        MobileRequest(**{"task_id": "one", **bad})
