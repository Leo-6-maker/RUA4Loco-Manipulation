"""Only synthetic votes and pair summaries. No physical runner called."""

import sys

import pytest

from research.r35b import matrix13 as m
from research.r35b.async31 import execute as e


def test_registered_pairs_and_denial(monkeypatch):
    ctx = m.locked("B3")
    e.preflight(ctx)
    ctx["review"] = e.review_template(ctx, "a" * 40)
    e.validate(ctx, None)
    for cell in ctx["cells"]:
        inputs, lines, ref = e.spec(ctx, cell)
        assert lines == [e.INIT] and ref is None
        assert inputs["async_rt"] and inputs["family"] == "F1" and inputs["seed"] == 0
        assert inputs["delay_ms"] == cell["delay_ms"]
    with pytest.raises(ValueError):
        e.spec(ctx, dict(ctx["cells"][0], delay_ms=1))
    ctx["review"]["launch_allowed"] = True
    with pytest.raises(ValueError):
        e.validate(ctx, None)
    monkeypatch.delenv("RUA_REVIEW_DIR", raising=False)
    monkeypatch.setattr(sys, "argv", ["b3", "--launch"])
    monkeypatch.setattr(m, "_host", lambda *_: pytest.fail("unexpected host"))
    assert m.cli("B3", e.preflight, e.validate, e.spec, e.check, e.summary) == 1


def synthetic():
    ctx = m.locked("B3")
    rows = []
    for c in ctx["cells"]:
        hit = c["delay_ms"] == 40 and c["repeat"] == 2
        r1 = c["scheduler"] == "R1"
        r = {**c, **dict.fromkeys(e.FLAGS, True), **dict.fromkeys(e.COSTS, 0)}
        r.update(
            terminal_busy_count=int(hit and not r1),
            red_lines=[],
            validated=True,
            status="synthetic",
            reason="synthetic",
            delay_distributions_by_clock={},
        )
        if hit and r1:
            r.update(conflict_withdrawals=1, withdrawals=1, effective_replacements=1, redecisions=1)
        if hit and not r1:
            r["full_acceptance"] = False
        rows.append(r)
    return ctx, rows


def test_all_four_strata():
    ctx, r = synthetic()
    out = e.summary(ctx, r)
    assert out["endpoints_met"] and out["mechanism_supported"]
    assert len(out["strata"]) == 4 and len(out["failed_runs"]) == 2
    assert out["r1_40"]["passes"] == dict.fromkeys(e.FLAGS, 6)
    assert all(g["complete_pairs"] == 3 for g in out["strata"])
    assert sum(p["first"] == "R0" for g in out["strata"] for p in g["directions"]) == 6
    assert [g["mechanism"] for g in out["strata"]] == ["untriggered", "observed"] * 2
    assert out["strata"][1]["directions"][1]["delta_R1_minus_R0"]["terminal_busy_count"] == -1


@pytest.mark.parametrize("route,delay", [("direct", 0), ("direct", 40), ("xr", 0), ("xr", 40)])
@pytest.mark.parametrize("key", [*e.FLAGS, e.BUSY, "red_lines"])
def test_any_primary_loss_or_red_line_blocks(route, delay, key):
    ctx, r = synthetic()
    row = next(
        x
        for x in r
        if x["transport"] == route and x["delay_ms"] == delay and x["scheduler"] == "R1"
    )
    row[key] = ["false_verified"] if key == "red_lines" else 1 if key == e.BUSY else False
    out = e.summary(ctx, r)
    assert not out["endpoints_met"] and not out["mechanism_supported"]


@pytest.mark.parametrize(
    "key", [e.BUSY, "conflict_withdrawals", "effective_replacements", "redecisions", "validated"]
)
def test_unchallenged_or_unproved_mechanism(key):
    ctx, r = synthetic()
    for x in r:
        if x["transport"] == "xr" and x["delay_ms"] == 40:
            x[key] = 0
    out = e.summary(ctx, r)
    assert out["endpoints_met"] and not out["mechanism_supported"]


def test_no_inference_from_unvalidated_or_unpaired_busy():
    ctx, r = synthetic()
    for x in r:
        if x["terminal_busy_count"]:
            x["validated"] = False
    assert not e.summary(ctx, r)["mechanism_supported"]
    for x in r:
        x["validated"] = True
        if x["delay_ms"] and x["scheduler"] == "R0":
            x["terminal_busy_count"] = int(x["repeat"] == 1)
    assert not e.summary(ctx, r)["mechanism_supported"]


def test_missing_and_moved_cells():
    ctx, r = synthetic()
    assert e.summary(ctx, [])["r1_40"]["observed_busy"] is None
    out = e.summary(ctx, r[:-1])
    assert out["missing"] == [r[-1]["run_id"]] and not out["endpoints_met"]
    r[0][e.FLAGS[0]] = None
    assert not e.summary(ctx, r)["endpoints_met"]
    for bad in (r[1:], r + [r[0]], list(reversed(r))):
        with pytest.raises(ValueError):
            e.summary(ctx, bad)


def test_distinct_sessions(monkeypatch, tmp_path):
    ctx, r = synthetic()
    ctx["review"] = {}
    c = ctx["cells"][0]
    monkeypatch.setattr(e.judge, "audit", lambda *_: r[0].copy())
    monkeypatch.setattr(
        e,
        "load",
        lambda *_: dict(pid=4, ns=1, run_id=c["run_id"], session_id="a", transport_id="b"),
    )
    row = e.check(tmp_path, c, ctx, [])
    with pytest.raises(ValueError, match="reused session"):
        e.check(tmp_path, c, ctx, [row])
