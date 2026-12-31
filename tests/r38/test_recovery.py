from __future__ import annotations

import pytest

from research.r36b.g1.probes import commit, publish, step
from research.r36b.policy import borderline_frames
from research.r38.recovery import Recovery, band
from rua.harness.mobile import MobileRequest


def decision(left, route, *, case=None):
    m = Recovery(MobileRequest("R38_CPU_only", goal_xy=(0.425, 0.9)))
    t = 4200 - left
    m._last = (t - 5, 0.0, 1)
    m._model._go("VERIFY_TERMINAL", t - 90)
    m._model.recovery_attempts = 3 if case == "limit" else 0
    r = list(borderline_frames()[0])
    r[30:33] = 0.425, 0.940, 0.522
    r[37] = 4
    r[15:18] = 0.025, (0.72 if route == "BASE" else 0.91), 0.3
    if case == "prior_inside":
        r[31] = 0.902
    publish(m, r, t - 1)
    r[31] = 0.94
    if case == "held":
        r[36] = 3
    if case == "stance":
        r[45] = 5
    if case == "busy":
        r[7] = 1
    if case == "floor":
        r[37] = 2
        r[32] = 0.022
    if case == "heading":
        r[42] = 0.42
    if case == "success":
        r[31] = 0.901
    p = step(m, r, t, dropped=case == "repeat")
    commit(m, p)
    return p, m


@pytest.mark.parametrize("route,minimum,need", [("ARM", 950, 10.8), ("BASE", 1300, 15.5)])
def test_time_only(route, minimum, need):
    assert not band(need, 4200 - int(100 * need))
    p, m = decision(minimum, route)
    assert p.reason == "R38_REC_" + route and not p.cid
    assert m._model.recovery_attempts == 1 and m._model.cid == 1000
    assert m._model.phase == ("WALK_EXEC" if route == "BASE" else "REGRASP_B_OPEN")
    p, m = decision(minimum - 1, route)
    assert p.packet[0] == 4 and not m.forked


@pytest.mark.parametrize(
    "case",
    ["limit", "repeat", "prior_inside", "held", "stance", "busy", "floor", "success", "heading"],
)
def test_physical_and_retry_conditions_remain(case):
    p, m = decision(970, "ARM", case=case)
    assert not p.reason.startswith("R38") and not m.forked
    if case == "success":
        assert not p.cid and m.phase == "DONE"
    if case == "floor":
        assert p.packet[0] == 4 and m._model.abort_reason == "unrecoverable_floor_drop"
