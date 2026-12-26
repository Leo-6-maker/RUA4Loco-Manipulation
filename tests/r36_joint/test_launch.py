"""Rejection paths and one synthetic host transaction. No namespace or plant."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from research.r36_joint import island, launch
from research.r36b.g1 import authority, grade

fcntl = pytest.importorskip("fcntl")


@pytest.fixture(autouse=True)
def no_worker(monkeypatch):
    def forbidden(*_args, **_kwargs):
        pytest.fail("no worker or subprocess may start in the launch tests")

    monkeypatch.setattr(island, "_fork", forbidden)
    monkeypatch.setattr(launch.subprocess, "Popen", forbidden)
    monkeypatch.setattr(launch, "_episode", forbidden)


def test_no_default_or_per_cell_entry(capsys):
    assert launch.main([]) == 0
    view = json.loads(capsys.readouterr().out)
    assert view["physical_starts"] == 0 and view["launch_allowed"] is False
    for arg in ["--inner", "--bootstrap", "--cell", "--resume", "--approval", "--laun"]:
        with pytest.raises(SystemExit):
            launch.main([arg, "example"])


@pytest.mark.parametrize(
    "grant",
    [None, {}, {"stage": "B4.3", "physical_authorized": 1}, {"decision": "APPROVE_OFFLINE_ONLY"}],
)
def test_absent_or_old_permission_fails_before_output(tmp_path, monkeypatch, grant):
    monkeypatch.setattr(launch, "_reviews", lambda: (grant, "a" * 40, "b" * 40))
    monkeypatch.setattr(launch, "verify", lambda: "c" * 64)
    root = tmp_path / "batch"
    assert launch.main(["--launch", str(root)]) == 1
    assert not root.exists()


def test_reject_duplicate_review_keys(monkeypatch):
    monkeypatch.setattr(authority, "_git", lambda *_: '{"decision":0,"decision":1}')
    with pytest.raises(ValueError, match="duplicate"):
        launch._reviews()


def test_no_reuse_or_relative_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(island, "_roots", lambda: ())
    for root in (tmp_path, Path("not-absolute")):
        with pytest.raises(ValueError, match="unsafe"):
            island.preflight(root)


@pytest.fixture
def local(tmp_path, monkeypatch):
    # Fake Git replies and temporary identity only. The real approval path,
    # grant directory and inter-experiment lock are never touched.
    code, review, lock = "a" * 40, "b" * 40, "c" * 64
    grant = dict(
        schema="rua.r36.joint_grant.v1",
        stage="R36-J1",
        decision="APPROVE_ONCE",
        branch=authority.BRANCH,
        execution_sha=code,
        lock_sha256=lock,
        pilot_sha256=authority.PILOT_SHA,
        environment="isolated_mujoco",
        physical_authorized=1,
        count=160,
        reruns=0,
        robot_starts=0,
    )
    git = {
        ("remote", "get-url", "origin"): authority.ORIGIN,
        ("rev-parse", "HEAD"): code,
        ("branch", "--show-current"): "",
        ("merge-base", code, f"refs/remotes/origin/{authority.BRANCH}"): code,
        ("rev-parse", "refs/remotes/origin/main"): review,
        ("merge-base", authority.G1, review): authority.G1,
        ("status", "--porcelain", "--untracked-files=all"): "",
        ("show", f"{review}:{authority.APPROVAL}"): json.dumps(grant),
    }
    shared = tmp_path / ".cache/rua/r35-physics.lock"
    shared.parent.mkdir(parents=True)
    spent = tmp_path / ".local/state/rua/r36-joint-consumed-v1/r36-j1-pilot32-v1.spent"
    monkeypatch.setattr(authority, "_git", lambda *args: git[args])
    monkeypatch.setattr(authority, "_home", lambda: tmp_path)
    monkeypatch.setattr(island.old, "LOCK", shared)
    monkeypatch.setattr(island.old, "_occupied", lambda: False)
    monkeypatch.setattr(island, "SPENT", spent)
    monkeypatch.setattr(island, "preflight", lambda root: not root.exists())
    monkeypatch.setattr(launch, "verify", lambda: lock)
    return SimpleNamespace(root=tmp_path / "out", shared=shared, spent=spent, git=git)


def test_lock_conflict_and_wrong_checkout_leave_no_consumption(local):
    with local.shared.open("wb") as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(BlockingIOError):
            launch.launch(local.root)
    local.git["rev-parse", "HEAD"] = "e" * 40
    with pytest.raises(ValueError):
        launch.launch(local.root)
    assert not local.root.exists() and not local.spent.exists()


def test_technical_failure_burns_grant_and_preserves_denominator(local, monkeypatch):
    calls = []

    def fail(folder, fd, grant, main, _work):
        calls.append(folder.name)
        assert island.old.lock_fd(fd) == fd
        with local.spent.open("rb") as f:
            island._consume_proof(f.fileno(), grant, main)
            with pytest.raises(ValueError, match="wrong consumption"):
                island._consume_proof(f.fileno(), grant, "f" * 40)
        return False

    monkeypatch.setattr(island, "isolate", fail)
    with pytest.raises(ValueError, match="not verified"):
        launch.launch(local.root)
    [first] = calls
    read = launch.load
    assert (local.root / f"started-{first}.json").exists()
    assert not (local.root / first / "start.json").exists()
    assert read(local.root / first / "physical.json")["at42"] is None
    assert read(local.root / first / "grade.json")["stop_review"] is True
    result = read(local.root / "aggregate.json")
    assert result["assigned"] == 160 and result["submitted"] == 1 and len(result["na_ids"]) == 160
    assert (local.root / "batch-seal.json").is_file()
    with pytest.raises(ValueError, match="already consumed"):
        launch.launch(local.root.parent / "other")
    assert calls == [first]


def test_interrupted_join_preserves_independent_verdict(tmp_path):
    cells = launch.allocations()
    grade.assign(tmp_path, cells)
    cell = cells[0]
    folder = grade.begin(tmp_path, cell)
    grade.freeze(folder, cell, exit_code=2, summary={})
    grade._write(folder / "joining.json", dict(interrupted=True))
    row, proceed = launch._seal(folder, cell, False)
    assert not proceed and row["safety_stop"] is True and row["at42"] is False
    assert (folder / "physical-only.json").exists()


def test_wrong_marker_or_fake_host_namespace_fails(local):
    local.spent.parent.mkdir(parents=True)
    local.spent.write_text("{}")
    local.spent.chmod(0o400)
    with local.shared.open("wb") as other, pytest.raises(ValueError):
        island._consume_proof(other.fileno(), {}, "a" * 40)
    if os.getpid() != 1:
        with pytest.raises(ValueError, match="namespace"):
            island._verify(local.root, {})


def test_proc_mount_options_are_explicit(tmp_path, monkeypatch):
    class Captured(Exception):
        pass

    calls = []

    def record(argv, **_):
        calls.append(argv)
        if len(calls) == 2:
            raise Captured

    monkeypatch.setattr(island.os, "getpid", lambda: 1)
    monkeypatch.setattr(island.subprocess, "run", record)
    with pytest.raises(Captured):
        island._mount(tmp_path)
    assert calls == [
        ["mount", "--make-rprivate", "/"],
        ["mount", "-t", "proc", "-o", "nosuid,nodev,noexec,noatime", "proc", "/proc"],
    ]


@pytest.mark.parametrize("case", ["lost receipt", "changed streams", "unauthorized", "safety stop"])
def test_seal_exception_keeps_only_independent_evidence(tmp_path, monkeypatch, case):
    # Synthetic files for the host-side failure handler, never a physical result.
    cells = launch.allocations()
    cell = cells[0]
    grade.assign(tmp_path, cells)
    folder = grade.begin(tmp_path, cell)
    for name in grade.blind.FILES:
        (folder / name).write_bytes(b"CPU synthetic")
    goals = launch.evidence.schedule(cell)
    safety = case == "safety stop"
    p = dict(
        at42=not safety,
        safe=not safety,
        clean_end=True,
        full_window=True,
        safety_stop=safety,
        collision=False,
        floor_drop=False,
        sources=grade._sources(folder),
        origin_step=cell["origin_step"],
        end_step=cell["origin_step"] + 21000,
        goal_history=goals,
        goal_tick=goals[-1][0],
        goal_xy=goals[-1][1],
    )
    grade._write(folder / "physical.json", p)
    grade._write(
        folder / "termination.json",
        dict(
            ticket=launch.digest(grade._ticket(folder)),
            physical=launch.digest(folder / "physical.json"),
        ),
    )
    grade._write(folder / "joining.json", {})
    grade._write(folder / "hashes.json", {})
    original = grade._empty()
    original.update(
        unauthorized=case == "unauthorized",
        full_acceptance=False,
        false_public=False,
        elapsed_ms=10,
    )
    grade._write(
        folder / "grade.json", dict(row=grade._row(folder, p, original, safety), stop_review=False)
    )

    def fail(*_):
        if case == "changed streams":
            (folder / "states.bin").write_bytes(b"changed")
        raise ValueError("simulated receipt seal failure")

    monkeypatch.setattr(launch.evidence, "sealed", fail)
    rows = []
    with pytest.raises(ValueError, match="simulated receipt seal failure"):
        launch._record(folder, cell, True, rows)
    [row] = rows
    incident = launch.load(tmp_path / "seal-failure-001.json")
    assert (
        incident["stop_review"] is True and incident["reason"] == "simulated receipt seal failure"
    )
    assert incident["row"] == row and row["elapsed_ms"] is None and row["false_public"] is None
    if case == "lost receipt":
        assert row["at42"] is True and row["status"] == "physical_only"
    elif case == "changed streams":
        assert row["at42"] is None and row["status"] == "missing"
        assert "physical evidence changed" in incident["physical_error"]
    else:
        assert row["at42"] is False and (row["safety_stop"] is True or row["unauthorized"] is True)
    summary = grade.aggregate(rows)
    assert summary["assigned"] == 160 and summary["submitted"] == 1


def test_worker_exception_has_priority_over_failed_seal(local, monkeypatch):
    def worker(*_):
        raise RuntimeError("simulated worker interruption")

    def seal(*_):
        raise ValueError("secondary seal fault")

    monkeypatch.setattr(island, "isolate", worker)
    monkeypatch.setattr(launch, "_seal", seal)
    with pytest.raises(RuntimeError, match="simulated worker interruption") as error:
        launch.launch(local.root)
    assert "secondary seal fault" in error.value.__notes__[0]
    assert launch.load(local.root / "seal-failure-001.json")["reason"] == "secondary seal fault"
    [row] = launch.load(local.root / "rows.json")
    assert row["status"] == "missing"
    assert not (local.root / "seal-failure-002.json").exists()
