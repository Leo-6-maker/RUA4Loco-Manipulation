"""Causal packet tests. No middleware, actuators or state-changing physics."""

from dataclasses import replace

import pytest

from rua.harness.evidence import Journal
from rua.harness.finger import (
    FingerFrame,
    FingerWatch,
    action,
    assess_initial,
    execute,
    sequence_result,
)


def sample(n, position=0.003, **changes):
    """Two millisecond stream. Packet 2 closes from a previous opening."""
    f = FingerFrame(
        "e",
        n,
        10 + n * 0.002,
        2 + n * 0.002,
        2,
        2,
        int(n == 1),
        0.003,
        0.003,
        (position, position),
        0.001048 + position * 2,
        (0.0, 0.0),
        (0.0, 0.0),
        15,
        False,
        True,
        False,
        True,
        "empty",
    )
    return replace(f, **changes)


def initial():
    return sample(0, 0.040, packet=1, used=1, ack=0, target=0.040, drive=0.040)


def watch():
    return FingerWatch(action("e", 2, 0, 10), initial(), 10)


def run(items):
    w = watch()
    for f in items:
        w.feed(f, f.wall)
    return w


def test_exact_window_and_instant():
    w = run(sample(i) for i in range(1, 101))
    assert w.single.row == 1 and w.stable is None
    w.feed(sample(101), 10.202)
    assert w.stable.row == 101 and w.ack.row == 1 and w.motion.row == 1
    assert w.progress == "VERIFIED"


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        (dict(protected=True), "PROTECTION"),
        (dict(payload="unknown"), "UNKNOWN_PAYLOAD"),
        (dict(contact=True), "CONTACT"),
        (dict(standing=False), "UNSTABLE"),
        (dict(feet=7), "UNSTABLE"),
        (dict(owner=False), "OWNERSHIP_LOST"),
        (dict(episode="wrong"), "IDENTITY"),
        (dict(used=1), "WRONG_RECEIPT"),
        (dict(velocity=(0.1, 0.0)), "SPEED"),
        (dict(effort=(8.01, 0.0)), "FORCE"),
        (dict(sim=1.99), "CLOCK"),
        (dict(enc=(0.003, 0.040)), "ASYMMETRY"),
        (dict(gap=0.018), "MAPPING"),
        (dict(gap=float("nan")), "INVALID"),
        (dict(ack=-2), "WRONG_RECEIPT"),
    ],
)
def test_bad_feedback(mutation, reason):
    w = run([replace(sample(1), **mutation)])
    assert w.block == reason and not w.stable and not w.single


def test_echo_is_not_motion():
    w = run(sample(i, 0.040) for i in range(1, 150))
    assert w.ack and w.motion is None and w.single is None and not w.stable


def test_no_credit_for_duplicates_missing_or_flythrough():
    trace = [sample(i) for i in range(1, 102)]
    w = run([replace(x, sim=2.002) for x in trace])
    assert not w.stable
    for interrupted in [
        trace[:50] + trace[51:],
        trace[:40] + trace[75:],
        [trace[0]] + [sample(i, 0.015) for i in range(2, 100)] + trace[99:],
    ]:
        w = run(interrupted)
        assert w.single and not w.stable
    w = run(trace[:50] + [trace[1]])
    assert w.block == "CLOCK"


def test_protection_at_decisive_frame():
    w = run([sample(i) for i in range(1, 101)] + [sample(101, protected=True)])
    assert w.block == "PROTECTION" and not w.stable


def test_replay_idempotent_and_late_slip():
    w = run(sample(i) for i in range(1, 102))
    w.feed(sample(102, 0.008), 10.204)
    assert w.stable and w.progress == "LOST"
    assert not w.allow(sample(102, 0.008), 10.204, reported=True)


def test_future_independence():
    common = [sample(i) for i in range(1, 88)]
    a, b = run(common), run(common)
    before = (a.single, a.stable, a.progress)
    assert before == (b.single, b.stable, b.progress)
    for i in range(88, 114):
        a.feed(sample(i), 10 + i * 0.002)
        b.feed(sample(i, 0.025), 10 + i * 0.002)
    assert a.stable and not b.stable and a.single == b.single == before[0]


def test_initial_validation_noop():
    ready = sample(0, packet=1, used=1, ack=0)
    assert assess_initial(action("e", 2, 0, 10), ready, 10) == "ALREADY_SATISFIED"


class Fake:
    """Simulation-free skill service for exception and idempotency tests."""

    is_fixture = True

    def __init__(self):
        self.time = 10.0
        self.calls = self.reads = 0
        self.reply = initial()

    def now(self):
        return self.time

    def reread(self):
        self.reads += 1
        return self.reply

    def start(self, request):
        self.calls += 1

    def stream(self):
        for i in range(1, 102):
            f = replace(sample(i), row=i + self.reads)
            self.time = f.wall
            yield f, i >= 76


@pytest.mark.parametrize(
    ("age", "mode", "expected", "reads", "sent"),
    [
        (0, "normal", "OK", 0, 1),
        (0, "allow", "OK", 0, 1),
        (0.35, "none", "STALE_OBSERVATION", 0, 0),
        (0.35, "allow", "OK", 1, 1),
        (0.35, "still_old", "STALE_OBSERVATION", 1, 0),
        (0.35, "unknown", "UNKNOWN_PAYLOAD", 0, 0),
        (0.35, "late", "TIMEOUT", 1, 0),
        (0.35, "bad_next", "PROTECTION", 1, 0),
        (0.35, "no_next", "NO_EVIDENCE", 1, 0),
    ],
)
def test_pre_dispatch_recovery(tmp_path, age, mode, expected, reads, sent):
    port = Fake()
    a = replace(initial(), wall=10 - age, sim=2 - age)
    if age:
        port.reply = replace(initial(), row=1)
    if mode == "unknown":
        a = replace(a, payload="unknown")
    if mode == "still_old":
        port.reply = a
    if mode == "late":

        def expired():
            port.time = 12.201
            port.reads += 1
            return replace(initial(), row=1)

        port.reread = expired
    if mode == "bad_next":
        port.reply = replace(port.reply, protected=True)
    if mode == "no_next":
        port.reply = None
    j = Journal(tmp_path / "journal")
    req = action("e", 2, a.row, 10)
    result = execute(j, req, port, a, previous_verified=True, reread=mode not in ("none", "normal"))
    assert result.reason == expected and port.calls == sent and port.reads == reads
    assert execute(j, req, port, a, previous_verified=True) == result
    assert port.calls == sent
    assert execute(j, replace(req, deadline=20), port, a, previous_verified=True) == "CONFLICT"
    j.db.close()


def test_no_successor_without_parent_or_ack(tmp_path):
    p = Fake()
    j = Journal(tmp_path / "journal")
    q = action("e", 2, 0, 10)
    assert execute(j, q, p, initial(), previous_verified=False).reason == "MISSING_PARENT"
    assert not p.calls
    j.db.close()


def test_uncertain_dispatch_keeps_latch(tmp_path):
    db = tmp_path / "flight"
    j = Journal(db)
    p = Fake()

    def crash(req):
        p.calls += 1
        raise OSError("no response")

    p.start = crash
    assert (
        execute(j, action("e", 2, 0, 10), p, initial(), previous_verified=True).reason
        == "UNCONFIRMED"
    )
    j.db.close()
    other = Journal(db)
    assert other.claim(action("e", 3, 0, 10)) == "RECONCILE"
    assert p.calls == 1
    other.db.close()


def test_exit_still_required():
    r = sequence_result([True, True, True], exit_clean=False)
    assert r["sequence_complete"] and not r["episode_success"]
    assert not sequence_result([True, False, True], exit_clean=True)["episode_success"]


def test_interruption_before_receipt_and_process_reopen(tmp_path):
    req = action("e", 2, 0, 10)
    j = Journal(tmp_path / "crash")
    assert j.claim(req) is None
    j.db.close()
    again = Journal(tmp_path / "crash")
    p = Fake()
    assert execute(again, req, p, initial(), previous_verified=True) == "RECONCILE"
    assert (
        execute(again, action("e", 3, 0, 10), p, initial(), previous_verified=True) == "RECONCILE"
    )
    assert not p.calls
    again.db.close()


def test_nonfinite_guard_must_be_recordable(tmp_path):
    p = Fake()
    j = Journal(tmp_path / "invalid")
    result = execute(
        j, action("e", 2, 0, 10), p, replace(initial(), gap=float("nan")), previous_verified=True
    )
    assert result.reason == "INVALID" and not p.calls
    j.db.close()


def test_no_replay_dispatch(tmp_path):
    p = Fake()
    p.is_fixture = False
    j = Journal(tmp_path / "readonly")
    with pytest.raises(ValueError, match="no approved"):
        execute(j, action("e", 2, 0, 10), p, initial(), previous_verified=True)
    assert p.calls == 0
    j.db.close()


def test_missing_interval_and_settle_again():
    w = run(sample(i) for i in [*range(1, 45), *range(47, 147)])
    assert w.single and not w.stable and w.skipped == 1
    w.feed(sample(147), 10 + 0.294)
    assert w.stable and w.stable.row == 147


def test_old_receipt_is_not_new():
    w = run([replace(sample(1), packet=1, used=1)])
    assert w.block == "WRONG_RECEIPT"


def test_no_already_satisfied_publication(tmp_path):
    p = Fake()
    j = Journal(tmp_path / "no-op")
    a = sample(0, packet=1, used=1, ack=0)
    result = execute(j, action("e", 2, 0, 10), p, a, previous_verified=True, reread=True)
    assert result.reason == "ALREADY_SATISFIED" and p.calls == p.reads == 0
    j.db.close()


def test_never_use_stale_start():
    w = FingerWatch(action("e", 2, 0, 10), replace(initial(), wall=9.86), 10)
    for n in range(1, 102):
        w.feed(sample(n), sample(n).wall)
    assert w.block == "STALE_OBSERVATION" and not w.stable


def test_report_must_be_true_not_nonempty(tmp_path):
    p = Fake()
    packets = p.stream
    p.stream = lambda: ((f, "ERROR") for f, _ in packets())
    j = Journal(tmp_path / "err")
    result = execute(j, action("e", 2, 0, 10), p, initial(), previous_verified=True)
    assert not result.advance
    assert j.claim(action("e", 3, 0, 10)) == "RECONCILE"
    j.db.close()


def test_wrong_initial_cannot_feed_judge():
    w = FingerWatch(action("e", 2, 0, 10), replace(sample(0, 0.037), packet=1, used=1), 10)
    for n in range(1, 102):
        w.feed(sample(n), sample(n).wall)
    assert w.block == "WRONG_INITIAL" and not w.stable


def test_limits_come_from_frozen_skill():
    import json
    from pathlib import Path

    from rua.harness import finger as f

    root = Path("configs/experiments")
    r7 = json.loads((root / "SYS0_R7.json").read_text())["action"]
    original = json.loads((root / "SYS0.json").read_text())
    rv = original["receiver"]
    assert tuple(r7["targets_m"]) == f.TARGETS == (rv["open_m"], rv["closed_m"], rv["open_m"])
    assert f.GAP == r7["max_sample_gap_s"] == original["task"]["max_gap_s"]
    assert f.FRESH == rv["fresh_s"] == r7["fresh_s"]
    assert f.WAIT == r7["study_dwell_s"] > rv["settle_s"] == r7["provider_dwell_s"]
    assert f.BASE == r7["base_aperture_m"]
    assert f.LIMIT == r7["per_command_s"] == rv["stage_timeout_wall_s"]
    assert f.TOL == rv["aperture_error_m"] == r7["tolerance_m"]


@pytest.mark.parametrize(
    ("stale", "read", "fault", "sent", "verified"),
    [
        (False, True, None, 3, 3),
        (True, False, None, 0, 0),
        (True, True, None, 3, 3),
        (False, False, 1, 1, 0),
        (False, False, 2, 2, 1),
        (False, False, 3, 3, 2),
    ],
)
def test_fixture_sequence_tmp(tmp_path, stale, read, fault, sent, verified):
    from rua.evaluation.finger_fixture import Fixture
    from rua.harness.finger import fixture_sequence

    p = Fixture(stale=stale, interrupted=fault)
    j = Journal(tmp_path / "episode")
    res = fixture_sequence(j, p, stance_verified=True, reread=read)
    assert len(p.calls) == sent and p.reads == int(stale and read)
    assert sum(v.advance for v in res) == verified
    assert [v.allowed_next[0] for v in res if v.advance] == ["CLOSE", "REOPEN", "EXIT"][:verified]
    assert all(v.remaining_budget > 0 for v in res)
    assert all(
        p.calls[i].parent == p.calls[i - 1].request and res[i - 1].advance for i in range(1, sent)
    )
    assert all(p.history[2 * i][2] >= res[i - 1].decided for i in range(1, sent))
    j.db.close()
