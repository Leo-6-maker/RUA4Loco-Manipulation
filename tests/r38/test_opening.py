"""B changes only a pending natural opening. No plants or authorization."""

import pytest

from research.r36b.g1.probes import commit, publish, step
from research.r37.probes import example
from research.r38.opening import Opening, cue
from rua.harness.mobile import MobileRequest


def start(prior=0, *, dual=3, height=0.530, held=False):
    m = Opening(MobileRequest("B_CPU", goal_xy=(0.425, 0.9)))
    m._last = (97, 0.97, 1)
    m._model._go("DESCEND_PLACE", 85)
    _, r = example("stall")
    r[10] = 0.530
    r[32] = height
    r[36] = dual
    r[48:52] = (1.0, 0.0, 0.0, 0.0)
    publish(m, r, 99)
    if prior:
        m._wait_start = 100 - prior
        m._waits = prior
    p = step(m, r, 100, dropped=held)
    assert not p.cid and p.phase == "RELEASE"
    commit(m, p)
    return m, r


def test_strict_cue():
    assert not cue((2, 520), (3, 522), 5)
    assert cue((2, 520), (3, 522.001), 5)
    assert not cue((2, 524), (4, 516), 15)
    assert cue((2, 520), (3, 518), 5.001)


@pytest.mark.parametrize(
    "params", [dict(dual=1), dict(height=0.522), dict(held=True), dict(prior=17)]
)
def test_guard_or_insufficient_room(params):
    m, r = start(**params)
    p = step(m, r, 101)
    assert p.packet[0] == 3 and not m.forked


def test_two_publications_actual_next_op_does_not_deepen_or_spend_cid():
    m, r = start()
    p = step(m, r, 101)
    assert not p.cid and p.reason == "R38_WAIT_OPEN" and m.forked
    commit(m, p)
    entry = m.shadow[-1]
    assert entry["tick"] == 101 and entry["base_packet"][0] == 3 and not entry["actual_packet"][0]
    r[30] = 0.45
    p = step(m, r, 102)
    assert p.packet[0] == 3 and p.cid == 1001
    commit(m, p)
    assert m._model.phase_enter_tick == 100 and m.shadow[-1] == entry


def test_count_sources_including_skipped_opportunities():
    m, r = start()
    publish(m, r, 101)
    p = step(m, r, 102)
    assert p.packet[0] == 3 and not m.forked


@pytest.mark.parametrize("prior,end", [(0, 106), (15, 103)])
def test_shared_tick_cap_even_without_one_new_source(prior, end):
    m, r = start(prior)
    for t in range(101, end):
        p = step(m, r, t, dropped=True)
        assert not p.cid
        commit(m, p)
    p = step(m, r, end, dropped=True)
    assert p.packet[0] == 3 and p.cid == 1001


def test_changed_epoch_removes_cue():
    m, r = start()
    r[5] = 2
    p = step(m, r, 101)
    assert p.packet[0] == 3 and not m.forked


def test_no_delay_of_c2_opportunity():
    m = Opening(MobileRequest("B_CPU", goal_xy=(0.425, 0.9)))
    m._last = (99, 0.99, 1)
    m._model._go("DESCEND_PLACE", 99)
    _, r = example("stall")
    r[32] = 0.530
    for t in range(100, 135):
        p = step(m, r, t)
        commit(m, p)
        if p.cid:
            r[6] = p.cid
        if p.phase == "RELEASE":
            assert p.reason == "R37_RELEASE" and not m.forked and not m.armed
            assert step(m, r, t + 1).packet[0] == 3
            return
    raise AssertionError("expected C2 release")


@pytest.mark.parametrize(
    "a_time,mm,flag", [(1080, 1.0, True), (1080, 0.999, False), (1070, 9, False)]
)
def test_delay_requires_applied_change_and_motion(a_time, mm, flag):
    from research.r38.open_readout import confirm

    def item(time, delta):
        return dict(
            row=dict(disposition="pending_open_pair", next_proxy_ms=time, sustained=False),
            cmds=[
                dict(op="grip", phase="RELEASE", payload=[0.044], accepted=True, rx_tick=time // 10)
            ],
            record=dict(
                policy=dict(trace=[[100, "RELEASE"]]),
                choices=[dict(tick=100, default="RELEASE", action="KEEP")],
            ),
            attempts=[
                dict(
                    attempt=1,
                    station="A",
                    open_ms=time,
                    detach_ms=1150,
                    jaw_motion_mm=1,
                    open_to_detach_mm=[delta, 0, 0],
                )
            ],
            fork=dict(visible=dict(trigger=dict(event=100))),
        )

    a, b = item(a_time, mm), item(1070, 0)
    confirm(a, b)
    assert a["row"]["sustained"] is flag
