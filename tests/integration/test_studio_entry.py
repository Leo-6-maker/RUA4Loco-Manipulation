"""Entry points must never relabel a small-model skill as native playback."""

import json

import pytest

from rua.studio.archive import catalogue, native_demo
from rua.studio.native import digest
from rua.studio.worker import Sandbox


def archive(root, run, condition, start, *, end="HOLD", model="go2", passed=True):
    folder = root / "E003-R2" / "runs" / run
    folder.mkdir(parents=True)
    spec = dict(condition=condition, block="confirm", started=start, model=model)
    info = dict(run=run, source="native", model=model, q=[0] * 25)
    frames = [dict(info, mode="WBC", applied=1, t=0), dict(info, mode=end, applied=1, t=2)]
    (folder / "frames.jsonl").write_text("".join(json.dumps(f) + "\n" for f in frames))
    (folder / "manifest.json").write_text(json.dumps(spec))
    (folder / "metrics.json").write_text(json.dumps(dict(status="PASS" if passed else "FAIL")))
    (folder / "hashes.json").write_text(json.dumps({p.name: digest(p) for p in folder.iterdir()}))
    return folder


def test_native_demo_selects_verified_wbc_once(tmp_path):
    archive(tmp_path, "hold", "H0", 1)
    first = archive(tmp_path, "earlier", "E2", 2)
    archive(tmp_path, "later", "E2", 3)
    archive(tmp_path, "wrong", "E2", 0, model="other")
    archive(tmp_path, "failed", "E2", 0, passed=False)
    archive(tmp_path, "missing_hold", "E2", 0, end="WBC")
    index = catalogue(tmp_path)
    index["newest"] = ["2099", "playground", "pick_place", "none", 42, True]
    key, frames = native_demo(index, "go2")
    assert key == str(first)
    assert [f["mode"] for f in frames] == ["WBC", "HOLD"]
    assert all(f["source"] == "native" and len(f["q"]) == 25 for f in frames)
    (first / "frames.jsonl").write_text("invalid")
    assert native_demo(index, "go2")[0].endswith("/later")


def test_no_implicit_sandbox_or_demo_fallback(tmp_path):
    assert Sandbox().session is None
    folder = archive(tmp_path, "different", "E2", 1, model="other")
    index = catalogue(tmp_path)
    index["newest"] = ["2099", "skills", "pick_place", "none", 42, True]
    with pytest.raises(ValueError, match="Go2-X5"):
        native_demo(index, "go2")
    (folder / "metrics.json").write_text("{}")
    with pytest.raises(ValueError, match="Go2-X5"):
        native_demo(index, "other")
