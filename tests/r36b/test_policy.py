"""G0 CPU fixtures only. These discontinuous inputs do not model a robot."""

import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from research.r36b.policy import H2Plugin, borderline_frames, fixture, provider
from rua.harness.mobile import IDLE, MobileRequest
from rua.harness.receipts import Unresolved

G = (0.425, 0.9)
F4A = (0.425, 1.18)
F4B = (0.425, 0.74)


def frame(t, ee=(0.435, 0, 0.610), obj=(0.435, 0, 0.522), base=(0, 0), pad=0, sup=1, epoch=1):
    f = list(borderline_frames()[0])
    f[0] = t
    f[1] = f[2] = 1 + t * 0.01
    f[3] += t * 10000000
    f[8:11] = ee
    f[15:17] = base
    f[30:33] = obj
    f[36], f[37] = pad, sup
    f[5] = epoch
    return tuple(f)


def make(kind="H1", goal=G, selector=None):
    h2 = (
        H2Plugin(selector, hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 1, True)
        if selector
        else fixture()
        if kind == "H2"
        else None
    )
    return provider(MobileRequest("cpu", goal_xy=goal), kind, h2=h2)


def step(p, f, goal=G, v=1):
    q = p.propose(
        f,
        goal_xy=goal,
        goal_version=v,
        vision_tick=max(0, int(f[0]) - 3),
        vision_age_ms=10 * min(int(f[0]), 3),
    )
    assert p.staged_summary()["final_phase"] == q.phase
    p.commit(q)
    return q


def carry(p, goal=G):
    for f in [
        frame(0),
        frame(1),
        frame(7),
        frame(8, ee=(0.435, 0, 0.531)),
        frame(9),
        frame(51),
        frame(52, (0.435, 0, 0.625), (0.435, 0, 0.60), pad=3, sup=0),
    ]:
        step(p, f, goal)
    assert p.phase == "WALK_EXEC" and p.walk_is_carry


def place(p):
    carry(p)
    for t, b in enumerate([(-0.075, 0), (-0.075, 0.9), (0.01, 0.9), (0.01, 0.9), (0.01, 0.9)], 53):
        step(p, frame(t, (*G, 0.610), (*G, 0.60), b, 3, 0))
    assert p.phase == "DESCEND_PLACE"


def at_b(t, x=0.425, pad=3, sup=0):
    return frame(t, (*G, 0.530), (x, 0.9, 0.522), (0.01, 0.9), pad, sup)


def verify(p):
    place(p)
    step(p, at_b(58))
    if p.phase == "DESCEND_PLACE":
        step(p, at_b(59))
    assert p.phase == "RELEASE"
    step(p, at_b(60))
    step(p, at_b(95, pad=0, sup=4))
    step(p, frame(96, (0.38, 0.9, 0.625), (*G, 0.522), (0.01, 0.9), 0, 4))
    assert p.phase == "VERIFY_TERMINAL"


@pytest.mark.parametrize("kind", ["B1", "H1", "H2"])
def test_bound_original_d1(kind):
    p = make(kind)
    ident = p.identity()
    assert json.loads(json.dumps(ident, allow_nan=False)) == ident
    assert ident["fixture"] == (kind == "H2")
    assert ident["skill"] == "G1" and ident["max_recoveries"] == 3
    original = p._code.EqualSkillDecisionController(dict(arm=ident["base"], slot_b_xy=list(G)), 0)
    qs = []
    for f in borderline_frames():
        q = step(p, f)
        assert tuple(original.step(f)) == q.packet
        assert p.phase == original.phase
        qs.append(q)
    assert [q.packet[0] for q in qs[:3]] == ([0, 5, 0] if kind == "B1" else [3, 0, 1])
    assert ident == p.identity()


@pytest.mark.parametrize("kind", ["B1", "H1", "H2"])
def test_d2_release_vs_adjust_vs_wait(kind):
    p = make(kind)
    place(p)
    q = step(p, at_b(58, 0.433))
    if kind == "B1":
        assert p.phase == "DESCEND_PLACE" and q.packet[0] == 1
    elif kind == "H1":
        assert p.phase == "RELEASE" and q.packet == IDLE
    else:
        assert q.reason == "H2_WAIT" and p.phase == "DESCEND_PLACE" and q.packet == IDLE
        assert step(p, at_b(59, 0.433)).phase == "RELEASE"


def arm(view):
    return "ARM" if "ARM" in view.available else "H1"


def base(view):
    return "BASE" if "BASE" in view.available else "H1"


def hold(view):
    return "HOLD" if "HOLD" in view.available else "H1"


@pytest.mark.parametrize(
    ("kind", "selector", "next_phase"),
    [
        ("B1", None, "REGRASP_B_OPEN"),
        ("H1", None, "ABORTED"),
        ("H2", arm, "REGRASP_B_OPEN"),
        ("H2", base, "WALK_EXEC"),
        ("H2", hold, "ABORTED"),
    ],
)
def test_d3(kind, selector, next_phase):
    p = make(kind, selector=selector)
    verify(p)
    q = step(p, at_b(3400, 0.45, 0, 4))
    assert q.phase == next_phase
    assert p.summary()["recovery_attempts"] == int(next_phase != "ABORTED")
    if kind == "H1":
        assert p.summary()["abort_reason"] == "unrecoverable_time_infeasible_b"


@pytest.mark.parametrize("kind", ["B1", "H1", "H2"])
def test_f4_current_only(kind):
    p = make(kind, F4A)
    identity = p.identity()
    carry(p, F4A)
    step(p, frame(1059, obj=(0.435, 0, 0.60), base=(-0.075, 0), pad=3, sup=0), F4A)
    assert p._model.slot_shift_xy is None
    q = p.propose(
        frame(1060, obj=(0.435, 0, 0.60), base=(-0.075, 0), pad=3, sup=0),
        goal_xy=F4B,
        goal_version=2,
    )
    if kind == "B1":
        assert q.packet[0] == 2 and "cancel_and_rebuild" in q.reason
        p.withdraw(q, "stance")
        assert p.summary()["cancel_count"] == 0 and p.summary()["goal_version"] == 2
        with pytest.raises(ValueError):
            step(p, frame(1061), F4A)
        q2 = step(p, frame(1061, obj=(0.435, 0, 0.60), base=(-0.075, 0), pad=3, sup=0), F4B, 2)
        assert q2.packet[0] == 2 and q2.cid == q.cid + 1 and p.summary()["cancel_count"] == 1
    else:
        assert q.packet[0] == 5 and "in_corridor_redirect" in q.reason
        p.commit(q)
    assert tuple(p._model.active_slot_b_xy) == F4B and p.identity() == identity


@pytest.mark.parametrize("kind", ["B1", "H1", "H2"])
def test_no_command_at_deadline(kind):
    p = make(kind)
    assert step(p, frame(4200)).packet == IDLE and p.phase == "INIT_CHECK_A"
    p = make(kind)
    verify(p)
    q = p.propose(at_b(4200, pad=0, sup=4), goal_xy=G, goal_version=1)
    assert not p.summary()["claimed_success"] and p.staged_summary()["claimed_success"]
    assert q.packet == IDLE and q.phase == "DONE"
    p.commit(q)
    assert p.summary()["done_tick"] == 4200


def test_transaction_no_phantom_send_or_known_as_unknown():

    p = make()
    q = p.propose(frame(0), goal_xy=G, goal_version=1)
    assert p.phase == "INIT_CHECK_A" and q.phase == "OPEN_GRIP"
    with pytest.raises(Unresolved):
        p.commit(replace(q))
    with pytest.raises(Unresolved):
        step(p, frame(1))
    p.withdraw(q, "stance")
    assert not p.summary()["unresolved"] and p.phase == "INIT_CHECK_A"
    with pytest.raises(ValueError, match="clock"):
        step(p, frame(0))
    q2 = p.propose(frame(1), goal_xy=G, goal_version=1)
    assert q2.packet[0] == 3 and q2.cid == q.cid + 1
    p.unresolved(q2)
    assert p.summary()["unresolved"]
    with pytest.raises(Unresolved):
        step(p, frame(2))
    with pytest.raises(Unresolved):
        p.commit(q2)


@pytest.mark.parametrize("veto", ["protected", "epoch_changed", "foreign_owner"])
def test_halted_veto(veto):

    p = make()
    q = p.propose(frame(0), goal_xy=G, goal_version=1)
    p.withdraw(q, veto)
    assert p.summary()["halted"] and not p.summary()["unresolved"]
    with pytest.raises(Unresolved):
        step(p, frame(1))


def test_obs_counter_preserved_only_when_unsent():
    p = make()
    f = list(frame(0))
    f[2] -= 0.05
    f[38] = 1
    q = p.propose(f, goal_xy=G, goal_version=1)
    assert q.packet[0] == 2
    p.withdraw(q, "stale_capture")
    assert p._model.stale_wait_ticks == 1 and p.summary()["cancel_count"] == 0
    f[0] = 1
    f[1] += 0.01
    f[2] += 0.01
    assert step(p, tuple(f)).packet == IDLE and p._model.stale_wait_ticks == 2


def test_prefix_identity_excludes_task_and_secrets():
    a = make()
    b = provider(MobileRequest("different identity"), "H1")
    assert a.identity() != b.identity()
    for row in borderline_frames():
        f = list(row)
        f[3] = 0.0
        f[46] = 777.0
        assert step(a, row) == step(b, tuple(f))


def test_reject_bad_inputs():
    p = make()
    with pytest.raises(ValueError):
        p.propose(frame(0), goal_xy=G, goal_version=1, vision_tick=1)
    with pytest.raises(ValueError):
        step(p, frame(0), F4B)
    with pytest.raises(ValueError):
        step(p, frame(0), G, 2)
    with pytest.raises(ValueError):
        step(p, frame(0), F4B, 3)
    with pytest.raises(ValueError):
        step(p, frame(0)[:-1])
    step(p, frame(0))
    with pytest.raises(ValueError):
        step(p, frame(1, epoch=0))


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("phase", "DONE"),
        ("cid", 1001),
        ("arm", "B1"),
        ("decision", "B"),
        ("max_recoveries", 4),
        ("skill", "G0"),
        ("slot_shift_tick", 1060),
        ("table_b_bounds", (0, 1, 0, 1)),
        ("step", None),
    ],
)
def test_effective_binding_drift(key, value):
    p = make()
    setattr(p._model, key, value)
    with pytest.raises(ValueError, match="drift"):
        p.identity()


def test_selector_binding():

    req = MobileRequest("cpu")
    with pytest.raises(ValueError):
        provider(req, "H2")
    with pytest.raises(ValueError):
        provider(req, "H1", h2=fixture())
    with pytest.raises(ValueError):
        provider(req, "H2", h2=replace(fixture(), fixture=False))
    with pytest.raises(ValueError):
        provider(req, "H2", h2=replace(fixture(), source_sha256="0" * 64))
    with pytest.raises(ValueError):
        provider(replace(req, max_retries=2), "B1")
    p = make("H2")
    p._h2 = fixture()
    with pytest.raises(ValueError):
        p.identity()


@pytest.mark.parametrize("condition", ["busy", "stale", "protect", "floor", "late"])
def test_h2_cannot_interfere_on_blocked_states(condition):
    p = make("H2", selector=forbidden)
    place(p)
    f = list(at_b(58))
    if condition == "busy":
        f[7] = 1
    elif condition == "stale":
        f[2] -= 0.03
    elif condition == "protect":
        f[29] = 1
    elif condition == "floor":
        # H1 decides refusal on table verification. Do not offer the D3 hook on a floor drop.
        p = make("H2", selector=arm)
        verify(p)
        assert step(p, at_b(3400, pad=0, sup=2)).phase == "ABORTED"
        assert p.summary()["abort_reason"] == "unrecoverable_floor_drop"
        return
    else:
        f = list(at_b(4200))
    assert step(p, tuple(f)).packet == IDLE and p.phase == "DESCEND_PLACE"


def forbidden(view):
    raise AssertionError("unexpected selector call")


def invalid(view):
    return "ADD_SKILL"


def polish(view):
    assert view.phase == "DESCEND_PLACE" and view.row[3] == view.row[46] == 0
    assert view.previous == (1002, 3, 1, "sent")
    assert view.last_observed_active == (1002, 1, 58)
    assert view.vision_tick == 55 and view.remaining_ticks == 4142 and view.vision_age_ms == 30.0
    assert not set(vars(view)).intersection(
        {
            "seed",
            "task_id",
            "family",
            "script",
            "next_goal",
            "block",
            "truth",
            "plant",
            "external_force",
            "label",
            "outcome",
        }
    )
    return "POLISH"


def test_selector_input_and_move_equivalence():
    p = make("H2", selector=polish)
    ref = make("H1")
    f = list(at_b(58, 0.445))
    f[46] = 127
    f[6] = 1002
    place(p)
    place(ref)
    q = step(p, tuple(f))
    assert q.reason == "H2_POLISH" and q.packet == step(ref, tuple(f)).packet and q.packet[0] == 1
    p = make("H2", selector=invalid)
    place(p)
    with pytest.raises(ValueError, match="unavailable"):
        step(p, tuple(f))


@pytest.mark.parametrize("kind", ["B1", "H1", "H2"])
def test_recovery_exhaustion_without_seeding_state(kind):
    p = make(kind, selector=arm if kind == "H2" else None)
    verify(p)
    for n in range(3):
        t = 250 + n * 300
        assert step(p, at_b(t, 0.45, 0, 4)).phase == "REGRASP_B_OPEN"
        assert p.summary()["recovery_attempts"] == n + 1
        for dt, z in [
            (1, 0.60),
            (2, 0.60),
            (3, 0.610),
            (4, 0.531),
            (5, 0.531),
            (47, 0.531),
            (48, 0.625),
        ]:
            step(
                p,
                frame(
                    t + dt,
                    (0.45, 0.9, z),
                    (0.45, 0.9, 0.60 if dt == 48 else 0.522),
                    (0.01, 0.9),
                    3 if dt == 48 else 0,
                    0 if dt == 48 else 4,
                ),
            )
        assert p.phase == "CHECK_ALIGN_B"
        step(p, frame(t + 49, (*G, 0.610), (*G, 0.60), (0.01, 0.9), 3, 0))
        step(p, at_b(t + 50))
        step(p, at_b(t + 51))
        step(p, at_b(t + 90, pad=0, sup=4))
        step(p, frame(t + 91, (0.38, 0.9, 0.625), (*G, 0.522), (0.01, 0.9), 0, 4))
        assert p.phase == "VERIFY_TERMINAL"
    assert step(p, at_b(1150, 0.45, 0, 4)).phase == "ABORTED"
    assert (
        p.summary()["recovery_attempts"] == 3
        and p.summary()["abort_reason"] == "unrecoverable_verify_exhausted"
    )


@pytest.mark.parametrize(
    ("source", "age"), [(None, 0), (0, -1), (0, float("inf")), (0, float("nan")), (0, True)]
)
def test_invalid_vision_age(source, age):
    with pytest.raises(ValueError, match="vision age"):
        make().propose(frame(0), goal_xy=G, goal_version=1, vision_tick=source, vision_age_ms=age)


def wait_with_history(view):
    if view.wait_count == 0:
        assert view.d2_history == () and view.wait_elapsed_ticks == 0
    else:
        assert view.d2_history[-1][0] < view.row[0]
        assert view.d2_history[-1][1] == view.d2_history[-1][0] - 3
        assert view.d2_history[-1][2] == 0.53
        assert view.wait_elapsed_ticks == int(view.row[0]) - 58
        assert view.wait_count <= view.wait_elapsed_ticks
    return "WAIT" if "WAIT" in view.available else "H1"


@pytest.mark.parametrize("middle", [[], [59, 60, 66]])
def test_skipped_vision_cannot_extend_wait(middle):
    plug = H2Plugin(
        wait_with_history, hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), 18, True
    )
    p = provider(MobileRequest("cpu", goal_xy=G), "H2", h2=plug)
    place(p)
    for t in [58, *middle, 75]:
        q = step(p, at_b(t))
        assert q.reason == "H2_WAIT" and q.phase == "DESCEND_PLACE"
    assert step(p, at_b(76)).phase == "RELEASE"


def examples(kind):
    p = make(kind)
    result = {"identity": p.identity(), "d1": [asdict(step(p, f)) for f in borderline_frames()]}
    p = make(kind)
    place(p)
    result["d2"] = [asdict(step(p, at_b(t, 0.433))) for t in (58, 59)]
    p = make(kind)
    verify(p)
    result["d3"] = asdict(step(p, at_b(3400, 0.45, 0, 4)))
    result["d3_abort_reason"] = p.summary()["abort_reason"]
    p = make(kind, F4A)
    carry(p, F4A)
    step(p, frame(1059, obj=(0.435, 0, 0.60), base=(-0.075, 0), pad=3, sup=0), F4A)
    result["d4"] = asdict(
        step(p, frame(1060, obj=(0.435, 0, 0.60), base=(-0.075, 0), pad=3, sup=0), F4B, 2)
    )
    return result


def evidence():
    return {
        "scope": "Synthetic discontinuous CPU observations only, no plant, no delivery score. H2 is a one-wait fixture.",
        "test_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "families": {k: examples(k) for k in ["B1", "H1", "H2"]},
    }


if __name__ == "__main__":
    print(json.dumps(evidence(), sort_keys=True, indent=2, allow_nan=False))
