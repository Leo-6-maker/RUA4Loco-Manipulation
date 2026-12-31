"""CPU-only negative controls for the B4.3 assignment and evidence interface."""

import copy
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r35b import b13_evidence, matrix13
from research.r35b.b2.intake import load
from research.r35b.b4 import adjudicate as a
from research.r35b.b4 import execute as e
from research.r35b.b4.phase import GUARD_NS, allocations


def test_default_preflight_and_inspection_never_launch(monkeypatch, tmp_path, capsys):
    ctx = e.locked()
    assert [r["pair"] for r in ctx["cells"]] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]
    assert all(r["transport"] == "xr" and r["delay_ms"] == 0 for r in ctx["cells"])
    monkeypatch.setattr(e, "_host", lambda *args: pytest.fail("unexpected host call"))
    monkeypatch.setattr(sys, "argv", ["cpu"])
    assert e.cli() == 0
    result = json.loads(capsys.readouterr().out)
    assert (
        not result["approved"] and not result["launch_allowed"] and result["physical_starts"] == 0
    )
    monkeypatch.setattr(sys, "argv", ["cpu", "--inspect", str(tmp_path)])
    (tmp_path / "review.json").write_text(json.dumps(e.review_template(ctx, "1" * 40)))
    assert e.cli() == 0 and json.loads(capsys.readouterr().out)["review_checked"]


def test_review_is_not_a_grant(monkeypatch):
    ctx = e.locked()
    version = "1" * 40
    r = e.review_template(ctx, version)
    for v in [r, dict(r, stage="B3"), dict(r, stage="G3"), {}, dict(r, count=12)]:
        with pytest.raises(ValueError):
            matrix13.check_decision(ctx, r, version, v)
    for k, v in (
        ("cells", 13),
        ("pairs", 7),
        ("execution_sha", "2" * 40),
        ("launch_allowed", True),
    ):
        with pytest.raises(ValueError):
            e.validate(ctx, dict(r, **{k: v}), version)

    def read(*args):
        return {
            (
                "remote",
                "get-url",
                "origin",
            ): "https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git",
            ("rev-parse", "HEAD"): version,
            ("status", "--porcelain"): "",
            ("rev-parse", "origin/main"): e.PLAN,
        }[args]

    monkeypatch.setattr(e, "_git", read)
    with pytest.raises(ValueError, match="subsequent main"):
        e.authority(ctx, r, version)


def test_source_and_fixed_inputs_bound(monkeypatch, tmp_path):
    cfg = load(e.CONFIG)
    monkeypatch.setattr(e, "CONFIG", tmp_path / "b4" / "config.json")
    monkeypatch.setattr(
        e,
        "load",
        lambda path: cfg if path == e.CONFIG else load(Path("research/r35b/async31/config.json")),
    )
    cfg["capture_limit_ms"] = 26
    with pytest.raises(ValueError, match="changed B4"):
        e.locked()


def test_real_receipt_only():
    assert a.treatment(None, None, 7)["status"] == "absent"
    assert a.treatment(5, None, 7)["status"] == "insufficient"
    row = dict(proposal_tick=5, application=None, send=None, disposition="withdrawn")
    assert a.treatment(5, row, 7) == dict(status="withdrawn", actual=None)
    row.update(application=dict(tick=12))
    with pytest.raises(ValueError):
        a.treatment(5, row, 7)
    row.update(send={"send_ns": 1}, disposition="rejected")
    assert a.treatment(5, row, 7) == dict(status="achieved", actual=7)
    assert a.treatment(5, row, 6) == dict(status="deviated", actual=7)


def test_trace_timing_and_interruption():
    goal = dict(ordinal=2, cid=21, tick=100)
    cell = allocations()[0]
    mark = dict(
        cid=21,
        ordinal=2,
        proposal_tick=100,
        trigger_tick=105,
        release_tick=105,
        enter_ns=10,
        release_ns=20 + GUARD_NS,
        release_visible_ns=20,
        status="released",
    )
    s = SimpleNamespace(rows=[((100,), 1), ((105,), 19)], visibility_ns=[2, 20])
    cmd = dict(
        cid=21,
        proposal_tick=100,
        xr=dict(dispatch_ns=9),
        send={"send_ns": 100 + GUARD_NS},
        vote=dict(latest_tick=105, wait_start_ns=21 + GUARD_NS, gate_ns=30 + GUARD_NS),
    )
    a.validate_trace(s, cell, dict(target=[mark]), goal, cmd)
    for m in (
        [],
        [mark, mark],
        [dict(mark, release_ns=GUARD_NS + 19)],
        [dict(mark, release_tick=106)],
        [dict(mark, ordinal=5)],
        [dict(mark, status="interrupted")],
    ):
        with pytest.raises(ValueError):
            a.validate_trace(s, cell, dict(target=m), goal, cmd)
    s.visibility_ns = [2, 21]
    with pytest.raises(ValueError):
        a.validate_trace(s, cell, dict(target=[mark]), goal, cmd)


def test_red_lines_and_negative_control():
    base = dict(red_lines=[], safety_stop=False, unresolved=0, validated=True)
    app = dict(accepted=True, tick=7, evidence="one", apply_step=5785)
    assert a.red_lines([app], base) == []
    assert a.red_lines([app, dict(app, accepted=False, apply_step=None)], base) == [
        "multiple_same_drain"
    ]
    assert a.red_lines([dict(app, apply_step=None)], base) == ["accepted_without_effect"]
    assert a.red_lines([dict(app, evidence="same_drain_overlap")], base) == ["overlap"]
    assert a.red_lines([], dict(base, unresolved=1)) == ["protection_or_unresolved"]


def test_itt_incomplete_and_distinct_comparison_axes(tmp_path, monkeypatch):
    ctx = {"cells": allocations()}
    r = a.summary(ctx, [], tmp_path)
    assert len(r["assignments"]) == 12 and len(r["by_phase"]) == 12 and len(r["by_scheduler"]) == 6
    assert all(x["observed"]["status"] == "not_checked" for x in r["assignments"])
    runs = [dict(c, treatment=dict(status="achieved"), red_lines=[]) for c in ctx["cells"]]

    def compare(*args):
        return dict(
            matched=True,
            status="matched",
            cells=[{}, {}],
            action_changed=False,
            first_payload_difference=None,
        )

    monkeypatch.setattr(a.prefix, "compare", compare)
    r = a.summary(ctx, runs, tmp_path)
    assert all(
        x["phase_prediction_rejected"] is None and x["no_scheduler_action_change"]
        for x in r["by_scheduler"]
    )
    assert all(
        x["phase_prediction_rejected"] and x["no_scheduler_action_change"] is None
        for x in r["by_phase"]
    )
    bad = copy.deepcopy(runs)
    bad[0]["treatment"]["status"] = "deviated"
    assert not a.summary(ctx, bad, tmp_path)["by_scheduler"][0]["same_state_comparison"]
    with pytest.raises(ValueError):
        a.summary(ctx, list(reversed(runs)), tmp_path)


def test_sealed_real_ordinal_including_withdrawals():
    path = os.getenv("RUA_B4_PREFIX_B3")
    if not path:
        pytest.skip("optional raw B3 originals")
    n = 0
    for folder in sorted(Path(path).glob("b3_xr_*_R?")):
        b13_evidence.verify_seal(folder)
        s = b13_evidence.restore(folder, load(folder / "result.json"))
        trace = a.descent.replay(folder)
        rows = [
            dict(
                op=int(p[0]),
                decision_index=i,
                proposal_tick=t,
                cid=int(p[1]),
                application=None,
                disposition="withdrawn" if int(p[1]) in s.withdrawn else "unknown",
            )
            for i, (t, _, _, _, p) in enumerate(s.decisions)
            if p[0]
        ]
        for ordinal in (2, 5):
            q = a.measured(s, dict(arm_ordinal=ordinal, rx_target_minus_proposal_ticks=7), rows)
            target = next(x for x in trace["decisions"] if x["ordinal"] == ordinal)
            assert q["cid"] == target["cid"] and q["proposal_tick"] == target["tick"]
            assert (q["status"] == "withdrawn") == target["rolled_back"]
            assert q["actual"] is None
            n += 1
    assert n == 24
