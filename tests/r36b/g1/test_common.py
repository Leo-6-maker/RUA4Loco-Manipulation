"""Common-v2 boundary regressions. No robot, sockets, physical actions or H2 implementation."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from research.r36b.g1 import probes
from research.r36b.g1.interface import fields_table, replay
from research.r36b.g1.join import clocks
from research.r36b.g1.probes import commit, publish, setup, step
from research.r36b.g1.provider import Common, sha
from research.r36b.policy import H2Plugin, borderline_frames
from research.r36b.runtime import effective
from rua.backends.admission import before_write
from rua.harness.mobile import IDLE, MobileRequest
from rua.harness.receipts import Journal, Unresolved, Withdrawn


def wait(v):
    return "WAIT" if "WAIT" in v.available else "H1"


def release(v):
    return "RELEASE" if "RELEASE" in v.available else wait(v)


def polish(v):
    return "POLISH" if "POLISH" in v.available else "H1"


def unsafe(v):
    return "GRIP"


def plugin(fn):
    return H2Plugin(fn, sha(__file__), 18, True)


def test_sources():
    r = replay()["cases"]
    assert r["normal_drop"][10][3:5] == [3, 0]
    assert r["normal_drop"][11][3:] == [4, 1, 0]
    assert r["normal_drop"][12][-1] == 1
    assert max(x[-1] for x in r["one_in_nine"]) == 1
    assert r["speed"][12][-1] == 0
    assert r["version"][12][-1] == 1
    assert next(x for x in r["source_gap"] if x[0] == 11)[-1] == 0
    assert max(x[-1] for x in r["held"][5:26]) == 0
    root = Path("reports/r36b/g1")
    for name, m in (("fields", fields_table()), ("sequences", replay())):
        assert json.loads((root / (name + ".json")).read_bytes()) == json.loads(json.dumps(m))


def test_baselines():
    result = probes.proof()
    assert result["v1"] == dict(op=6, phase=9, wrong_cid=13)
    assert result["busy"]["descent"]["first_drive_step"] is None
    for i, (b, h) in enumerate([(1, 1), (1, 0), (0, 0), (0, 0), (0, 4)], 1):
        x = result["fixed_geometries"]["FX0" + str(i)]
        assert [x[k][0]["packet"][0] for k in ("B1", "H1")] == [b, h]
        assert all(x[k][-1]["packet"][0] for k in ("B1", "H1"))


@pytest.mark.parametrize(
    "drop,jump,limit", [(True, 1, 8), (False, 1, 18), (True, 9, 8), (False, 20, 18)]
)
def test_wall_budget_includes_skipped_ticks(drop, jump, limit):
    m, f, t = setup(0, "H2", plugin=plugin(wait))
    for j in range(0, limit + jump, jump):
        p = step(m, f, t + j, dropped=drop)
        commit(m, p)
        if j < limit:
            assert p.reason == "H2_WAIT" and p.packet == IDLE
        else:
            assert p.cid and m.choices[-1]["timeout"]


def test_six_sources_then_noop_release_then_grip_and_wait():
    m, f, t = setup(0, "H2", plugin=plugin(release))
    for i in range(7):
        p = step(m, f, t + i, dropped=not i)
        commit(m, p)
        assert p.packet == IDLE
        assert (p.phase == "RELEASE") == (i == 6)
    p = step(m, f, t + 7)
    assert p.packet[0] == 3 and p.packet[7] >= 0.035
    commit(m, p)
    for i in (8, 39, 40, 41):
        q = step(m, f, t + i)
        assert (q.phase == "RETRACT") == (i == 41)
        commit(m, q)


def test_gaps_held_one_in_nine_and_skip_on_selected_only():
    m, f, t = setup(0, "H2", plugin=plugin(release))
    for i in range(9):
        publish(m, f, t + i, dropped=i % 9 != 0)
    q = step(m, f, t + 9)
    assert q.reason == "H2_WAIT" and m.choices[-1]["view"]["stable_count"] == 1
    commit(m, q)
    for i in range(10, 15):
        publish(m, f, t + i)
    q = step(m, f, t + 15)
    assert q.reason == "H2_RELEASE" and m.choices[-1]["view"]["selected_skip"] == 5


def test_withdraw_old_ticket_epoch_unknown():
    m, f, t = setup(0, "H2", plugin=plugin(polish))
    p = step(m, f, t)
    original = m._model.sub_iters
    m.withdraw(p, "arm_busy")
    assert m._model.sub_iters == original and m.descent is None
    f[5] += 1
    q = step(m, f, t + 1)
    assert q.cid == p.cid + 1 and q.epoch == 2
    assert m.choices[-1]["view"]["stable_count"] == 1
    for old in (p, replace(q), replace(q, epoch=1)):
        with pytest.raises(Unresolved):
            m.commit(old)
    m.unresolved(q)
    with pytest.raises(Unresolved):
        step(m, f, t + 2)
    with pytest.raises(ValueError):
        m.sent(p, {})


def test_writer_confirmation_single_use_and_prior():
    m, f, t = setup(0, "H2", plugin=probes.probe_plugin())
    p = step(m, f, t)
    m.commit(p)
    f[6] = p.cid
    with pytest.raises(ValueError):
        publish(m, f, t + 1)
    ns = m.current.arrival_ns
    record = dict(send_ns=ns + 1, end_ns=ns + 2, latest_tick=t + 3)
    with pytest.raises(ValueError):
        m.sent(replace(p), record)
    m.sent(p, record)
    with pytest.raises(ValueError):
        m.sent(p, record)
    publish(m, f, t + 3)
    assert m.descent.active_tick is None
    publish(m, f, t + 4)
    assert m.last_active_descent.active_tick == t + 4
    q = step(m, f, t + 50)
    commit(m, q)
    assert m.descent.active_tick is None and m.last_active_descent.cid == p.cid
    step(m, f, t + 100)
    assert m.choices[-1]["view"]["available"] == ("H1",)


def test_d3_airborne_and_exhaustion():
    for pad, support, attempts in ((3, 4, 0), (3, 0, 0), (0, 4, 3)):
        m, f, t = setup(3, "H2", plugin=plugin(unsafe))
        m._model.recovery_attempts = attempts
        f[36:38] = pad, support
        step(m, f, t)
        assert not m.choices or m.choices[-1]["fallback"]
    m, f, t = setup(3, "H2", plugin=plugin(unsafe))
    with pytest.raises(ValueError):
        step(m, f, t)


def test_f4_clocks_and_skipped_goal():
    cell = dict(template="F4", origin_step=5750)
    c = dict(cid=1010, epoch=1, event="submit", rx_tick=1060, apply_step=11051, busy=False)
    g = dict(cid=1010, epoch=1, proposal_tick=1058, latest_tick=1059, state="sent", authorized=True)
    d = dict(
        id=1010,
        event="submit",
        post_epoch=1,
        rx_step=11050,
        first_drive_step=11051,
        proxy_step=None,
    )
    result = clocks(cell, c, g, d)
    assert [x["version"] if x else None for x in result["targets"].values()] == [
        1,
        1,
        2,
        2,
        None,
        2,
    ]
    assert result["crossed_update"]
    for wrong in (dict(d, post_epoch=2), dict(d, id=1011), dict(d, first_drive_step=11057)):
        with pytest.raises(ValueError):
            clocks(cell, c, g, wrong)
    m = Common(MobileRequest("fixed", goal_xy=(0.425, 1.18)), "H1")
    f = list(borderline_frames()[0])
    for t in (1059, 1062):
        xy, v = effective(cell, t)
        p = step(m, f, t, goal=xy, version=v)
        commit(m, p)
        assert p.goal_version == v and tuple(m._model.active_slot_b_xy) == xy
    assert m._model.slot_shift_tick == 1062 and m.sources.history[-1].streak <= 1


@pytest.mark.parametrize("tick", [4198, 4199, 4200, 4201])
def test_deadline(tick):
    m, f, _ = setup(0, "H1")
    p = step(m, f, tick)
    assert bool(p.cid) == (tick < 4200)
    m, f, _ = setup(3, "H1")
    f[30:32] = probes.GOAL
    commit(m, step(m, f, tick))
    assert m.summary()["claimed_success"] == (tick <= 4200)


def test_journal_restart_busy_and_false_late_ack(tmp_path):
    path = tmp_path / "log"
    j = Journal(path, "fixed")
    m, f, t = setup(0, "H1")
    p = step(m, f, t)

    def veto():
        raise Withdrawn("stance")

    def issue(j, p, send):
        return j.issue(p.packet, owner="o", epoch=p.epoch, tick=p.tick, send=send)

    with pytest.raises(Withdrawn):
        issue(j, p, veto)
    m.withdraw(p, "stance")
    f[5] = 2
    q = step(m, f, t + 1)
    assert issue(j, q, lambda: True) == "sent"
    commit(m, q)
    j.close()
    j = Journal(path, "fixed")
    try:
        with pytest.raises(Unresolved):
            issue(j, p, lambda: pytest.fail("late"))
        assert issue(j, q, lambda: pytest.fail("duplicate")) == "duplicate"
        old = dict(id=p.cid, epoch=1, accepted=False, event="busy")
        busy = dict(old, id=q.cid, epoch=2)

        def dispositions(events):
            return [x["disposition"] for x in j.reconcile(events)[0]]

        assert dispositions([old, busy]) == ["mismatch", "rejected"]
        assert dispositions([dict(busy, epoch=1)]) == ["withdrawn", "mismatch"]
        assert dispositions([busy, busy]) == ["withdrawn", "mismatch"]
    finally:
        j.close()


@pytest.mark.parametrize("scheduler", ["R0", "R1"])
def test_two_time_bases(scheduler):
    f = list(borderline_frames()[0])
    f[1] = 0.025
    f[2] = 0
    p = (1.0, 1001.0, 1.0, 0.0, 0.0, -0.01, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0)

    def vote(ns):
        before_write(f, p, scheduler=scheduler, prior=None, frame_age_ns=ns, async_rt=True)

    vote(100_000_000)
    with pytest.raises(Withdrawn, match="feedback_stalled"):
        vote(100_000_001)
    f[1] += 0.00000001
    with pytest.raises(Withdrawn, match="stale_capture"):
        vote(0)
    f[5] += 1
    with pytest.raises(Unresolved, match="invalid_epoch"):
        vote(0)


@pytest.mark.parametrize("case,default", [(0, "POLISH"), (1, "RELEASE"), (3, "ARM"), (4, "HOLD")])
def test_selector_projection_no_side_channel(case, default):
    m, f, t = setup(case, "H2", plugin=probes.probe_plugin())
    step(m, f, t)
    wire = m.choices[-1]["wire"]
    assert wire["h1_default_action"] == default and wire["contract_version"] == 2
    assert wire["row"][3] == wire["row"][46] == 0
    assert "template" not in wire and "vision_seed" not in wire
    assert wire["vision_source_tick"] == t - 3 and wire["vision_last_update_tick"] == t
    if case < 2:
        assert wire["d2_history"][-1]["tick"] == t - 1
        assert wire["d2_history"][-1]["obj_vel_ms"] == tuple(f[33:36])
    else:
        assert not wire["d2_history"]


def test_selection_proxy_cannot_prove_application_or_ack_time():
    m, f, t = setup(0, "H2", plugin=probes.probe_plugin())
    p = step(m, f, t)
    commit(m, p)
    f[6] = p.cid
    step(m, f, t + 46)
    rec = m.choices[-1]
    assert rec["accepted_basis"] == "unique_active_id_after_send"
    assert rec["wire"]["last_applied_descent"]["ack_tick"] is None
    assert rec["wire"]["last_applied_descent"]["status"] == "accepted"
    assert rec["view"]["descent"]["first_drive_step"] is None
    assert not rec["drive_known"]


def test_stale_count_not_elapsed():
    m, f, t = setup(0, "H2", plugin=plugin(wait))
    commit(m, step(m, f, t, dropped=True))
    step(m, f, t + 7, dropped=True)
    wire = m.choices[-1]["wire"]
    assert wire["stale_wait_count"] == wire["wait_count"] == 1
    assert wire["first_wait_tick"] == t and wire["wait_elapsed_ticks"] == 7
