"""CPU-only, local SEQPACKET. No SDK, controller or native plant."""

import json
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from research.r35b.b13_gates import gate_evidence, verify_gates
from rua.backends import system0
from rua.harness.mobile import primitive
from rua.harness.receipts import Withdrawn

from .test_arbitration import arm, open_link, packet, publish, sample


@contextmanager
def link(directory, scheduler="R1"):
    s, peer = open_link(directory, scheduler=scheduler)
    try:
        s.bind("synthetic")
        publish(s, peer, sample(0))
        yield s, peer
    finally:
        s.close()
        peer.close()


def restored(s):
    payload = gate_evidence(s)
    for name in ("rows", "decisions", "sent", "withdrawn", "revocation"):
        payload[name] = getattr(s, name)
    return SimpleNamespace(**json.loads(json.dumps(payload, allow_nan=False)))


@pytest.mark.parametrize("op", [1, 3, 4])
@pytest.mark.parametrize(
    "change,failed",
    [
        ((28, 14), "feet"),
        ((38, 1), "walking"),
        ((45, 54), "settled"),
        ((43, 0.035), "speed"),
        ((41, -0.08), "yaw_rate"),
    ],
)
def test_every_command_rechecks_stance(tmp_path, op, change, failed):
    with link(tmp_path) as (s, peer):
        s.propose(s.observe(), arm(), "arm")
        packet(peer)
        publish(s, peer, sample(1, active=1001))
        s._wait_before_write = lambda: publish(s, peer, sample(3, active=1001, change=change))
        with pytest.raises(Withdrawn, match="stance"):
            s.propose(s.observe(), arm(1002) if op == 1 else primitive(op, 1002, 1), "next")
        result = verify_gates(restored(s))
        assert result["gaps"] == 1 and result["withdrawn"] == 1
        gate = result["votes"][-1]
        assert gate["stance_failed"] == [failed] and gate["reason"] == "stance"
        assert gate["prior_seen"] and gate["seen_tick"] == 1


@pytest.mark.parametrize("scheduler", ["R0", "R1"])
@pytest.mark.parametrize("busy,expected", [(0, "selection_unobserved"), (1, "arm_busy")])
def test_same_previous_latest_as_next_proposal(tmp_path, scheduler, busy, expected):
    with link(tmp_path, scheduler) as (s, peer):
        s._wait_before_write = lambda: publish(s, peer, sample(5, active=1001))
        s.propose(s.observe(), arm(), "first")
        packet(peer)
        # Receiving a matching active ID before this write cannot attest selection.
        s._wait_before_write = lambda: publish(s, peer, sample(9, active=999, busy=busy))
        if scheduler == "R1":
            with pytest.raises(Withdrawn, match=expected):
                s.propose(s.observe(), arm(1002), "second")
        else:
            s.propose(s.observe(), arm(1002), "second")
            packet(peer)
        result = verify_gates(restored(s))
        v = result["votes"][1]
        assert (v["proposal_tick"], v["latest_tick"], v["prior_id"], v["prior_seen"]) == (
            5,
            9,
            1001,
            False,
        )
        assert v["r0"] == "allow" and v["r1"] == expected and v["reason"] == v[scheduler.lower()]
        assert (1002 in s.sent) == (scheduler == "R0")


@pytest.mark.parametrize(
    "field",
    [
        "owner",
        "locked",
        "arrival_ns",
        "visible_ns",
        "authorized",
        "prior_id",
        "prior_seen",
        "seen_tick",
        "stance_failed",
        "reason",
        "r0",
        "r1",
        "packet_sha256",
        "latest_tick",
        "ambient",
    ],
)
def test_first_corrupt_vote_is_fatal_even_when_unsent(tmp_path, field):
    with link(tmp_path) as (s, peer):
        s._wait_before_write = lambda: publish(s, peer, sample(10, busy=1))
        with pytest.raises(Withdrawn):
            s.propose(s.observe(), arm(), "x")
        copy = restored(s)
        assert verify_gates(copy)["votes"][0]["reason"] == "arm_busy"
        if field == "ambient":
            copy.visibility_ns[-1] = copy.checks["1001"]["gate_ns"] + 1
        else:
            copy.checks["1001"][field] = "forged"
        with pytest.raises(ValueError):
            verify_gates(copy)


@pytest.mark.parametrize(
    "op,expected",
    [
        (1, "feedback_stalled"),
        (3, "feedback_stalled"),
        (4, "feedback_stalled"),
        (5, "feedback_stalled"),
        (2, "allow"),
    ],
)
def test_silent_peer_distinct_from_capture_age(tmp_path, monkeypatch, op, expected):
    with link(tmp_path) as (s, peer):
        row = s.observe()
        gate = s.observed[-1][2] + 101_000_000
        monkeypatch.setattr(system0, "time", SimpleNamespace(monotonic_ns=lambda: gate))
        cmd = arm() if op == 1 else primitive(op, 1001, 1, duration=0.2 if op == 5 else 0.0)
        if op == 2:
            s.propose(row, cmd, "cancel")
            packet(peer)
        else:
            with pytest.raises(Withdrawn, match=expected):
                s.propose(row, cmd, "stalled")
        v = verify_gates(restored(s))["votes"][0]
        assert v["reason"] == expected and v["sensor_age_ms"] == 0 and v["frame_advance_ms"] == 0


@pytest.mark.parametrize(
    "change,reason",
    [
        ((2, 0.92), "stale_capture"),
        ((5, 2), "invalid_epoch"),
        ((4, 3), "invalid_mode"),
        ((29, 1), "protected"),
        (None, "deadline"),
    ],
)
def test_independent_refusal_and_protection(tmp_path, change, reason):
    with link(tmp_path) as (s, peer):
        s._wait_before_write = lambda: publish(
            s, peer, sample(4200 if not change else 1, change=change)
        )
        with pytest.raises(Withdrawn, match=reason):
            s.propose(s.observe(), arm(), "x")
        assert verify_gates(s)["votes"][0]["reason"] == reason


def test_revocation_and_limited_new_writer(tmp_path):
    with link(tmp_path) as (s, peer):
        s._wait_before_write = s.request_fence
        with pytest.raises(Withdrawn, match="owner_fenced"):
            s.propose(s.observe(), arm(), "x")
        s.fence(primitive(5, 1002, 1, duration=0.3))
        s._wait_before_write = lambda: None
        for tick, op, epoch in ((1, 2, 1), (2, 4, 2)):
            publish(s, peer, sample(tick, epoch=epoch))
            s.propose(s.observe(), primitive(op, 1002 + tick, epoch), "stop")
            packet(peer)
        copy = restored(s)
        result = verify_gates(copy)
        assert [v["reason"] for v in result["votes"]] == ["owner_fenced", "allow", "allow"]
        copy.revocation["denied_id"] = 1003
        with pytest.raises(ValueError):
            verify_gates(copy)


@pytest.mark.parametrize("after_send", [False, True])
def test_transport_interrupted(tmp_path, after_send):
    with link(tmp_path) as (s, peer):

        def disconnect(raw):
            if after_send:
                s.dispatch_callback(raw)
            raise TimeoutError

        s.host = SimpleNamespace(owner="direct", submit=disconnect)
        with pytest.raises(TimeoutError):
            s.propose(s.observe(), arm(), "x")
        result = verify_gates(restored(s))
        assert result["unknown"] == 1 and result["sent"] == int(after_send)
        assert result["votes"][0]["reason"] == ("allow" if after_send else "no_callback")


def test_clock_regression_and_nonvisible_arrival(tmp_path):
    with link(tmp_path) as (s, peer):
        sample0 = s.observe()
        s.propose(sample0, arm(), "x")
        packet(peer)
        publish(s, peer, sample(2, active=1001))
        # Raw arrival at receiver before write, delivery into the lock after write.
        obj = restored(s)
        t = obj.checks["1001"]["gate_ns"]
        obj.rows[-1][1] = t - 1
        assert verify_gates(obj)["votes"][0]["latest_tick"] == 0
        obj.visibility_ns[-1] = t - 2
        with pytest.raises(ValueError):
            verify_gates(obj)
        obj = restored(s)
        obj.checks["1001"]["wait_start_ns"] = t + 1
        with pytest.raises(ValueError):
            verify_gates(obj)
