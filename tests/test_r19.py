"""Research decisions have no actuator-facing interface."""

from dataclasses import replace

import pytest

from rua.evaluation.admission import fixture, normalize, truth
from rua.harness.admission import Atom, Source, bounds, decide, receipt


@pytest.mark.parametrize(
    "key,last", [("P01", "ALLOW"), ("N04", "REJECT"), ("U01", "DEFER"), ("F02", "REJECT")]
)
def test_minimum(key, last):
    assert decide(normalize(fixture(key))).combined[-1] == last


def test_points():
    yes = Atom(True, 1, "a", 1)
    no = replace(yes, value=False)
    unknown = replace(yes, value=None)
    assert bounds(
        {1: [yes, no], 3: [replace(no, at=3, through=3), replace(yes, at=3, through=3)]}
    ) == (set(), set())
    assert bounds({1: [yes], 3: [unknown]}) == ({1}, {1, 3})
    assert bounds({2: [yes]}) == (set(), {2})
    assert bounds({1: [replace(yes, clock="sim")]}) == (set(), {1})


def test_edges_and_latch():
    p = normalize(fixture("P01"))
    assert decide(replace(p, until=p.cut)).combined[0] == "REJECT"
    assert decide(replace(p, until=p.cut + 1)).combined[0] == "ALLOW"
    assert decide(replace(p, trips=(1,))).combined[0] == "PROTECT"
    assert decide(replace(p, trips=(p.cut + 1,))) == decide(p)
    assert decide(replace(p, preview_return=p.cut + 1)).combined[0] == "DEFER"
    assert decide(replace(p, preview_return=p.cut + 1, until=p.cut)).combined[0] == "REJECT"


def test_age_and_reordering():
    p = normalize(fixture("P01"))
    x = Source(1, p.cut - 100_000_000, p.cut, p.generation)
    for age, want in [(0, "ALLOW"), (1, "REJECT")]:
        assert decide(replace(p, arm=(replace(x, stamp=x.stamp - age),))).bare[0] == want
    assert decide(replace(p, arm=(replace(x, clock="sim"),))).bare[0] == "DEFER"
    assert decide(replace(p, arm=(x, replace(x, seq=0)))).bare[0] == "REJECT"
    assert decide(replace(p, arm=(replace(x, generation=3),))).bare[0] == "REJECT"
    assert decide(replace(p, arm=(x, replace(x, seq=0, seen=p.cut + 1)))).bare[0] == "ALLOW"


def test_receipts():
    rows = [(10, 2, "target", True), (11, 2, "selection", True)]
    assert receipt(rows, 9, 2, "target") is None
    assert receipt(rows, 10, 2, "target") is True
    assert receipt(rows, 10, 2, "selection") is None
    assert receipt(rows[::-1], 11, 2, "selection") is True
    assert receipt(rows + [(10, 2, "target", False)], 11, 2, "target") is False
    assert receipt(rows, 11, 3, "target") is None


def test_prefix_independent_of_future():
    s = fixture("P01")
    for x in (
        replace(s, trips=(s.cut + 1,)),
        replace(
            s, cancellations=(s.cut + 9,), receipts=s.receipts + ((s.cut + 1, 2, "target", False),)
        ),
    ):
        assert decide(normalize(x)) == decide(normalize(s))
        assert truth(x) == truth(s)


def test_reobserve_without_extension():
    s = fixture("U01")
    new = replace(s, receipts=((s.cut, 2, "target", True),))
    assert decide(normalize(new)).combined[-1] == "ALLOW"
    assert decide(normalize(replace(new, cut=s.until))).combined[-1] == "REJECT"


def test_paired_scope():
    from rua.evaluation.admission import paired

    assert paired([])["S3"]["missed"]["fraction"] is None
    with pytest.raises(ValueError):
        paired([{"opportunity": "x"}] * 2)


def test_masked_recovery():
    p = fixture("U02")
    for at, want in [(p.cut + 1, "DEFER"), (p.cut, "ALLOW")]:
        x = replace(p, receipts=p.receipts + ((at, 2, "selection", True),))
        assert decide(normalize(x)).combined[-1] == want


def test_permit_ignores_identity_hints():
    from rua.harness.revocation import Authority, Ledger, Permit

    for old, new in [("M07", "M11"), ("M11", "M07"), ("q", "z")]:
        a = Authority("r", "s", "o", "b", "m")
        g = Ledger(a)
        p = Permit(a, old, 1, 0, 20, "v", b"same")
        assert g.request(p, 1) == "NEW" and g.bind(p, 1)
        assert g.cancel(p, lambda: None)
        assert g.request(p, 2) == "QUERY" and not g.bind(p, 2)
        renewed = replace(p, key=new, seq=2)
        assert g.request(renewed, 2) == "NEW" and g.bind(renewed, 2)
        g.close()
