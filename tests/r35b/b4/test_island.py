"""Boundary-only CPU tests. No real lock, launch, SDK or grant consumption."""

import json
import os

import pytest

from research.r35b import island13
from research.r35b.b2.intake import INIT, SCRIPTS
from research.r35b.b4 import island as b


def argv(module=b.MODULE):
    return [str(b.ROOT / ".venv/bin/python"), "-B", "-m", module, "--inner"]


def test_exact_coordinator_and_order():
    assert b._command(argv()) == argv()
    assert b.lock_fd is island13.lock_fd and b.validate_assets is island13.validate_assets
    assert b.LOCK == island13.LOCK and b.USED == island13.USED
    assert b.MODULE not in island13.PLANS
    plan = b._plan(b.MODULE)
    assert plan["authorized_starts"] == 0
    assert [c["run_id"] for c in plan["cells"]] == [f"b4_{i:02}" for i in range(1, 13)]
    for cell in plan["cells"]:
        assert b._script(b.MODULE, cell["run_id"], [INIT]) == b"CUBE_INIT 0.435 0.000 0.522\n"
    for module in (*island13.PLANS, "research.r35b.b4.island"):
        with pytest.raises(ValueError):
            b._command(argv(module))
        with pytest.raises(ValueError):
            b._plan(module)
    for invalid in (argv()[:-1] + ["--cell", "b4_01"], ["/usr/bin/python", *argv()[1:]]):
        with pytest.raises(ValueError):
            b._command(invalid)


def test_reject_script_and_allocation_change(monkeypatch):
    for name, script in (
        ("b4_00", [INIT]),
        ("b4_13", [INIT]),
        ("b4_01", SCRIPTS["F2"]),
        ("b4_01", [INIT + "\n"]),
        ("b4_01", [INIT, INIT]),
    ):
        with pytest.raises(ValueError):
            b._script(b.MODULE, name, script)
    changed = b.allocations()
    changed[0]["rx_target_minus_proposal_ticks"] += 1
    monkeypatch.setattr(b, "allocations", lambda: changed)
    with pytest.raises(ValueError):
        b._plan(b.MODULE)


def test_host_is_not_isolated(monkeypatch):
    monkeypatch.delenv("RUA_EXEC_SHA", raising=False)
    with pytest.raises(ValueError, match="RUA_EXEC_SHA"):
        b.verify_isolation()


@pytest.fixture
def synthetic(tmp_path, monkeypatch):
    # No access to host lock, registry, authorizations or archived outputs.
    fcntl = pytest.importorskip("fcntl")
    lock = tmp_path / "fixture.lock"
    registry = tmp_path / "fixture.store"
    monkeypatch.setattr(island13, "LOCK", lock)
    monkeypatch.setattr(b, "LOCK", lock)
    monkeypatch.setattr(b, "USED", registry)
    registry.mkdir(mode=0o700)
    out = tmp_path / "output"
    review = tmp_path / "review"
    out.mkdir()
    review.mkdir()
    with lock.open("xb") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for key, value in dict(
            RUA_ISLAND_MODULE=b.MODULE,
            RUA_LOCK_FD=str(stream.fileno()),
            RUA_EXEC_SHA="a" * 40,
            RUA_CONFIGURATION_SHA="b" * 64,
            RUA_APPROVAL_SHA="c" * 64,
            RUA_R35B_OUTPUT_ROOT=str(out),
            RUA_REVIEW_DIR=str(review),
        ).items():
            monkeypatch.setenv(key, value)
        path, raw = b._stamp(os.environ)
        assert path == registry / ("B4.3-" + "c" * 64 + ".json")
        record = json.loads(raw)
        assert record["module"] == b.MODULE and record["stage"] == "B4.3"
        assert record["design"] == b.DESIGN_SHA
        # Mock already-open descriptors without invoking the consume path.
        path.write_bytes(raw)
        path.chmod(0o400)
        with path.open("rb") as handle:
            monkeypatch.setenv("RUA_CONSUMPTION_FD", str(handle.fileno()))
            assert b.pass_fds() == (stream.fileno(), handle.fileno())
            yield path, raw


@pytest.mark.parametrize(
    "name", ["RUA_EXEC_SHA", "RUA_CONFIGURATION_SHA", "RUA_APPROVAL_SHA", "RUA_ISLAND_MODULE"]
)
def test_unrelated_identity_cannot_inherit_evidence(synthetic, name, monkeypatch):
    changed = (
        next(iter(island13.PLANS)) if name == "RUA_ISLAND_MODULE" else "1" * len(os.environ[name])
    )
    monkeypatch.setenv(name, changed)
    with pytest.raises((ValueError, FileNotFoundError)):
        b.pass_fds()


def test_replacement_marker_rejected(synthetic):
    path, raw = synthetic
    duplicate = path.with_suffix(".copy")
    duplicate.write_bytes(raw)
    duplicate.chmod(0o400)
    duplicate.replace(path)
    with pytest.raises(ValueError, match="foreign consumption evidence"):
        b.pass_fds()
