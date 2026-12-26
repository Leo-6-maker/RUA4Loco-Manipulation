"""CPU-only one-use tests. All Git replies are mocked, all storage is temporary."""

import json
from copy import copy
from types import SimpleNamespace

import pytest

from research.r36b.g1 import authority as auth

fcntl = pytest.importorskip("fcntl")
EXECUTION = "e" * 40
REVIEW = "f" * 40
DIGEST = "d" * 64


@pytest.fixture
def host(tmp_path, monkeypatch):
    # These identities do not name actual repository objects. Neither the real
    # lock nor a real approval or consumption file is read or written here.
    grant = dict(
        schema="rua.r36.joint_grant.v1",
        stage="R36-J1",
        decision="APPROVE_ONCE",
        branch=auth.BRANCH,
        execution_sha=EXECUTION,
        lock_sha256=DIGEST,
        pilot_sha256=auth.PILOT_SHA,
        environment="isolated_mujoco",
        physical_authorized=1,
        count=160,
        reruns=0,
        robot_starts=0,
    )
    lock = tmp_path / ".cache/rua/r35-physics.lock"
    lock.parent.mkdir(parents=True)
    options = dict(
        execution_sha=EXECUTION, lock_sha256=DIGEST, review_sha=REVIEW, preflight=lambda: True
    )
    git = {
        ("remote", "get-url", "origin"): auth.ORIGIN,
        ("rev-parse", "HEAD"): EXECUTION,
        ("branch", "--show-current"): "",
        ("merge-base", EXECUTION, f"refs/remotes/origin/{auth.BRANCH}"): EXECUTION,
        ("rev-parse", "refs/remotes/origin/main"): REVIEW,
        ("merge-base", auth.G1, REVIEW): auth.G1,
        ("status", "--porcelain", "--untracked-files=all"): "",
        ("show", f"{REVIEW}:{auth.APPROVAL}"): json.dumps(grant),
    }
    monkeypatch.setattr(auth, "_git", lambda *args: git[args])
    monkeypatch.setattr(auth, "_home", lambda: tmp_path)
    monkeypatch.setattr(auth.island13, "_occupied", lambda: False)
    monkeypatch.setattr(auth.island13, "LOCK", lock)
    return SimpleNamespace(
        grant=grant,
        options=options,
        git=git,
        lock=lock,
        used=tmp_path / ".local/state/rua/r36-joint-consumed-v1/r36-j1-pilot32-v1.spent",
    )


def _reject(host, error=ValueError):
    with pytest.raises(error), auth.guard(host.grant, **host.options):
        pytest.fail("unexpected authorization")
    assert not host.used.exists()


@pytest.mark.parametrize(
    "grant",
    [
        None,
        {},
        {"stage": "B4.3", "decision": "CONSUMED"},
        {"stage": "R36-G1", "decision": "APPROVE_OFFLINE_ONLY"},
    ],
)
def test_absent_offline_or_consumed_legacy_decision(host, grant):
    host.grant = grant
    _reject(host)


@pytest.mark.parametrize(
    "field,bad",
    [
        ("stage", "B4.3"),
        ("execution_sha", "a" * 40),
        ("lock_sha256", "b" * 64),
        ("branch", "main"),
        ("physical_authorized", True),
        ("count", 159),
        ("robot_starts", 1),
        ("reruns", 1),
        ("pilot_sha256", "0" * 64),
        ("unexpected", 1),
    ],
)
def test_decision_mutations(host, field, bad):
    host.grant[field] = bad
    _reject(host)


@pytest.mark.parametrize(
    "git_call",
    [
        ("remote", "get-url", "origin"),
        ("rev-parse", "HEAD"),
        ("branch", "--show-current"),
        ("merge-base", EXECUTION, f"refs/remotes/origin/{auth.BRANCH}"),
        ("rev-parse", "refs/remotes/origin/main"),
        ("merge-base", auth.G1, REVIEW),
        ("status", "--porcelain", "--untracked-files=all"),
        ("show", f"{REVIEW}:{auth.APPROVAL}"),
    ],
)
def test_git_provenance_required(host, git_call):
    host.git[git_call] = "{}"
    _reject(host)


def test_main_revocation_during_preflight(host):
    def revoke():
        host.git["show", f"{REVIEW}:{auth.APPROVAL}"] = "{}"
        return True

    host.options["preflight"] = revoke
    _reject(host)


def test_inherited_lock_conflict_no_consumption(host):
    with host.lock.open("wb") as other:
        fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _reject(host, BlockingIOError)


def test_older_plant_and_failed_preflight(host, monkeypatch):
    monkeypatch.setattr(auth.island13, "_occupied", lambda: True)
    _reject(host)
    monkeypatch.setattr(auth.island13, "_occupied", lambda: False)
    host.options["preflight"] = lambda: 1
    _reject(host)


def test_one_dry_pass_exact_order_lock_and_reopen(host):
    seen = []

    def dry(cell, lock_fd):
        assert auth.island13.lock_fd(lock_fd) == lock_fd
        assert host.used.is_file()
        seen.append(cell)
        return True

    with auth.guard(host.grant, **host.options) as ticket:
        alias = copy(ticket)
        assert ticket.run(dry) == 160
        with pytest.raises(ValueError, match="spent"):
            alias.run(dry)
        with pytest.raises(ValueError, match="spent"):
            ticket.run(dry)
    assert seen == auth.allocations()
    with (
        pytest.raises(ValueError, match="already consumed"),
        auth.guard(host.grant, **host.options),
    ):
        pytest.fail("reopened the allocation")


@pytest.mark.parametrize("exception", [True, False])
def test_first_unverified_cell_permanently_stops_pass(host, exception):
    seen = []

    def fail_at_second(cell, _fd):
        seen.append(cell["order"])
        if cell["order"] == 2:
            if exception:
                raise RuntimeError("simulated technical interruption")
            return False
        return True

    with auth.guard(host.grant, **host.options) as ticket:
        with pytest.raises(RuntimeError if exception else ValueError):
            ticket.run(fail_at_second)
        with pytest.raises(ValueError, match="spent"):
            ticket.run(fail_at_second)
    assert seen == [1, 2] and host.used.exists()
    with (
        pytest.raises(ValueError, match="already consumed"),
        auth.guard(host.grant, **host.options),
    ):
        pytest.fail("resumed unverified grant")


def test_crash_before_first_cell_cannot_resume(host):
    with pytest.raises(RuntimeError), auth.guard(host.grant, **host.options) as ticket:
        raise RuntimeError("simulated interruption before dispatch")
    with pytest.raises(ValueError, match="spent"):
        ticket.run(lambda *_: True)
    with (
        pytest.raises(ValueError, match="already consumed"),
        auth.guard(host.grant, **host.options),
    ):
        pytest.fail("reused pilot")
