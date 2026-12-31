"""Deterministic CPU orderings. No sleeping, physical backend or external server."""

import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from rua.backends import system0
from rua.backends.admission import PriorArm, before_write, in_flight
from rua.backends.system0 import COMMAND, System0Session
from rua.harness.mobile import IDLE, MobileRequest, MobileTask, primitive
from rua.harness.receipts import Journal, Unresolved, Withdrawn

from .test_mobile import frame
from .test_xr import _command, _isolated_host


def arm(cid=1001, epoch=1):
    return primitive(1, cid, epoch, (0.01, 0.0, 0.0), 0.55)


def sample(tick, *, active=0, busy=0, epoch=1, change=None):
    row = list(frame(tick, epoch))
    row[6:8] = [active, busy]
    if change:
        i, v = change
        row[i] = v
    return tuple(row)


def test_delayed_selection_gap_and_epoch():
    cmd = arm(1002)
    old = PriorArm(1001, 1, 10)

    def check(r, p):
        return before_write(r, cmd, scheduler="R1", prior=p)

    # Same-tick and later uninformative frames cannot attest selection.
    for r in (sample(10, active=1001), sample(25, active=999)):
        with pytest.raises(Withdrawn, match="selection_unobserved"):
            check(r, old.observe(r))
        before_write(r, cmd, scheduler="R0", prior=old)
    busy = sample(11, active=1001, busy=1)
    selected = old.observe(busy)
    with pytest.raises(Withdrawn, match="arm_busy"):
        check(busy, selected)
    check(sample(12, active=1001), selected)
    check(sample(20, active=1001), old.observe(sample(20, active=1001)))
    before_write(busy, primitive(3, 1002, 1), scheduler="R1", prior=old)
    after = sample(12, epoch=2)
    with pytest.raises(Unresolved, match="epoch"):
        check(after, selected)
    assert old.observe(after) is None
    before_write(after, arm(1002, 2), scheduler="R1", prior=old)


def open_link(tmp_path, *, scheduler="R1"):
    sock, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    peer.settimeout(3)
    s = System0Session(sock, 11, tmp_path, async_rt=True, scheduler=scheduler)
    return s, peer


def feed(peer, row):
    assert peer.send(struct.pack("<52d", *row)) == 416


def publish(s, peer, row):
    feed(peer, row)
    with s.cv:
        assert s.cv.wait_for(lambda: s.rows and s.rows[-1][0][0] == row[0], timeout=3)


def packet(peer):
    return COMMAND.unpack(peer.recv(COMMAND.size))


@pytest.mark.parametrize("scheduler", ["R0", "R1"])
@pytest.mark.parametrize(
    "label,change",
    [
        ("stance", (28, 14)),
        ("stance", (45, 54)),
        ("stance", (43, 0.035)),
        ("stance", (41, 0.08)),
        ("stance", (38, 1)),
        ("mode", (4, 3)),
        ("epoch", (5, 2)),
        ("protected", (29, 1)),
        ("stale_capture", (2, 0.9)),
        ("deadline", None),
        ("invalid", (7, 2)),
    ],
)
def test_last_frame_replaces_authorized_snapshot(tmp_path, scheduler, label, change):
    s, peer = open_link(tmp_path, scheduler=scheduler)
    with peer:
        s.bind("fresh")
        feed(peer, sample(0))
        row = s.observe()
        later = sample(4200 if change is None else 10, change=change)
        s._wait_before_write = lambda: publish(s, peer, later)
        with pytest.raises(Withdrawn, match=label):
            s.propose(row, arm(), "x")
        assert not s.sent and s.journal.entries()[0]["state"] == "withdrawn"
        s.close()
        assert not peer.recv(96)


class Mutable:
    walk_is_carry = False

    def __init__(self, _):
        self.phase = "before"
        self.cid = 1000
        self.last_cmd_tick = -100
        self.sub_iters = self.recovery_attempts = self.carry_lost_ticks = 0
        self.log = []

    def step(self, r):
        self.carry_lost_ticks += 1
        if r[7] or self.phase == "after":
            return IDLE
        self.phase = "after"
        self.last_cmd_tick = int(r[0])
        self.sub_iters += 1
        self.recovery_attempts += 1
        self.log.append([r[0]])
        self.cid += 1
        return arm(self.cid)

    def summary(self):
        return dict(claimed_success=False)


@pytest.mark.parametrize("cancel", [False, True])
def test_authorized_unwritten_and_redecision(tmp_path, cancel):
    s, peer = open_link(tmp_path)
    t = MobileTask(MobileRequest("task"), s, Mutable)
    entered, release = threading.Event(), threading.Event()
    consumed = threading.Event()
    s._idle = consumed.set

    def pause():
        entered.set()
        assert release.wait(4)

    s._wait_before_write = pause
    with peer, ThreadPoolExecutor(2) as pool:
        running = pool.submit(t.run)
        feed(peer, sample(0))
        assert entered.wait(3)
        assert s.journal.entries()[0]["state"] == "pending"
        assert t.policy.phase == "before" and t.policy.cid == 1000
        publish(s, peer, sample(11, busy=1))
        if cancel:
            assert pool.submit(t.cancel).result(2)
            assert s.revocation["prior_ids"] == []
        s._wait_before_write = lambda: None
        release.set()
        if cancel:
            assert packet(peer)[:3] == (2, 1003, 1)
            feed(peer, sample(12, epoch=2))
            assert packet(peer)[:3] == (4, 1004, 2)
        else:
            # Wait until tick 11 has been consumed without issuing an action.
            # It remains the only available feedback until a fresh idle row.
            assert consumed.wait(3)
            assert s.checks[1001]["frame_advance_ms"] == 110
            assert s.checks[1001]["sensor_age_ms"] == 0
            feed(peer, sample(12))
            assert packet(peer)[:3] == (1, 1002, 1)
        peer.shutdown(socket.SHUT_WR)
        assert not running.result(3).verified
        p = t.policy
        assert p.sub_iters == p.recovery_attempts == int(not cancel)
        assert (p.last_cmd_tick, p.log, p.phase) == (
            (-100, [], "before") if cancel else (12, [[12]], "after")
        )
        assert p.carry_lost_ticks == (1 if cancel else 3)
        assert t.trace[0]["reason"] == ("owner_fenced" if cancel else "arm_busy")
        assert s.journal.entries()[0]["state"] == "withdrawn"
        assert 1001 not in s.sent
        s.close()


@pytest.mark.parametrize("point", ["write", "sent", "received", "lost_ack"])
@pytest.mark.parametrize("cancel", [False, True])
def test_in_flight_orders(tmp_path, monkeypatch, point, cancel):
    s, peer = open_link(tmp_path)
    entered, proceed, requested = threading.Event(), threading.Event(), threading.Event()
    clock = threading.local()
    original = system0.os.write

    def now():
        v = time.monotonic_ns()
        if getattr(clock, "cancelling", False):
            requested.set()
        return v

    def write(fd, data):
        if fd == s.channel.fileno() and point == "write" and COMMAND.unpack(data)[1] == 1001:
            entered.set()
            assert proceed.wait(4)
        return original(fd, data)

    def fence():
        clock.cancelling = True
        s.request_fence()

    def lose_ack(raw):
        assert s._write(raw)
        entered.set()
        assert proceed.wait(4)
        raise TimeoutError("lost ACK")

    monkeypatch.setattr(system0, "time", SimpleNamespace(monotonic_ns=now))
    monkeypatch.setattr(system0.os, "write", write)
    with peer, ThreadPoolExecutor(2) as pool:
        s.bind("fence")
        if point == "lost_ack":
            # Fault only in a CPU transport double, after the actual local socket write.
            s.host = SimpleNamespace(owner="direct", submit=lose_ack)
        feed(peer, sample(0))
        row = s.observe()
        work = pool.submit(s.propose, row, arm(), "moving")
        if point in ("write", "lost_ack"):
            assert entered.wait(3)
        else:
            work.result(3)
        rx = {}

        def receive():
            assert packet(peer)[:3] == (1, 1001, 1)
            rx[1001] = time.monotonic_ns()

        if point == "received":
            receive()
        if cancel:
            boundary = pool.submit(fence)
            assert requested.wait(2)
            if point != "write":
                boundary.result(2)
        proceed.set()
        if point == "lost_ack":
            with pytest.raises(TimeoutError):
                work.result(3)
            s.host = None
            s.journal.close()
            s.journal = Journal(tmp_path / "receipts.sqlite", s.session_id)
            assert s.journal.entries()[0]["state"] == "unknown"
            for cid in (1001, 1002):
                with pytest.raises(Unresolved):
                    s.journal.issue(
                        arm(cid),
                        owner="direct",
                        epoch=1,
                        tick=1,
                        send=lambda: pytest.fail("blind replay"),
                    )
        else:
            work.result(3)
        if cancel:
            boundary.result(3)
        if not rx:
            receive()
        applied = {1001: time.monotonic_ns()}
        entries, extra = s.journal.reconcile(
            [dict(id=1001, event="submit", accepted=True, epoch=1)]
        )
        assert not extra and entries[0]["received"]
        if cancel:
            rev = s.revocation
            assert rev["prior_ids"] == [1001] and rev["requested_ns"] <= rev["fence_ns"]
            assert s.sent[1001]["end_ns"] <= rev["fence_ns"]
            if point == "write":
                assert s.sent[1001]["send_ns"] <= rev["requested_ns"] <= s.sent[1001]["end_ns"]
            expected = "received_unapplied" if point == "received" else "sent_unreceived"
            assert in_flight(s.sent, rev["fence_ns"], rx, applied) == {1001: expected}
            s.fence(primitive(5, 1002, 1, (0.01, 0.0, 0.0), 0.3))
            feed(peer, sample(1))
            s.propose(s.observe(), primitive(2, 1003, 1), "cancel")
            assert packet(peer)[:3] == (2, 1003, 1)
            feed(peer, sample(2, epoch=2))
            s.propose(s.observe(), primitive(4, 1004, 2), "release")
            assert packet(peer)[:3] == (4, 1004, 2)
            assert all(
                s.sent[e["request"]]["send_ns"] < rev["fence_ns"]
                for e in s.journal.entries()
                if e["owner"] == "direct"
            )
            feed(peer, sample(3, epoch=2))
            with pytest.raises((Unresolved, ValueError)):
                s.propose(s.observe(), arm(1005, 2), "forbidden")
        else:
            assert in_flight(s.sent, time.monotonic_ns(), rx, applied) == {1001: "applied"}
            assert not s.revocation
        s.close()
        assert not peer.recv(96)


def test_uncertain_clocks_are_not_filled_from_ack():
    writes = {7: dict(send_ns=20)}
    assert in_flight(writes, 25, {}, {}) == {7: "receipt_unknown"}
    assert in_flight(writes, 25, {7: 21}, {}) == {7: "received_application_unknown"}
    with pytest.raises(ValueError):
        in_flight(writes, 25, {7: 19}, {})


def test_busy_and_permanent_id_retirement(tmp_path):
    j = Journal(tmp_path / "journal", "s")

    def veto():
        raise Withdrawn("arm_busy")

    params = dict(owner="o", epoch=1, tick=0, send=lambda: True)
    with pytest.raises(Withdrawn):
        j.issue(arm(), **{**params, "send": veto})
    with pytest.raises(Unresolved):
        j.issue(arm(), **params)
    with pytest.raises(ValueError):
        j.issue(primitive(3, 1001, 1), **params)
    j.issue(arm(1002), **params)
    items, extra = j.reconcile([dict(id=1002, event="busy", accepted=False, epoch=1)])
    assert not extra and [e["disposition"] for e in items] == ["withdrawn", "rejected"]
    assert items[-1]["application"]["event"] == "busy" and not items[-1]["received"]
    j.close()


def test_xr_proven_veto_distinct_from_ambiguous_ack(monkeypatch):
    events = []

    def send(raw):
        events.append(raw)
        if len(events) == 1:
            raise Withdrawn("arm_busy")
        return True

    result = dict(completion="withdrawn")
    host, _, _ = _isolated_host(monkeypatch, send, receipt=result)
    with pytest.raises(Withdrawn):
        host.submit(_command())
    result.clear()
    assert host.submit(_command(8)) and events == [_command(), _command(8)]
    assert not host.evidence["requests"][0]["sent"]
    assert host.evidence["requests"][1]["sent"]


def test_sync_does_not_opt_in_to_r1(tmp_path):
    with pytest.raises(ValueError):
        System0Session(None, 1, tmp_path, scheduler="R1")


@pytest.mark.parametrize(
    "bad",
    [
        dict(completion="commands_sent"),
        dict(completion="withdrawn", correlated=False),
        dict(completion="withdrawn", states=["failed"], terminal="failed"),
    ],
)
def test_veto_never_reopens_after_ambiguous_rpc(monkeypatch, bad):
    def send(raw):
        raise Withdrawn("arm_busy")

    host, _, failure = _isolated_host(monkeypatch, send, receipt=bad)
    with pytest.raises(failure):
        host.submit(_command())
    with pytest.raises(failure):
        host.submit(_command(8))
    assert len(host.evidence["requests"]) == 1


def test_runtime_cancel_during_lost_ack(tmp_path):
    s, peer = open_link(tmp_path)
    task = MobileTask(MobileRequest("pending"), s, Mutable)
    pending, finish = threading.Event(), threading.Event()

    # Only the original transport acknowledgement is lost. This is a
    # CPU double with real local writes and a verified authority transition.
    class Host:
        owner = "worker"
        denied = False

        def submit(self, raw):
            if self.denied:
                raise PermissionError("PERMISSION_DENIED")
            assert s.dispatch_callback(raw)
            if self.owner == "worker":
                pending.set()
                assert finish.wait(3)
                raise TimeoutError("missing acknowledgement")
            return True

        def revoke(self):
            self.denied = True

        def reauthorize(self):
            self.owner = "stop-worker"
            self.denied = False

    s.host = Host()
    with peer, ThreadPoolExecutor(2) as pool:
        work = pool.submit(task.run)
        feed(peer, sample(0))
        assert packet(peer)[:3] == (1, 1001, 1)
        assert pending.wait(3) and pool.submit(task.cancel).result(2)
        publish(s, peer, sample(1, active=1001, busy=1))
        finish.set()
        assert packet(peer)[:3] == (2, 1003, 1)
        feed(peer, sample(2, epoch=2))
        assert packet(peer)[:3] == (4, 1004, 2)
        peer.shutdown(socket.SHUT_WR)
        assert work.result(3).status == "unknown"
        assert [(r["owner"], r["state"]) for r in s.journal.entries()] == [
            ("worker", "unknown"),
            ("stop-worker", "sent"),
            ("stop-worker", "sent"),
        ]
        s.close()
        assert not peer.recv(96)


def test_recorded_loopback_veto_and_retirement():
    import hashlib
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    prev, cur = json.loads((root / "reports/r35b/b1/xr_veto.json").read_bytes())["attempts"]
    assert not prev["passed"] and prev["callbacks"] == [1]
    assert not prev["xr"]["requests"][1]["attempted"]
    for key, file in (("probe", "xr_veto_probe.py"), ("adapter", "xr.py")):
        assert (
            cur[key + "_sha256"]
            == hashlib.sha256((root / "research/r35b" / file).read_bytes()).hexdigest()
        )
    assert cur["passed"] and cur["callbacks"] == [1, 2, 4] and cur["memory_dispatches"] == [2, 4]
    assert cur["plant_starts"] == cur["physical_writes"] == 0
    one, two, three, four = cur["xr"]["requests"]
    assert one["completion"] == "withdrawn" and not one["sent"] and one["correlated"]
    assert one["owner"] == two["owner"] == three["owner"] != four["owner"]
    assert three["err_code"] == "PERMISSION_DENIED" and not three["attempted"]
