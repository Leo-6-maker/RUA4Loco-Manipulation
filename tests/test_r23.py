"""Small physical controls, independent of the numerical OCS2 installation."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(Path("research/r23").resolve()))
    import brake
    import handoff
    import outcomes

    return handoff, outcomes, brake


@pytest.mark.parametrize(
    ("scene", "method", "old", "success"),
    [
        ("clean", "XD", 0, 1),
        ("unsent", "Stop", 0, 1),
        ("tail", "XC", 1, 0),
        ("tail", "Wait1", 1, 0),
        ("tail", "XD", 1, 1),
        ("tail", "Check", 0, 1),
        ("same", "XC", 1, 1),
        ("same", "Stop", 0, 1),
        ("lost", "XD", 1, 0),
        ("slow", "XD", 1, 0),
        ("moving", "Check", 1, 1),
        ("moving", "Stop", 0, 1),
    ],
)
def test_release_boundary(modules, scene, method, old, success):
    h, o, _ = modules
    a, e = h.trial(141, scene, method)
    r = o.score(a, e)
    assert r["old_motion"] == old and r["task"] == success
    assert r["old_reissue"] == 0 and r["stopped"] == 0
    if method == "XD":
        if scene == "clean":
            assert r["early_start"] == 0
        assert r["before_retirement"] == 0
    if method == "Stop":
        assert r["clean_task"] == 1


def test_unmatched_retirement(modules):
    h, _, _ = modules
    g = h.Gate("XD")
    try:
        g.send(0, h.cmd("a", "observe"), 1, lambda *_: None)
        g.revoke(20)
        g.receipt(replace(g.p, seq=2), True)
        assert not g.ready(30, False)
        g.receipt(g.p, False)
        assert not g.ready(31, False)
    finally:
        g.close()


def test_cancellation_travel_is_not_zero(modules):
    _, _, b = modules
    a = b.run(141, 61, 0)
    c = b.run(141, 61, 1)
    np.testing.assert_array_equal(a[:62], c[:62])
    assert b.measure(a, 61, 0)["coast"] > 0
    assert b.measure(a, 61, 0)["entered"] == 0
    assert b.measure(c, 61, 1)["entered"] == 1


def test_new_id_same_target(modules):
    h, _, _ = modules
    g = h.Gate("Check")
    try:
        box = []

        def send(p, c):
            box.append((p, c))

        g.send(0, h.cmd("old", "observe"), 1, send)
        g.revoke(20)
        g.send(30, h.cmd("new", "observe"), 2, send)
        assert not g.consume(33, *box[0])
        assert g.consume(33, *box[1])
    finally:
        g.close()
