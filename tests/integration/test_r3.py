import json

import numpy as np
import pytest

from rua.evaluation.r2 import classify
from rua.evaluation.r3 import offset, timeline


def test_ack_epoch_and_separate_effects():
    m = dict(complete=True, publish=11.0, callback=11.01, read=11.02, change=11.03, ack=10.0)
    assert classify(m) == "stale_ack"
    assert classify(dict(m, ack=11.04, late_apply=1)) == "application_after_ack"
    assert classify(dict(m, read=None, change=None, ack=None)) == "input_not_consumed"
    assert classify(dict(m, ack=13.1)) == "ack_missing_or_late"
    assert classify(dict(m, ack=11.04)) == "PASS"


def test_short_arc():
    assert offset([0, 0, 0, 0, 0, 0, 1], [0.001, 0, 0, 0, 0, 0, -1]) == dict(mm=1, deg=0)


def test_native_event_order_and_missing_ack(tmp_path):
    x = np.zeros((65537, 88))
    for j, (t, k, v) in enumerate(
        [
            (1.0, 3, 0),
            (1.0001, 1, 1),
            (1.0001001, 2, 1),
            (1.0002, 6, 29),
            (1.0003, 7, 0),
            (1.005, 3, 0),
        ],
        1,
    ):
        x[j, :5] = [j, t, 33, k, v]
    x.tofile(tmp_path / "sim2.bin")
    q = np.zeros((2, 32))
    q[:, 0] = [0.999, 1.006]
    q.tofile(tmp_path / "sim.bin")
    e = timeline(tmp_path, [[0.998, "mode", "HOLD"], [0.999, "key", "2"]])
    assert [r["label"] for r in e] == [
        "request",
        "read 0",
        "callback",
        "write",
        "pre-clear 29",
        "cleared 0",
        "read 0",
    ]
    assert e[2]["unknown"] and e[3]["unknown"]
    assert e[2]["interval_ms"] == pytest.approx(7)
    json.dumps(e)


def test_first_issue_precedes_abort(tmp_path, monkeypatch):
    from rua.studio import diagnostic

    (tmp_path / "ros.jsonl").write_text('[0.2,"ee",[0,[0,0,0]]]\n[4.0,"error","timeout"]\n')
    monkeypatch.setattr(diagnostic, "timeline", lambda *_: [dict(t=2.001, label="cleared 0")])
    marks = dict(B_hold=0.25, abort=4.0, R1_drift=1.0)
    diagnostic.diagnostics(
        tmp_path, dict(chain=dict(callback=2.0, **{"class": "input_not_consumed"})), marks, []
    )
    assert marks["first issue"] == 2.001
