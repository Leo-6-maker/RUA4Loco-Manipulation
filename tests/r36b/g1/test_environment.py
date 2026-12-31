"""No hardware, SDK worker or experiment archives required on CI."""

import json
from types import SimpleNamespace

import pytest

from research.r36b.g1 import environment as env

REPORT = env.ROOT / "reports/r36b/g1/environment.json"


def test_snapshot_is_portable_and_separates_build_from_runtime():
    data = json.loads(REPORT.read_bytes())
    rendered = json.dumps(data)
    assert all(k not in rendered for k in ("/home/", "/tmp/", "pid", "timestamp"))
    assert data["matrix"] == env._matrix()
    assert data["cache"]["files"] == 30 and len(data["frozen"]) == 11
    assert data["sdk"]["archive"]["sparse_sha256"] == env.xr.ARCHIVE
    assert all(data["sdk"]["modules"][name] == h for name, h in env.xr.PINNED.items())
    assert data["sdk"]["expected_descriptors"] == env.xr.DESCRIPTORS
    assert data["runtime"]["selected_float64"]["add"]["ddd"]
    lib = data["runtime"]["blas"]
    assert lib["actual_core"] in lib["runtime"] and lib["actual_threads"] == 1
    assert lib["build"] and len(lib["sha256"]) == 64
    assert data["code"]["scoring"]["research/r36b/g1/grade.py"]


@pytest.mark.parametrize("name", ["OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS"])
def test_unpinned_threads_fail_before_loading_assets(monkeypatch, name):
    monkeypatch.setenv(name, "2")
    with pytest.raises(ValueError, match="pin BLAS"):
        env.snapshot()


def test_environment_rejects_an_sdk_override(monkeypatch):
    monkeypatch.setenv("RUA_XR_ROOT", "unknown")
    with pytest.raises(ValueError, match="noncanonical XR"):
        env._sdk()


def test_duplicate_or_changed_script_is_detected(monkeypatch):
    rows = env.allocations()
    rows[0]["disturbances"].append("wrong")
    monkeypatch.setattr(env, "allocations", lambda: rows)
    with pytest.raises(ValueError, match="inconsistent allocation"):
        env._matrix()


def test_runtime_query_uses_mapped_object_and_checks_actual_thread_count(tmp_path, monkeypatch):
    root = tmp_path / "numpy"
    root.mkdir()
    lib = tmp_path / "numpy.libs/libscipy_openblas64_-test.so"
    lib.parent.mkdir()
    lib.write_bytes(b"fixture")
    monkeypatch.setattr(env.np, "__file__", str(root / "__init__.py"))
    monkeypatch.setattr(env.Path, "read_text", lambda *_: f"1 r-xp 0 1 3 {lib}")
    monkeypatch.setattr(env.os, "RTLD_NOLOAD", 4, raising=False)
    threads = 1
    fake = SimpleNamespace(
        scipy_openblas_get_config64_=lambda: b"OpenBLAS 0.3.29 TEST_CORE",
        scipy_openblas_get_corename64_=lambda: b"TEST_CORE",
        scipy_openblas_get_num_threads64_=lambda: threads,
    )

    def loaded(path, mode):
        assert path == str(lib) and mode == 4
        return fake

    monkeypatch.setattr(env.ctypes, "CDLL", loaded)
    monkeypatch.setattr(
        env.np.__config__,
        "show",
        lambda mode: {"Build Dependencies": {"blas": {"openblas configuration": "build default"}}},
    )
    actual = env._blas()
    assert actual["actual_core"] == "TEST_CORE" and actual["build"] == "build default"
    threads = 4
    with pytest.raises(ValueError, match="thread count"):
        env._blas()


def test_changed_cache_is_not_attested(monkeypatch):
    monkeypatch.setattr(env, "_numeric", lambda: {})
    monkeypatch.setattr(env.island13, "validate_assets", lambda: {})
    monkeypatch.setattr(env.island13, "_paths", lambda: {})
    monkeypatch.setattr(env.island13, "_template", lambda _: None)
    monkeypatch.setattr(env.island13, "_cache", lambda _: {"a": 1})
    monkeypatch.setattr(env.island13, "_g2", lambda: {"private_cache_before_launch": {"a": 2}})
    with pytest.raises(ValueError, match="changed cache"):
        env.snapshot()
