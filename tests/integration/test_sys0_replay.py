"""Exercise read-only transport without local assets, WSL or Qt."""

import hashlib
import json
import runpy

import pytest


def test_only_pinned_native_frames(tmp_path, monkeypatch):
    respond = runpy.run_path("scripts/replay_sys0.py")["respond"]
    monkeypatch.setitem(respond.__globals__, "ROOT", tmp_path)
    folder = tmp_path / "review" / "record"
    folder.mkdir(parents=True)
    path = folder / "frames.jsonl"
    frame = dict(model="a", run="x", source="native", q=[0] * 27)
    rec = {"file": "record", "hand_model": "a"}
    idx = {"x": rec}

    def load():
        return respond(tmp_path, idx, dict(op="load", key="x"))

    for n in [27, 25]:
        path.write_text(json.dumps(dict(frame, q=[0] * n)))
        rec["frames"] = hashlib.sha256(path.read_bytes()).hexdigest()
        if n == 27:
            assert load() == ("replay", ["x", [frame]])
        else:
            with pytest.raises(ValueError, match="Not a SYS0"):
                load()
    path.write_text("{}")
    with pytest.raises(ValueError, match="Modified"):
        load()
    with pytest.raises(KeyError):
        respond(tmp_path, idx, dict(op="load", key="../unknown"))
    with pytest.raises(ValueError, match="Read-only"):
        respond(tmp_path, idx, dict(op="demo", key="x"))
