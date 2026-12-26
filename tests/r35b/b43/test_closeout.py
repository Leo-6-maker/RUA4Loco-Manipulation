"""Frozen result projection and falsification probes. No simulator or launch imports."""

import json

import pytest

from research.r35b.b43 import recount as r


def case(index):
    row = r.tables("episodes.csv")[index]
    events = [json.loads(s) for s in (r.REPORT / "events.jsonl").read_text().splitlines()]
    design = json.loads((r.ROOT / "research/r35b/b4/B4_CONTACT_DESIGN.json").read_bytes())
    evidence = json.loads((r.REPORT / "observations.json").read_bytes())
    return (
        row,
        design["cells"][index],
        [x for x in events if x["run_id"] == row["run_id"]],
        evidence[index],
    )


def test_closeout():
    r.run()
    rows = r.tables("episodes.csv")
    assert len(rows) == 12
    assert all(x["started"] == x["at42"] == "True" and x["status"] == "achieved" for x in rows)
    assert all(x["drives"] == "5" and x["over_6mm"] == "False" for x in rows)
    assert sum(x["full"] == "True" for x in rows) == 8


@pytest.mark.parametrize(
    "field,value",
    [("actual", "7"), ("dual_error_mm", "0"), ("evidence_sha256", "0"), ("run_id", "b4_02")],
)
def test_false_assignment_or_measurement(field, value):
    row, *rest = case(0)
    with pytest.raises(ValueError):
        r.verify(dict(row, **{field: value}), *rest)


def test_rollback_cannot_have_receipt():
    row, design, commands, obs = case(2)
    next(c for c in commands if c["state"] == "withdrawn")["rx_tick"] = 7
    with pytest.raises(ValueError, match="phantom"):
        r.verify(row, design, commands, obs)


def test_busy_does_not_authorize_verified():
    row, design, commands, obs = case(3)
    with pytest.raises(ValueError, match="false acceptance"):
        r.verify(dict(row, terminal="verified", full="True"), design, commands, obs)
    with pytest.raises(ValueError, match="ID reuse"):
        r.verify(row, design, commands + [commands[-1]], obs)
