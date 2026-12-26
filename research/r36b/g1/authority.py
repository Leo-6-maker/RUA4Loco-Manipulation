"""One-use host gate for a future, separately reviewed R36 joint launch.

Neither the offline decision nor an invocation can authorize this gate. The
caller supplies the reviewer object read from the *fetched* origin/main and
the digest of the actual execution lock. Both Git identity and the decision
are checked again under the shared host lock. No launcher or grant writer.
"""

import json
import os
import re
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from research.r35b import island13
from research.r35b.b2.intake import require, same, unique
from research.r36b.allocation import PILOT_SHA, allocations

APPROVAL = "reports/audit_r36/J1_APPROVAL.json"
G1 = "041a27f22999d2f000b165526c8cb35815063980"
BRANCH = "integration/r36-joint"
ORIGIN = "https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git"
ROOT = Path(__file__).resolve().parents[3]


def _hex(value, length):
    require(
        type(value) is str and re.fullmatch(rf"[0-9a-f]{{{length}}}", value),
        "invalid digest",
    )


def validate(grant, *, execution_sha, lock_sha256):
    """Shape and identity only. Validation on its own never yields a ticket."""
    _hex(execution_sha, 40)
    _hex(lock_sha256, 64)
    require(type(grant) is dict and grant, "absent J1 grant")
    require(
        set(grant)
        == {
            "schema",
            "stage",
            "decision",
            "branch",
            "execution_sha",
            "lock_sha256",
            "pilot_sha256",
            "environment",
            "physical_authorized",
            "count",
            "reruns",
            "robot_starts",
        }
        and grant["schema"] == "rua.r36.joint_grant.v1"
        and grant["stage"] == "R36-J1"
        and grant["decision"] == "APPROVE_ONCE"
        and grant["branch"] == BRANCH
        and grant["execution_sha"] == execution_sha
        and grant["lock_sha256"] == lock_sha256
        and grant["pilot_sha256"] == PILOT_SHA
        and grant["environment"] == "isolated_mujoco"
        and same(
            [grant["physical_authorized"], grant["count"], grant["reruns"], grant["robot_starts"]],
            [1, 160, 0, 0],
        ),
        "not the reviewed single-use R36-J1 pilot",
    )


def _git(*args):
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()


def _review(grant, execution_sha, review_sha):
    require(
        _git("remote", "get-url", "origin") == ORIGIN
        and _git("rev-parse", "HEAD") == execution_sha
        and _git("branch", "--show-current") in ("", BRANCH)
        and _git("merge-base", execution_sha, f"refs/remotes/origin/{BRANCH}") == execution_sha
        and _git("rev-parse", "refs/remotes/origin/main") == review_sha
        and review_sha != G1
        and _git("merge-base", G1, review_sha) == G1
        and not _git("status", "--porcelain", "--untracked-files=all"),
        "wrong or dirty checkout, stale review or foreign branch",
    )
    decision = json.loads(_git("show", f"{review_sha}:{APPROVAL}"), object_pairs_hook=unique)
    require(same(grant, decision), "different Git decision")


def _home():
    import pwd

    root = Path(pwd.getpwuid(os.getuid()).pw_dir)
    require(
        root == Path.home() == root.resolve() and Path.cwd() == ROOT,
        "noncanonical host or execution tree",
    )
    return root


def _consume(home, grant, review_sha):
    # One immutable name for the whole pilot. A different output path, Git
    # revision, or JSON serialization cannot reopen an interrupted allocation.
    store = home / ".local/state/rua/r36-joint-consumed-v1"
    require(store.resolve() == store, "linked grant store")
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = store.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and info.st_uid == os.geteuid()
        and stat.S_IMODE(info.st_mode) == 0o700,
        "unsafe grant store",
    )
    raw = json.dumps(dict(review_sha=review_sha, grant=grant), sort_keys=True).encode()
    directory = os.open(store, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fd = os.open(
                "r36-j1-pilot32-v1.spent",
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                0o400,
                dir_fd=directory,
            )
        except FileExistsError as exc:
            raise ValueError("J1 already consumed") from exc
        try:
            require(os.write(fd, raw) == len(raw), "short grant record")
            os.fsync(fd)
        finally:
            os.close(fd)
        os.fsync(directory)
    finally:
        os.close(directory)


class _Ticket:
    def __init__(self, fd, cells):
        self._fd = fd
        self._owner = os.getpid()
        self._cells = cells
        self._once = Lock()

    def run(self, callback):
        """callback(cell, lock_fd) must verify and seal one cell before returning True."""
        require(
            self._owner == os.getpid()
            and self._cells is not None
            and self._once.acquire(blocking=False),
            "spent or foreign ticket",
        )
        cells, self._cells = self._cells, None
        for cell in cells:
            island13.lock_fd(self._fd)
            require(not island13._occupied(), "existing experiment")
            require(callback(cell, self._fd) is True, "cell not verified and sealed")
            island13.lock_fd(self._fd)
        return len(cells)


@contextmanager
def guard(grant, *, execution_sha, lock_sha256, review_sha, preflight):
    """Host-only. No overrides for paths, matrix, physical count or retry.

    preflight() must verify actual pinned assets, policy, lock bytes and output
    isolation under the lock. Children must inherit the lock descriptor. One
    technical failure burns the batch, including a crash before the first cell.
    """
    import fcntl

    validate(grant, execution_sha=execution_sha, lock_sha256=lock_sha256)
    _hex(review_sha, 40)
    home = _home()
    lock = home / ".cache/rua/r35-physics.lock"
    require(lock == island13.LOCK == lock.resolve(), "wrong physical lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        island13.lock_fd(fd)
        _review(grant, execution_sha, review_sha)
        require(not island13._occupied(), "existing experiment")
        cells = allocations()
        require(len(cells) == 160 and preflight() is True, "preflight failed")
        validate(grant, execution_sha=execution_sha, lock_sha256=lock_sha256)
        _review(grant, execution_sha, review_sha)
        island13.lock_fd(fd)
        _consume(home, grant, review_sha)
        ticket = _Ticket(fd, cells)
        try:
            yield ticket
        finally:
            ticket._cells = None
    finally:
        os.close(fd)
