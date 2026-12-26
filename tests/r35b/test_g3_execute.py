"""No physical inputs or plant. Check projection, denial and report denominators."""

import sys

import pytest

from research.r35b import matrix13
from research.r35b.g3 import execute as g


def test_matrix_projection():
    ctx = matrix13.locked("G3")
    g.preflight(ctx)
    ctx.update(review=dict(integration_sha="b" * 40), f7=g.intake.SCRIPTS["F7"])
    for cell in ctx["cells"]:
        inputs, lines, ref = g.spec(ctx, cell)
        assert (
            inputs["scheduler"] == "R0" and inputs["delay_ms"] == 0 and inputs["async_rt"] is False
        )
        assert lines == g.intake.SCRIPTS[cell["family"]]
        assert bool(ref) == (cell["transport"] == "reference")
        assert cell["family"] not in cell["run_id"]
    ctx["f7"] = [g.intake.INIT]
    with pytest.raises(ValueError):
        g.spec(ctx, ctx["cells"][-1])
    with pytest.raises(ValueError):
        g.spec(ctx, dict(ctx["cells"][0], scheduler="R1"))
    ctx["config"]["segments"] = {}
    with pytest.raises(ValueError):
        g.preflight(ctx)


def test_deny_before_host(monkeypatch):
    monkeypatch.delenv("RUA_REVIEW_DIR", raising=False)
    monkeypatch.setattr(sys, "argv", ["g3", "--launch"])
    monkeypatch.setattr(matrix13, "_host", lambda *_: pytest.fail("host reached"))
    assert matrix13.cli("G3", g.preflight, g.validate, g.spec, g.check, g.summary) == 1


def sample():
    ctx = matrix13.locked("G3")
    rows = []
    for c in ctx["cells"]:
        streams = {
            k: dict(equal=True, raw_sha256=["wall1", "wall2"], normalized_sha256=["a", "a"])
            for k in (*g.parity.BINARY, *g.parity.HEADER)
        }
        pairs = [
            dict(left=r["run_id"], right=c["run_id"], equal=True, streams=streams)
            for r in rows
            if r["family"] == c["family"]
        ]
        rows.append(dict(**c, accepted=True, pairs=pairs, red_lines=[]))
    return ctx, rows


def test_independent_fidelity_and_task():
    ctx, rows = sample()
    out = g.summary(ctx, rows)
    assert out["passed"] and out["matching_normalized"] == 84 and out["matching_raw"] == 0
    assert out["counts"]["public"] == dict(allocated=8, passed=8)
    assert out["counts"]["time_refusal"]["allocated"] == 3
    rows[-1]["accepted"] = False
    out = g.summary(ctx, rows)
    assert not out["passed"] and out["fidelity"] and not out["task_acceptance"]
    rows[-1]["accepted"] = True
    rows[-1]["pairs"][0]["streams"]["states.bin"]["normalized_sha256"][1] = "diff"
    out = g.summary(ctx, rows)
    assert out["task_acceptance"] and not out["fidelity"] and not out["passed"]


def test_missing_order_and_extra_pair():
    ctx, rows = sample()
    out = g.summary(ctx, rows[:-1])
    assert len(out["missing_pairs"]) == 2 and not out["passed"]
    assert g.summary(ctx, [])["counts"]["all"] == dict(allocated=12, passed=0)
    with pytest.raises(ValueError):
        g.summary(ctx, rows[1:])
    rows[-1]["pairs"].append(rows[-1]["pairs"][0])
    with pytest.raises(ValueError):
        g.summary(ctx, rows)


def test_retain_first_diff_on_failed_acceptance(tmp_path, monkeypatch):
    ctx, rows = sample()
    ctx.update(review={}, segments={})

    def reject(*args):
        raise ValueError("bad receipt")

    monkeypatch.setattr(g.audit, "audit", reject)
    monkeypatch.setattr(g.parity, "compare", lambda *_: dict(equal=False, first=8))
    out = g.check(tmp_path, ctx["cells"][1], ctx, rows[:1])
    assert not out["accepted"] and len(out["red_lines"]) == 2
    assert out["pairs"][0]["first"] == 8
