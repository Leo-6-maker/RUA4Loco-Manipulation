from dataclasses import replace
from math import sqrt

import pytest

from rua.evaluation.reach import same_time, score
from rua.skills.feedback_reach import Feedback, FeedbackReach, at, preview, transfer

M = (0.0, 0.0, 0.3, 0.0, 0.0, 0.0, 1.0)
G = (0.0, 0.0, 0.31, *M[3:])
OBS = Feedback(
    0.0,
    M,
    ((0.0, 2.0), (M, M)),
    2.0,
    0.0,
    0.0,
    "fixture",
    4,
    "world/gripper_center/xyzw",
    True,
    False,
    False,
    0,
    0.0,
)


def move(mm):
    return (0.0, 0.0, 0.3 + mm * 0.001, *M[3:])


def driver(**kw):
    options = dict(
        deadline=6.0, actions=2, angle=0.01, speed=0.006, acceleration=0.012, safe=lambda a, b: True
    )
    return FeedbackReach(G, **(options | kw))


def exact(p, m):
    return p.times, p.candidate


@pytest.mark.parametrize(
    ("args", "why"),
    [
        (dict(contact=True), "protection"),
        (dict(cancelled=True), "cancelled"),
        (dict(ready=False), "protection"),
        (dict(observation_age=0.101), "expired"),
        (dict(valid_until=-0.01), "expired"),
        (dict(policy_age=0.251), "expired"),
        (dict(frame="imu"), "authority"),
        (dict(owner=""), "authority"),
        (dict(consumed=1.0), "consumption"),
        (dict(window=((1.0, 2.0), (M, M))), "reference coverage"),
        (dict(measured=G), "initial state"),
    ],
)
def test_reject_and_latch(args, why):
    d = driver()
    assert d.decide(replace(OBS, **args), exact) is None
    assert d.stop == why and d.decide(OBS, exact) is None


@pytest.mark.parametrize("gap", [-33.0, 0.0, 33.0])
@pytest.mark.parametrize("step", [-10.0, 10.0])
def test_teacher_anchors(gap, step):
    r = move(gap)
    p = preview(M, r, move(step), 0.0, 0.005, 1)
    assert p.candidate[0] == pytest.approx(r)
    assert p.candidate[-1][2] == pytest.approx(r[2] + 0.0005 * step)
    d = driver()
    assert (d.decide(replace(OBS, window=((0.0, 2.0), (r, r))), exact) is None) == bool(gap)


def test_full_preview_and_processed_envelope():
    r = move(7)
    d = driver()
    assert not d.decide(replace(OBS, window=((0.0, 2.0), (r, r))), exact)
    assert d.stop.startswith("envelope[") and d.stop != "envelope[0]"

    def bad(p, m):
        return p.times, (*p.candidate[:-1], move(15))

    d = driver()
    assert not d.decide(OBS, bad) and d.stop == "envelope[40]"
    d = driver()

    def rewritten(p, m):
        return p.times, (m, *p.candidate[1:])

    assert not d.decide(replace(OBS, window=((0.0, 2.0), (move(0.001),) * 2)), rewritten)
    assert d.stop == "binding"


def test_no_endpoint_or_cross_segment_interpolation():
    win = ((0.0, 2.0), (M, G))
    assert at(win, 1.0) == pytest.approx(move(5))
    assert driver().decide(replace(OBS, window=win), exact).reference == pytest.approx(M)
    with pytest.raises(ValueError):
        at(win, 2.001)
    assert same_time([(1, 3, 0), (2, 3, 4)], [(1.5, 1, 7)], 1, 1.5) == (0, 2, 7)
    assert same_time([(1, 3, 0), (2, 4, 4)], [(1.5, 1, 7)], 1, 1.5) == (0, None, 7)


def test_relative_rotation():
    q = sqrt(0.5)
    r = (*M[:3], q, 0.0, 0.0, q)
    desired = (*M[:3], 0.0, q, 0.0, q)
    assert transfer(M, r, desired)[3:] == pytest.approx([0.5] * 4)
    assert transfer(r, desired, r) == pytest.approx(desired)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        (dict(measured=M), "stalled"),
        (dict(measured=move(-1)), "diverging"),
        (dict(applied=0), "consumption"),
        (dict(consumed=0.0), "consumption"),
        (dict(generation=5), "changed owner"),
        (dict(window=((0.0, 2.0), (M, M))), "handoff"),
    ],
)
def test_actual_consumption(changes, reason):
    d = driver()
    p = d.decide(OBS, exact)
    o = replace(OBS, measured=move(5), t=2.0, consumed=2.0, applied=1, window=exact(p, M))
    assert d.decide(replace(o, **changes), exact) is None
    assert d.stop == reason


def test_budget_filter_and_duplicate():
    d = driver()
    p = d.decide(OBS, exact)
    assert d.distance == 0
    o = replace(OBS, t=1.0, consumed=1.0, applied=1, measured=move(2), window=exact(p, M))
    q = d.decide(o, exact)
    assert d.distance == pytest.approx(0.0025)
    assert q is None and d.stop == "derivatives"
    d = driver()
    p = d.decide(OBS, exact)
    o = replace(OBS, t=2.0, consumed=2.0, applied=1, measured=move(5), window=exact(p, M))
    assert d.decide(o, exact).command == 2
    assert d.decide(o, exact) is None and d.stop == "consumption"


@pytest.mark.parametrize(
    "limits",
    [
        dict(angle=None),
        dict(deadline=1.0),
        dict(actions=0),
        dict(speed=0.001),
        dict(acceleration=0.002),
        dict(safe=lambda a, b: False),
    ],
)
def test_limits(limits):
    d = driver(**limits)
    assert d.decide(OBS, exact) is None and d.stop


def test_no_success_on_transient_or_missing_adoption():
    data = [
        dict(
            sim=i / 100,
            tcp=G if i else M,
            task=G if i else M,
            supported=True,
            safety=False,
            contact=False,
            applied=1 if i < 2 else 2,
            received=True,
            matched=True,
            integrated=True,
        )
        for i in range(103)
    ]
    assert not score(data[:99], G, (0, 0, 1), 0.01)["passed"]
    assert score(data, G, (0, 0, 1), 0.01)["passed"]
    data[-1]["integrated"] = False
    with pytest.raises(ValueError, match="adoption"):
        score(data, G, (0, 0, 1), 0.01)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("applied", 3, "sequence"),
        ("applied", 0, "lost application"),
        ("safety", True, "unsafe"),
        ("tcp", (*G[:3], 0.0, 0.6, 0.0, 0.8), "orientation"),
    ],
)
def test_invalid_tail(field, value, message):
    s = dict(
        sim=0.0,
        tcp=M,
        task=M,
        supported=True,
        safety=False,
        contact=False,
        applied=1,
        received=True,
        matched=True,
        integrated=True,
    )
    end = dict(s, sim=0.01)
    end[field] = value
    with pytest.raises(ValueError, match=message):
        score([s, end], G, (0.0, 0.0, 1.0), 0.01)


def test_replan_uses_feedback_not_absolute_repeat():
    a = driver()
    b = driver()
    p = a.decide(OBS, exact)
    b.decide(OBS, exact)
    o = replace(OBS, t=2.0, consumed=2.0, applied=1, measured=move(5), window=exact(p, M))
    q = a.decide(o, exact)
    z = b.decide(replace(o, measured=move(5.5)), exact)
    assert q.reference == z.reference
    assert q.step == pytest.approx(0.005) and z.step == pytest.approx(0.0045)
    assert z.candidate[-1] == pytest.approx(move(9.5))
    assert z.desired[-1] == pytest.approx(G)
