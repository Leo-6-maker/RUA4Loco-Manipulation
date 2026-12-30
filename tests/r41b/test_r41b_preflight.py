"""Pre-launch verification suite for R41-B WG v2 safe-retract-before-release & matrices."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from research.r37.records import ROOT
from research.r40 import windup
from research.r41b import design, policy, windup_v2
from tests.r41a.test_r41a_preflight import _make_row


def test_wg_v2_empirical_boundaries():
    """Verify WG v2 catches R41A_A03, R40A1_06, R40H2_18 and spares all safe >=5.3 mm runs."""
    # 1. Exact R41A_A03 (z_abv=12.05 mm > 12.0 mm) -> SAFE_RETRACT_ABORT (never bare OP_RELEASE!)
    m_a03 = windup.WindupMetrics(
        n_confirmed_down=3,
        cum_down_mm=159.65,
        tcp_drop_mm=68.14,
        windup_debt_mm=91.50,
        projected_debt_mm=108.97,
        last_progress_mm=-0.12,
        wrist_clear_mm=21.66,
        xy_err_mm=5.15,
        z_above_target_mm=12.05,
        proposed_dz_mm=-17.47,
    )
    assert windup_v2.decide_windup_v2(m_a03) == "SAFE_RETRACT_ABORT"

    # 2. Exact R40A1_06 (0.31 mm near-miss: prog=3.69 > 2.5, wr=16.6 <= 19) -> CLOSE_GRIP!
    m_a106 = windup.WindupMetrics(
        n_confirmed_down=4,
        cum_down_mm=160.0,
        tcp_drop_mm=64.4,
        windup_debt_mm=95.6,
        projected_debt_mm=104.7,
        last_progress_mm=3.69,
        wrist_clear_mm=16.6,
        xy_err_mm=2.6,
        z_above_target_mm=6.29,
        proposed_dz_mm=-9.1,
    )
    assert windup_v2.decide_windup_v2(m_a106) == "CLOSE_GRIP"

    # 3. Exact R40H2_18 (2.30 mm near-miss: debt=84.5, proj=98.5, prog=-0.99) -> CLOSE_GRIP!
    m_h218 = windup.WindupMetrics(
        n_confirmed_down=3,
        cum_down_mm=152.0,
        tcp_drop_mm=67.5,
        windup_debt_mm=84.5,
        projected_debt_mm=98.5,
        last_progress_mm=-0.99,
        wrist_clear_mm=20.0,
        xy_err_mm=6.0,
        z_above_target_mm=9.71,
        proposed_dz_mm=-14.0,
    )
    assert windup_v2.decide_windup_v2(m_h218) == "CLOSE_GRIP"

    # 4. Safe >= 5.3 mm run (R40M1_05: debt=82.2, proj=94.7, wr=19.3) -> KEEP!
    m_safe = windup.WindupMetrics(
        n_confirmed_down=3,
        cum_down_mm=150.0,
        tcp_drop_mm=67.8,
        windup_debt_mm=82.2,
        projected_debt_mm=94.7,
        last_progress_mm=-0.75,
        wrist_clear_mm=19.3,
        xy_err_mm=6.3,
        z_above_target_mm=8.64,
        proposed_dz_mm=-12.5,
    )
    assert windup_v2.decide_windup_v2(m_safe) == "KEEP"


def test_safe_retract_state_machine_under_async_delay():
    """Verify SAFE_RETRACT_ABORT lifts +85 mm, waits for active+idle, then emits OP_RELEASE."""
    cell = design.expand_stage("S0")[0]
    req = design.request_for(cell)
    p = policy.select(req, "V")
    assert p.identity()["effect"]["wg_version"] == "WG_V2_SAFE_RETRACT"

    # Enter safe-retract state via committed R41B_WG_RETRACT_ENTER
    b = deepcopy(p._model)
    b.phase = "DESCEND_GRASP"
    b.cid = 1007
    p._wg_retract_pending_box = windup.TABLE_A_BOX
    prop = SimpleNamespace(
        reason="R41B_WG_RETRACT_ENTER",
        cid=None,
        tick=543,
        phase="DESCEND_GRASP",
        packet=(0.0,) * 12,
        epoch=1,
        goal_xy=(0.425, 1.12),
        goal_version=1,
        state_sha256="",
    )
    p._pending = (prop, b, 0)
    p.commit(prop)
    assert p._wg_retract_active is True

    # Tick 544: wrist low (~21 mm at tcp_z=0.542) -> must emit mode=2 upward LIFT (+0.085 m), NOT OP_RELEASE!
    r_low = _make_row(544, tcp=(0.435, 0.0, 0.542))
    m1, pkt1, _, rsn1 = p._safe_retract_step(b, r_low, 541)
    assert rsn1 == "R41B_WG_SAFE_LIFT"
    assert pkt1[0] == 1.0 and abs(pkt1[5] - 0.085) < 1e-6 and m1.cid == 1008

    # Simulate commit + sent under 40 ms delay (cid=1008 not yet active in FEED!)
    p._wg_retract_steps = 1
    p._wg_retract_cid = 1008
    p._wg_retract_sent_tick = 544
    p._wg_retract_seen_active = False

    # Tick 546 (20 ms later, before plant receives cid=1008): MUST WAIT, never release early!
    _, pkt_wait, _, rsn_wait = p._safe_retract_step(
        m1, _make_row(546, tcp=(0.435, 0.0, 0.542)), 543
    )
    assert pkt_wait[0] == 0.0 and rsn_wait == "R41B_WG_RETRACT_WAIT_ACTIVE"

    # Tick 550 (plant active on cid=1008 and arm_busy=True): MUST WAIT!
    p._wg_retract_seen_active = True
    _, pkt_busy, _, rsn_busy = p._safe_retract_step(
        m1, _make_row(550, busy=True, tcp=(0.435, 0.0, 0.580)), 547
    )
    assert pkt_busy[0] == 0.0 and rsn_busy == "R41B_WG_RETRACT_WAIT"

    # Tick 630 (lift finished, arm_busy=False, tcp_z=0.625 -> wrist_clear > 100 mm >= 70 mm) -> OP_RELEASE!
    m_rel, pkt_rel, _, rsn_rel = p._safe_retract_step(
        m1, _make_row(630, busy=False, tcp=(0.435, 0.0, 0.625)), 627
    )
    assert rsn_rel == "R41B_WG_SAFE_RELEASE"
    assert (
        pkt_rel[0] == 4.0
        and m_rel.aborted
        and m_rel.abort_reason == "r41b_windup_safe_retract_abort"
    )


def test_r41b_matrices_and_clean_docs():
    assert design.verify_blocks_file() == design.BLOCKS_SHA256
    for st, n in design.STAGE_CELL_COUNTS.items():
        cells = design.expand_stage(st)
        assert len(cells) == n
        assert len({c["run_id"] for c in cells}) == n
    txt = (ROOT / "research/r41b/PROTOCOL.md").read_text(encoding="utf-8")
    assert "/home/leon" not in txt and "C:\\Users" not in txt
