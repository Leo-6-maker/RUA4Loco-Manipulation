"""CPU-only checks. Never invoke the bootstrap, matrix or testbed."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from research.r35b import island13 as island
from research.r35b.b2.intake import SCRIPTS

G3, B3 = island.PLANS


def test_frozen_inventory_and_original_manifest():
    report = json.loads((island.ROOT / "reports/r35b/b13/assets.json").read_bytes())
    g2 = island._g2()
    assert report["isolation_executed"] is report["physics_started"] is False
    assert report["manifest_sha256"] == island.G2_SHA
    assert report["assets"] == g2["physics_assets"] and len(report["assets"]) == 11
    assert report["private_cache_template"] == g2["private_cache_before_launch"]
    assert len(report["private_cache_template"]) == 30
    assert report["plan_sha256"] == {k: v for k, (_, v) in island.PLANS.items()}
    assert set(island._paths()) == set(report["assets"])


def test_all_simulator_scripts_are_bound():
    for name, n in ((G3, 12), (B3, 24)):
        cells = island._plan(name)["cells"]
        assert len(cells) == n
        for cell in cells:
            lines = SCRIPTS[cell.get("family", "F1")]
            assert island._script(name, cell["run_id"], lines) == ("\n".join(lines) + "\n").encode()


@pytest.mark.parametrize("module", [B3, G3])
def test_reject_unknown_or_misassigned_script(module):
    cid = island._plan(module)["cells"][0]["run_id"]
    for lines in (SCRIPTS["F2"], [], ["x\ny"], ["CUBE_INIT 0.435 0.000 0.521"]):
        with pytest.raises(ValueError):
            island._script(module, cid, lines)
    with pytest.raises(ValueError):
        island._script(module, "not-a-cell", SCRIPTS["F1"])


@pytest.mark.parametrize("name", ["other", "run.py", "research.r35b.run", "/tmp/agent"])
def test_no_arbitrary_entry_or_direct_cell(name):
    with pytest.raises(ValueError):
        island._command([".venv/bin/python", "-B", "-m", name, "--inner"])
    with pytest.raises(ValueError):
        island._command([".venv/bin/python", "-B", "-m", G3, "--cell", name])


def test_canonical_child_collision(tmp_path):
    run = tmp_path / "cell"
    island._destination(run, tmp_path)
    run.mkdir()
    for invalid in (run, Path("relative"), tmp_path / "x" / "y", tmp_path / ".." / "cell"):
        with pytest.raises(ValueError):
            island._destination(invalid, tmp_path)


def test_cache_corruption_and_extra_file(tmp_path):
    p = tmp_path / "template"
    p.mkdir()
    lib = p / "library.bin"
    lib.write_bytes(b"cpu fixture")
    frozen = island._cache(p)
    assert frozen == {"library.bin": hashlib.sha256(b"cpu fixture").hexdigest()}
    lib.write_bytes(b"cpu-fixture")
    assert frozen != island._cache(p)
    with pytest.raises(ValueError):
        island._pinned(lib, frozen["library.bin"])
    lib.write_bytes(b"cpu fixture")
    (p / "extra").touch()
    assert frozen != island._cache(p)


def test_host_environment_cannot_claim_isolation(monkeypatch):
    monkeypatch.delenv("RUA_EXEC_SHA", raising=False)
    with pytest.raises(ValueError, match="RUA_EXEC_SHA"):
        island.verify_isolation()


def test_lock_is_held_not_just_open(tmp_path, monkeypatch):
    # Deliberately distinct from the host's physical lock.
    fcntl = pytest.importorskip("fcntl")
    lock = tmp_path / "fixture"
    monkeypatch.setattr(island, "LOCK", lock)
    with lock.open("xb") as shared, lock.open("rb") as other:
        monkeypatch.setenv("RUA_LOCK_FD", str(shared.fileno()))
        with pytest.raises(ValueError, match="unlocked"):
            island.lock_fd()
        fcntl.flock(shared, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert island.lock_fd() == shared.fileno()
        monkeypatch.setenv("RUA_LOCK_FD", str(other.fileno()))
        with pytest.raises(BlockingIOError):
            island.lock_fd()


@pytest.fixture
def consumed(tmp_path, monkeypatch):
    # Temporary evidence only. No real lock, reviewer decision, subprocess or launcher.
    fcntl = pytest.importorskip("fcntl")
    monkeypatch.setattr(island, "LOCK", tmp_path / "synthetic.lock")
    monkeypatch.setattr(island, "USED", tmp_path / "synthetic.store")
    with island.LOCK.open("xb") as locked:
        fcntl.flock(locked, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name in ("output", "review", "other"):
            (tmp_path / name).mkdir()
        for k, v in dict(
            RUA_ISLAND_MODULE=G3,
            RUA_LOCK_FD=str(locked.fileno()),
            RUA_APPROVAL_SHA="0" * 64,
            RUA_EXEC_SHA="0" * 40,
            RUA_CONFIGURATION_SHA="0" * 64,
            RUA_R35B_OUTPUT_ROOT=str(tmp_path / "output"),
            RUA_REVIEW_DIR=str(tmp_path / "review"),
        ).items():
            monkeypatch.setenv(k, v)
        fd = island._consume(os.environ)
        try:
            monkeypatch.setenv("RUA_CONSUMPTION_FD", str(fd))
            assert island.pass_fds() == (locked.fileno(), fd)
            yield island._stamp(os.environ)
        finally:
            os.close(fd)


def test_grant_is_spent_even_with_a_fresh_output(consumed, tmp_path, monkeypatch):
    monkeypatch.setenv("RUA_R35B_OUTPUT_ROOT", str(tmp_path / "other"))
    with pytest.raises(FileExistsError):
        island._consume(os.environ)
    with pytest.raises(ValueError):
        island.pass_fds()


def test_identical_marker_cannot_replace_inherited_file(consumed):
    path, raw = consumed
    copy = path.with_suffix(".copy")
    copy.write_bytes(raw)
    copy.chmod(0o400)
    copy.replace(path)
    with pytest.raises(ValueError):
        island.pass_fds()


@pytest.mark.parametrize(
    "name", ["RUA_EXEC_SHA", "RUA_CONFIGURATION_SHA", "RUA_ISLAND_MODULE", "RUA_APPROVAL_SHA"]
)
def test_grant_cannot_be_reassigned(consumed, monkeypatch, name):
    monkeypatch.setenv(name, B3 if name == "RUA_ISLAND_MODULE" else "1" * len(os.environ[name]))
    with pytest.raises((ValueError, FileNotFoundError)):
        island.pass_fds()


def test_grant_pins_directory_identity(consumed, tmp_path):
    d = tmp_path / "review"
    d.rename(tmp_path / "previous_review")
    d.mkdir()
    with pytest.raises(ValueError):
        island.pass_fds()
