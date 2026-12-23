"""Inert calls at the actual one-use decision function, with counts checked after faults."""

import runpy
from pathlib import Path

import pytest

mod = runpy.run_path(str(Path(__file__).parents[2] / "scripts/r14_ready.py"))
Startup = mod["Startup"]
INIT = b"[INFO] [FSM] Set initial state: RLFSMStatePassive\n"
ENTER = b"[NOTE] [FSM] Switch from RLFSMStatePassive to RLFSMStateGetUp\n[NOTE] [FSM] Active state: RLFSMStateGetUp\n"
PRE = b"[INFO] Pre Getting up completed\n"
END = b"100.00% - Getting up\r\x1b[K\x1b[0;37m[INFO]   \x1b[0m Getting up completed\r\n"
RL = b"[NOTE] [FSM] Switch from RLFSMStateGetUp to RLFSMStateRLLocomotion\n[INFO] Successfully loaded Torch model: /go2_x5/N1_s29_175632/policy.pt\n[NOTE] [FSM] Active state: RLFSMStateRLLocomotion\n"


def fixture(raw=END):
    g = Startup("new")
    g.feed("new", 0, INIT, 0)
    g.arm(0.1, 15)
    g.feed("new", len(INIT), ENTER + PRE, 2)
    for b in raw:
        g.feed("new", g.offset, bytes([b]), 3.5)
    return g, dict(
        generation="new",
        mode="DAMPING",
        leg_rl=0,
        idle=True,
        protected=True,
        support=15,
        exclusive=True,
        source_fresh=True,
        max_age=0.1,
        times=[3.51, 3.51],
    )


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        END[:-1],
        b"100.00% - Getting up\n",
        b"echo [INFO] Getting up completed\n",
        b"[INFO] Getting up completed later\n",
    ],
)
def test_no_early_submit(raw):
    g, sample = fixture(raw)
    calls = []
    with pytest.raises(RuntimeError, match="incomplete"):
        g.release(lambda: sample, lambda: None, lambda: calls.append("1"), lambda: 3.52)
    assert not calls and g.done is None


@pytest.mark.parametrize(
    "fault,reason",
    [
        ({"generation": "old"}, "generation"),
        ({"support": 14}, "support"),
        ({"protected": False}, "protection"),
        ({"times": [3.1]}, "stale"),
        ({"idle": False}, "conflict"),
        ({"leg_rl": 1}, "conflict"),
        ({"source_fresh": False}, "producer age"),
        ({"exclusive": False}, "ownership"),
        ({"times": [3.49]}, "post-event"),
    ],
)
def test_changed_at_commit(fault, reason):
    g, f = fixture()
    calls = []
    with pytest.raises(RuntimeError, match=reason):
        g.release(lambda: f, lambda: f.update(fault), lambda: calls.append(1), lambda: 3.52)
    assert not calls and g.consumed


@pytest.mark.parametrize(
    "epoch,offset,raw",
    [
        ("old", 0, END),
        ("new", -1, b""),
        ("new", 0, END),
        ("new", 0, ENTER),
        ("new", 0, b"[ERROR] Getting up completed\n"),
    ],
)
def test_invalidated(epoch, offset, raw):
    g, f = fixture()
    calls = []
    with pytest.raises(RuntimeError):
        g.feed(epoch, g.offset + offset, raw, 3.51)
    with pytest.raises(RuntimeError):
        g.release(lambda: f, lambda: None, lambda: calls.append(1), lambda: 3.52)
    assert not calls and g.failed


def test_absolute_deadline():
    g, f = fixture()
    calls = []
    with pytest.raises(RuntimeError, match="deadline"):
        g.release(lambda: f, lambda: None, lambda: calls.append(1), lambda: 15.1)
    assert not calls


def test_no_reissue_and_no_fallback():
    g, f = fixture()
    calls = []

    def send():
        g.release(lambda: f, lambda: None, lambda: calls.append(1), lambda: 3.52)

    send()
    with pytest.raises(RuntimeError, match="consumed"):
        send()
    assert calls == [1]
    g.feed("new", g.offset, RL, 4)
    assert not g.active(4, 0, 3, True) and not g.active(4, 1, 0, True)
    assert g.active(4, 1, 3, True)
    with pytest.raises(RuntimeError):
        g.feed("new", g.offset, b"[NOTE] [FSM] Active state: RLFSMStatePassive\n", 4.1)
    with pytest.raises(RuntimeError):
        g.active(4.1, 1, 3, True)


def test_lost_receipt():
    g, f = fixture()
    calls = []

    def lost():
        calls.append(1)
        raise TimeoutError

    with pytest.raises(TimeoutError):
        g.release(lambda: f, lambda: None, lost, lambda: 3.52)
    with pytest.raises(RuntimeError):
        g.release(lambda: f, lambda: None, lost, lambda: 3.53)
    assert calls == [1]
