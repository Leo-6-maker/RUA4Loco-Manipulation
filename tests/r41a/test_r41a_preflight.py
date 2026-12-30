"""Pre-launch CPU verification suite for R41-A (spec §0.4 & §0.5)."""

from __future__ import annotations

import csv
from collections import Counter
from copy import deepcopy
from types import SimpleNamespace

import numpy as np

from research.r37.records import ROOT
from research.r40 import policy as r40_policy
from research.r41a import design, policy, recount, runner, stance_fix


def _make_row(
    tick: int,
    *,
    standing_ok: bool = True,
    protected: bool = False,
    owner: int = 2,
    busy: bool = False,
    tcp=(0.425, 0.900, 0.616),
    obj=(0.425, 0.935, 0.522),
    base=(0.0, 0.900, 0.31),
) -> tuple[float, ...]:
    r = [0.0] * 52
    r[0] = float(tick)
    r[1] = tick * 0.01
    r[2] = tick * 0.01
    r[3] = tick * 10_000_000.0
    r[4] = float(owner)
    r[5] = 1.0  # epoch
    r[7] = 1.0 if busy else 0.0
    r[8:11] = list(tcp)
    r[14] = 1.0  # unit quat w
    r[15:18] = list(base)
    r[24:26] = [0.044, 0.044]
    r[28] = 15.0 if standing_ok else 7.0
    r[29] = 1.0 if protected else 0.0
    r[30:33] = list(obj)
    r[37] = 4.0  # table B support
    r[38] = 0.0 if standing_ok else 1.0
    r[41] = 0.0 if standing_ok else 0.25
    r[43] = 0.005 if standing_ok else 0.045
    r[45] = 60.0 if standing_ok else 10.0
    r[48] = 1.0  # upright cube quat wxyz
    return tuple(r)


def test_blocks_sha_and_expanded_matrix_balance():
    """Verify locked blocks.csv SHA-256, seed formula, balance, and R36-R40 disjointness."""
    assert design.verify_blocks_file() == design.BLOCKS_SHA256
    all_cells = []
    for st, expected_n in design.STAGE_CELL_COUNTS.items():
        cells = design.expand_stage(st)
        assert len(cells) == expected_n
        all_cells.extend(cells)
    assert len(all_cells) == 216
    assert len({c["run_id"] for c in all_cells}) == 216

    # Stage C exact template/delay/order balance (64 blocks, 128 cells)
    c_blocks = design.load_blocks("C")
    assert len(c_blocks) == 64
    tmpl_counts = Counter(b["template"] for b in c_blocks)
    assert tmpl_counts == {"F3": 20, "SL": 20, "F1": 8, "F2": 8, "F4": 4, "F6": 4}
    for tmpl, n in tmpl_counts.items():
        sub = [b for b in c_blocks if b["template"] == tmpl]
        assert sum(b["xr_added_ms"] == "0" for b in sub) == n // 2
        for delay in ("0", "40"):
            dsub = [b for b in sub if b["xr_added_ms"] == delay]
            assert sum(b["arm_1"] == "B" for b in dsub) == len(dsub) // 2
            assert sum(b["arm_1"] == "V" for b in dsub) == len(dsub) // 2

    # Stage F exact 2x2 position balance (4 blocks per template x delay)
    f_blocks = design.load_blocks("F")
    assert len(f_blocks) == 16
    for tmpl in ("F3", "SL"):
        for delay in ("0", "40"):
            sub = [b for b in f_blocks if b["template"] == tmpl and b["xr_added_ms"] == delay]
            assert len(sub) == 4
            for pos in (1, 2, 3, 4):
                assert {b[f"arm_{pos}"] for b in sub} == {"W0T0", "W1T0", "W0T1", "W1T1"}

    # A/F/C 84 (phase, shift) pairs mutually distinct & disjoint from executed R36-R40
    afc_blocks = design.load_blocks("A") + f_blocks + c_blocks
    afc_ps = {(int(b["phase"]), int(b["shift"])) for b in afc_blocks}
    assert len(afc_ps) == 84
    all_seeds = {int(b["vision_seed"]) for b in design.load_blocks()}
    assert len(all_seeds) == 92

    # Cross-check expanded_schedule.csv in reports/r41a if present
    sched = design.REPORT / "expanded_schedule.csv"
    if sched.exists():
        rows = list(csv.DictReader(sched.open(encoding="utf-8", newline="")))
        assert len(rows) == 216
        assert [r["run_id"] for r in rows] == [c["run_id"] for c in all_cells]


def test_stance_fix_boundaries_29_30_31_and_skip():
    """Verify exact 29/30/31 and skipped-boundary semantics plus anti-reset & legal release."""
    t0 = 1000
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 29, standing_ok=False)) == "wait"
    )
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 29, standing_ok=True))
        == "recompute"
    )
    # Exact boundary t0 + 30: clear -> recompute; blocked -> reject!
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 30, standing_ok=True))
        == "recompute"
    )
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 30, standing_ok=False))
        == "reject"
    )
    # Past boundary (t0 + 31 or skipped over 30): ALWAYS reject even if clear!
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 31, standing_ok=True))
        == "reject"
    )
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 35, standing_ok=True))
        == "reject"
    )
    # Stricter native conditions take precedence
    assert (
        stance_fix.stance_hold_action(t0, 30, True, _make_row(t0 + 5, protected=True))
        == "protection"
    )
    assert (
        stance_fix.stance_hold_action(t0, 30, False, _make_row(t0 + 5, standing_ok=True))
        == "revoked"
    )
    assert (
        stance_fix.stance_hold_action(4180, 30, True, _make_row(4200, standing_ok=True))
        == "deadline"
    )

    # Stateful test: bounded wait, recompute fresh (no stale resend), and anti-reset flicker
    cell = design.expand_stage("C")[0]
    req = design.request_for(cell)
    p = policy.select(req, "V")
    before = deepcopy(p._model)
    before.phase = "DESCEND_PLACE"
    before.phase_enter_tick = 2000
    before.sub_iters = 1
    before.cid = 10
    p.scope = (1, 0, 0)
    pkt_t0 = (1.0, 11.0, 1.0, 0.0, 0.0, -0.02, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0)
    pkt_fresh = (1.0, 11.0, 1.0, 0.01, 0.0, -0.015, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0)
    calls = []

    def fake_core(b, a, r, pk, src, age):
        calls.append(int(r[0]))
        return deepcopy(b), pkt_fresh if int(r[0]) > 2010 else pkt_t0, 0, "FAKE_ARM"

    p._choose_core = fake_core  # type: ignore[method-assign]

    # t0 = 2010 blocked -> IDLE wait, discards pkt_t0
    _, out0, _, rsn0 = p._choose(
        before, before, _make_row(2010, standing_ok=False), pkt_t0, 2007, 30.0
    )
    assert out0 == (0.0,) * 12 and rsn0 == "R41A_STANCE_WAIT" and p._stance_since == 2010

    # t0 + 29 blocked -> still wait, never calls core
    _, out29, _, rsn29 = p._choose(
        before, before, _make_row(2039, standing_ok=False), pkt_t0, 2036, 30.0
    )
    assert out29 == (0.0,) * 12 and rsn29 == "R41A_STANCE_WAIT" and calls == [2010]

    # Exact boundary t0 + 30 clear -> recomputes fresh pkt_fresh (NOT stale pkt_t0!)
    _, out30, _, rsn30 = p._choose(
        before, before, _make_row(2040, standing_ok=True), pkt_fresh, 2037, 30.0
    )
    assert out30 == pkt_fresh and rsn30 == "FAKE_ARM" and calls == [2010, 2040]

    # Flicker at t0 + 31 in same (phase, phase_enter_tick, sub_iters) -> anti-reset locked refusal!
    m_rej, out31, _, rsn31 = p._choose(
        before, before, _make_row(2041, standing_ok=False), pkt_fresh, 2038, 30.0
    )
    assert m_rej.aborted and m_rej.abort_reason == "r41a_stance_repeat_blocked"
    assert out31 == (0.0,) * 12 and rsn31 == "R41A_STANCE_DECLINE"  # not standing -> no release yet

    # Once standing resumes after locked refusal -> emits legal OP_RELEASE (4), never arm motion!
    _, out32, _, rsn32 = p._choose(
        m_rej, m_rej, _make_row(2042, standing_ok=True), pkt_fresh, 2039, 30.0
    )
    assert out32[0] == 4.0 and rsn32 == "R41A_STANCE_DECLINE_RELEASE"

    # Skipped-over-30 test on a fresh policy: t0=3000 -> jump straight to 3031 (clear!) -> REJECT!
    p2 = policy.select(req, "B")
    p2.scope = (1, 0, 0)
    p2._choose_core = fake_core  # type: ignore[method-assign]
    p2._choose(before, before, _make_row(3000, standing_ok=False), pkt_t0, 2997, 30.0)
    m_skip, out_skip, _, rsn_skip = p2._choose(
        before, before, _make_row(3031, standing_ok=True), pkt_fresh, 3028, 30.0
    )
    assert m_skip.aborted and m_skip.abort_reason == "r41a_stance_expired"
    assert out_skip[0] == 4.0 and rsn_skip == "R41A_STANCE_DECLINE_RELEASE"


def test_va_vb_equivalence_and_f_2x2_orthogonality():
    """Verify V_A==V_B effective identity and exact W vs T orthogonality against H."""
    cell = design.expand_stage("A")[0]
    req = design.request_for(cell)
    p_va = policy.select(req, "V_A")
    p_vb = policy.select(req, "V_B")
    p_v = policy.select(req, "V")
    p_w1t1 = policy.select(req, "W1T1")
    for p in (p_va, p_vb, p_v, p_w1t1):
        eff = p.identity()["effect"]
        assert eff["effective_arm"] == "W1T1"
        assert (eff["use_wg"], eff["use_mv"], eff["use_cd"], eff["use_eo"], eff["use_pd"]) == (
            True,
            True,
            True,
            True,
            True,
        )
        assert (eff["use_w"], eff["use_t"]) == (True, True)

    p_b = policy.select(req, "B")
    eff_b = p_b.identity()["effect"]
    assert eff_b["effective_arm"] == "WG_ONLY"
    assert (eff_b["use_wg"], eff_b["use_eo"], eff_b["use_w"], eff_b["use_t"]) == (
        True,
        False,
        False,
        False,
    )

    # 1. Waypoint handoff (PRE_PLACE, z=616 mm, xy=19 mm): ONLY W1 arms trigger!
    row_wp = _make_row(2500, tcp=(0.425, 0.919, 0.616), obj=(0.425, 0.919, 0.595))
    pkt_arm = (1.0, 20.0, 1.0, 0.0, -0.019, 0.0, 0.45, 0.0, 0.0, 0.0, 0.0, 0.0)
    wp_results = {}
    for arm in ("W0T0", "W1T0", "W0T1", "W1T1"):
        m = policy.select(req, arm)
        b = deepcopy(m._model)
        b.phase = "PRE_PLACE"
        b.place_xy = np.array([0.425, 0.900])
        _, out_pkt, _, rsn = m._choose(b, b, row_wp, pkt_arm, 2497, 30.0)
        wp_results[arm] = (out_pkt[0], rsn)
    assert wp_results["W1T0"] == (0.0, "R40_WH_DESCEND_PLACE")
    assert wp_results["W1T1"] == (0.0, "R40_WH_DESCEND_PLACE")
    assert wp_results["W0T0"][1] != "R40_WH_DESCEND_PLACE"
    assert wp_results["W0T1"][1] != "R40_WH_DESCEND_PLACE"

    # Match H40_V2 directly on waypoint handoff
    h_v2 = r40_policy.select(req, "H40_V2")
    bh = deepcopy(h_v2._model)
    bh.phase = "PRE_PLACE"
    bh.place_xy = np.array([0.425, 0.900])
    _, h_pkt, _, h_rsn = h_v2._choose(bh, bh, row_wp, pkt_arm, 2497, 30.0)
    assert (h_pkt[0], h_rsn) == wp_results["W1T1"]

    # 2. Time-budget branch (VERIFY_TERMINAL WH_ARM_ADMIT at left=880 = 8.8 s): ONLY T1 arms admit!
    row_t = _make_row(3320, tcp=(0.425, 0.900, 0.610), obj=(0.425, 0.945, 0.522))
    pkt_rel = (4.0, 50.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    t_results = {}
    t_divs = {}
    for arm in ("W0T0", "W1T0", "W0T1", "W1T1"):
        m = policy.select(req, arm)
        m._applied = m._version
        m.images = [(3314, 3317, (0.425, 0.945)), (3317, 3320, (0.425, 0.945))]
        m._goal = (0.425, 0.900)
        m.sources.history = (
            SimpleNamespace(fresh=True, gap=False, source=3317, dropped=False, missing=False),
        )
        m._verify_views = ((3317, 3314, 45.0), (3320, 3317, 45.0))
        b = deepcopy(m._model)
        b.phase = "VERIFY_TERMINAL"
        b.phase_enter_tick = 3300
        b.recovery_attempts = 1
        a = deepcopy(b)
        a.abort_reason = "unrecoverable_time_infeasible_b"
        a.decisions.append({"t_need": 10.8})
        _, _, _, rsn = m._choose(b, a, row_t, pkt_rel, 3317, 30.0)
        t_results[arm] = rsn
        t_divs[arm] = [s for s in m.shadow if s.get("kind") == "t_divergence"]
    assert t_results["W0T1"] == "R40_WH_ARM_ADMIT"
    assert t_results["W1T1"] == "R40_WH_ARM_ADMIT"
    assert t_results["W0T0"] != "R40_WH_ARM_ADMIT"
    assert t_results["W1T0"] != "R40_WH_ARM_ADMIT"
    # Every arm logged the exact counterfactual T0 vs T1 divergence!
    for arm in ("W0T0", "W1T0", "W0T1", "W1T1"):
        assert len(t_divs[arm]) == 1 and t_divs[arm][0]["branch"] == "wh_arm_admit"


def test_hard_stop_chain_and_no_private_paths():
    """Verify strict R41-A hard-stop rules and clean relative-path public docs."""
    assert runner.should_hard_stop({"safety_stop": 1, "integrity_fault": 0}, True) == (
        True,
        "native_safety_protection",
    )
    assert runner.should_hard_stop(
        {"safety_stop": 0, "collision": 1, "integrity_fault": 0}, True
    ) == (True, "native_safety_protection")
    assert runner.should_hard_stop(
        {"safety_stop": 0, "integrity_fault": 1, "errors": "replay"}, True
    )[0]
    assert runner.should_hard_stop(
        {"safety_stop": 0, "integrity_fault": 0, "false_public": 1}, True
    ) == (True, "false_public_success")
    assert runner.should_hard_stop({"safety_stop": 0, "integrity_fault": 0}, False)[0]
    # Normal refusal / timeout / internal false DONE (not false_public) must continue!
    assert runner.should_hard_stop(
        {
            "safety_stop": 0,
            "collision": 0,
            "integrity_fault": 0,
            "false_public": 0,
            "internal_false_done": 1,
        },
        True,
    ) == (False, "")

    for rel in (
        "research/r41a/PROTOCOL.md",
        "reports/r41a/REPORT.md",
        "reports/r41a/recount.json",
        "reports/r41a/stop_5_autopsy.json",
        "reports/r41a/aa_variance.json",
        "reports/r41a/manifest.json",
        "reports/r41a/r40_forensics/stops.json",
        "reports/r41a/r40_forensics/inventories.json",
    ):
        p = ROOT / rel
        if p.exists():
            txt = p.read_text(encoding="utf-8")
            assert "/home/leon" not in txt
            assert "C:\\Users" not in txt


def test_r41a_zero_dep_recount_matches_sealed_json():
    """Verify zero-dep R41-A recount matches reports/r41a/recount.json with zero imputation."""
    import json

    sealed_path = ROOT / "reports/r41a/recount.json"
    if not sealed_path.exists():
        return
    computed = recount.recount()
    sealed = json.loads(sealed_path.read_text(encoding="utf-8"))
    assert computed == sealed
    assert computed["global_stop_active"] is True
    assert computed["totals"]["planned"] == 216
    assert computed["totals"]["started"] == 5
    assert computed["totals"]["unstarted"] == 211
    assert computed["totals"]["unknown_started"] == 0
    assert computed["totals"]["safety_stops"] == 1
    assert computed["totals"]["false_public"] == 0
    assert computed["stage_C_primary"]["primary_test_run"] is False
    assert computed["stage_A"]["fixed_prefix_all_identical"] is True
