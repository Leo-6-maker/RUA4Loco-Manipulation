"""J1 synthetic checks through the pinned selector and shared frozen skills."""

import pytest

from research.r36_joint import stress


@pytest.fixture(scope="module")
def results():
    report = stress.report()
    assert report["physical_starts"] == 0
    assert report["selector"] == "2e58491096795ead520936aed01c62a668ed46299c874067f41d98b194bd85bd"
    return report


def test_45_busy_selection_bound_and_missing_or_moving_control(results):
    stall, moving, unknown = results["d2_busy"]
    assert [r["changed"] for r in (stall, moving, unknown)] == [True, False, False]
    assert stall["diagnostic"]["descent_dz_mm"] == pytest.approx(0.45)
    assert moving["diagnostic"]["descent_dz_mm"] == pytest.approx(3)
    assert unknown["diagnostic"]["descent_dz_mm"] is None
    assert unknown["descent"]["status"] == "unknown"
    assert stall["descent"]["status"] == "accepted"
    assert stall["descent"]["ack_tick"] is stall["first_drive_step"] is None
    h1, h2 = stall["paths"].values()
    assert h1[:46] == h2[:46]
    assert all(p["packet"][0] == 0 for p in h1[1:46])
    assert [(r["tick"], r["packet"][0]) for r in h2[-2:]] == [(2674, 0), (2675, 3)]
    assert h1[-1]["tick"] == 2674 and h1[-1]["packet"][0] == 1
    assert moving["paths"]["H1"] == moving["paths"]["H2"]


def test_changing_signal_hold_ages_and_wait_ceilings(results):
    first, second = results["d2_drops"]
    assert first["diagnostic"]["action"] == "H1"
    assert second["diagnostic"]["action"] == "WAIT"
    for name, case in results["d2_wait"].items():
        rows = case["rows"]
        cap = 8 if name == "stale" else 18
        assert rows[-2][0] - rows[0][0] == cap
        assert case["last_choice"]["release_class"] == "inherited_h1_release"
        assert rows[-1][5][0] == 3
        assert len(rows) == (3 if name == "skip" else cap + 2)
        if name == "stale":
            assert len({r[1] for r in rows}) == 1 and not any(r[3] for r in rows)


def test_transactions_and_changed_goal(results):
    a = results["retired"]
    assert len(a["rejections"]) == 6
    assert a["withdrawn"]["epoch"] == 1 and a["sent"]["epoch"] == 2
    assert a["sent"]["cid"] == a["withdrawn"]["cid"] + 1
    changed, unchanged = results["goal_update"]
    assert changed["prior"] == unchanged["prior"]
    assert changed["source"] == unchanged["source"] == 1057
    assert changed["first_after"]["tick"] == 1060 and changed["first_after"]["packet"][0] == 2
    assert changed["first_after"]["goal_version"] == 2 and changed["history"] == 1
    assert unchanged["first_after"]["packet"][0] == 0


def test_independent_geometry_cost_and_nominal_lag(results):
    samples = results["d3"]["static"]
    assert len(samples) == 28
    assert [s["state_id"] for s in samples if s["changed"]] == ["A2C_04", "A2C_13"]
    for s in samples:
        d = s["diagnostic"]
        assert d["vision_total_age_ticks"] == 3 + d["vision_repeat_age_ticks"]
        if s["changed"]:
            assert d["vision_repeat_age_ticks"] == 5
            assert s["paths"]["H1"][-1]["packet"][0] == 3
            assert s["paths"]["H2"][-1]["packet"][0] == 4
        else:
            assert s["paths"]["H1"] == s["paths"]["H2"]
    assert any(r["check"]["second_walk"] for r in samples)
    assert any(not r["check"]["three_waypoints"] for r in samples)


def test_physical_vs_claim_diagnostics_and_one_tick_negative(results):
    cases = results["d3"]["synthetic_boundary"]
    assert [r["diagnostic"]["action"] for r in cases] == ["BASE", "HOLD", "ARM", "HOLD"]
    for r, i in zip(cases, [1, 1, 0, 0], strict=True):
        budget = r["diagnostic"]["d3_action_diags"][i]
        assert budget["phys_margin_s"] == (0 if r["changed"] else -0.01)
        assert budget["claim_margin_s"] < 0
    for r in results["guard"].values():
        assert r["paths"]["H1"] == r["paths"]["H2"]


def test_stall_is_signed_progress_not_static_fingers(results):
    up, down = results["d2_signed"]
    assert up["diagnostic"]["descent_dz_mm"] == pytest.approx(-3)
    assert up["changed"] and up["diagnostic"]["action"] == "RELEASE"
    assert down["diagnostic"]["descent_dz_mm"] == pytest.approx(2)
    assert not down["changed"]
