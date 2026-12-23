from pathlib import Path

import pytest


def test_feedback_must_advance_after_completion(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "scripts"))
    from r14_cursor import post_event

    # D0 observed completion and the arm callback remained older through all three checks.
    old = {"arm": 629.960670407, "odom": 629.970231476}
    assert not post_event(629.967748687, old, 630.057165364, 630.057348243)
    assert post_event(629.967748687, dict(old, arm=629.98), 630.057165364, 630.057348243)


def test_incremental_conflict_and_truncation(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "scripts"))
    from r14_cursor import ROW, ControlCursor

    path = tmp_path / "sim2.bin"
    a = [
        (1, 0, 1, 1, 0),
        (2, 0, 1, 1, 48),
        (14, 0, 1, 1, 1),
        (3, 27, 0, 0, 0),
        (7, 0, 0, 0, 0),
        (10, 0, 0, 0, 0),
    ]
    with path.open("wb") as f:
        f.write(bytes(ROW.size))
        for i, row in enumerate(a, 1):
            f.write(ROW.pack(i, 0.01, 77, *row, 1))
        f.write(bytes(ROW.size * 3))
    cursor = ControlCursor(tmp_path, 77)
    assert cursor.update("0")[1][8] == 1
    assert cursor.update("0")[0][4] == 27 and cursor.seen == 6
    with path.open("r+b") as f:
        f.seek(ROW.size * 7)
        f.write(ROW.pack(7, 0.013, 77, 16, 0, 0, 0, 0, 0))
    with pytest.raises(RuntimeError, match="conflict"):
        cursor.update("0")
    path.write_bytes(b"")
    with pytest.raises(RuntimeError, match="identity"):
        cursor.update("0")
