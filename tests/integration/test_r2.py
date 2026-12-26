import pytest

from rua.evaluation.r2 import classify
from rua.studio.feed import Follow, annotate, atomic, connection, own


@pytest.mark.parametrize(
    ("change", "status"),
    [
        ({}, "PASS"),
        ({"callback": None}, "no_callback"),
        ({"read": None}, "input_not_consumed"),
        ({"change": None, "ack": None}, "consumed_not_accepted"),
        ({"ack": 4}, "ack_missing_or_late"),
        ({"late_apply": 1}, "application_after_ack"),
        ({"ack": 0.85}, "stale_ack"),
        ({"complete": False}, "recorder_gap"),
    ],
)
def test_receipts(change, status):
    chain = dict(complete=True, publish=1, callback=1.01, read=1.02, change=1.03, ack=1.04)
    assert classify({**chain, **change}) == status


def test_global_owner(tmp_path, monkeypatch):
    monkeypatch.setattr("rua.studio.feed.RESOURCE", tmp_path / "global")
    with (
        own(tmp_path / "ws", tmp_path / "one"),
        pytest.raises(BlockingIOError),
        own(tmp_path / "ws2", tmp_path / "two"),
    ):
        pass


def test_sources(tmp_path):
    f = Follow(tmp_path)
    assert f.read([], 1) == (None, None)
    s = dict(
        run_id="z",
        model_digest="ok",
        runner_mode="observe",
        lifecycle="RUNNING",
        heartbeat=1,
        pid=99999999,
    )
    p = tmp_path / "native_live/z.json"
    atomic(p, dict(model="wrong", q=[0] * 25, run="z", frame_seq=1, published=1))
    assert f.read([s], 1)[1] is None
    atomic(p, dict(model="ok", q=[0] * 25, run="z", frame_seq=1, published=1))
    assert f.read([s], 1)[1]["frame_seq"] == 1
    p.write_text("{")
    assert f.read([s], 3)[0]["connection"] == "DISCONNECTED"
    assert f.read([s], 3)[1]["frame_seq"] == 1
    assert connection(s, 2.5) == "STALE"
    f.fixed = "z"
    assert f.read([{**s, "run_id": "a"}, s], 1)[0]["run_id"] == "z"
    assert connection({**s, "lifecycle": "FAIL"}, 8) == "FINISHED"
    annotate(tmp_path, "z", 1, "key", "check")
    assert p.read_text() == "{"


def test_initial_hold_is_not_ack(monkeypatch):
    import numpy as np

    from rua.evaluation import r2

    rows = np.zeros((6, 88))
    rows[:, 1] = [2, 3.01, 3.02, 3.03, 3.04, 3.05]
    rows[:, 3] = [9, 1, 2, 3, 4, 5]
    rows[:, 4:6] = 1
    monkeypatch.setattr(r2, "table", lambda *args: rows)
    ev = [(1, "mode", "HOLD"), (2.9, "create", {"value": "2"}), (3, "key", "2")]
    assert r2.hold_chain(None, ev)["class"] == "ack_missing_or_late"
    assert r2.hold_chain(None, ev + [(3.1, "mode", "HOLD")])["class"] == "PASS"


def test_follow_uses_registration_time_and_retains_terminal(tmp_path):
    from rua.studio.feed import statuses

    status = tmp_path / "status"
    for name, started in [("z", 1), ("a", 2)]:
        atomic(
            status / (name + ".json"),
            dict(
                schema="rua-status-2",
                run_id=name,
                started=started,
                runner_mode="batch",
                pid=1,
                lifecycle="RUNNING",
                heartbeat=1,
            ),
        )
    follow = Follow(tmp_path)
    assert follow.read(statuses(tmp_path), 1)[0]["run_id"] == "a"
    records = statuses(tmp_path)
    for item in records:
        item["lifecycle"] = "TECHNICAL_ERROR"
    assert follow.read(records, 4)[0]["lifecycle"] == "TECHNICAL_ERROR"
    assert Follow(tmp_path).read(records, 4) == (None, None)


def test_s0_archive_rejects_wrong_layout(tmp_path):
    from rua.studio.archive import catalogue, replay

    path = tmp_path / "E003-R2/runs/r"
    atomic(path / "manifest.json", dict(model="same", condition="M0", block="pilot"))
    atomic(path / "metrics.json", dict(status="FAIL"))
    atomic(path / "frames.jsonl", dict(q=[1] * 26, source="native", model="same", run="r"))
    assert not catalogue(tmp_path)[str(path)][-1]
    with pytest.raises(ValueError):
        replay(path, "E003-R2")
