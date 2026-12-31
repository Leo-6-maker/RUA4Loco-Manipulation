"""One-shot state transitions. Never interpret an old campaign as a new grant."""

import fcntl
import os
import time
from contextlib import contextmanager
from pathlib import Path

from research.r35b import island13 as old
from research.r36_joint import host, watch

from . import deadline, grade, island, lock
from .baseline import SEAL, SPENT
from .design import BRANCH, CAMPAIGN, GRANT, LOCK, STATE, M, matrix
from .records import canonical, check, create, digest, sha

OLD = Path.home() / ".local/state/rua/r36-joint-consumed-v1/r36-j1-pilot32-v1.spent"


@contextmanager
def exclusive():
    check(
        LOCK == old.LOCK
        and LOCK.resolve() == LOCK
        and LOCK.is_file()
        and LOCK.stat().st_uid == os.getuid(),
        "wrong host lock",
    )
    with LOCK.open("rb") as file:
        fd = file.fileno()
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old.lock_fd(fd)
        check(not old._occupied(), "another physics process")
        yield fd
        old.lock_fd(fd)


def assert_free():
    s = LOCK.lstat()
    check(not old._occupied(), "active physical process")
    try:
        watch._locked([s.st_dev, s.st_ino])
    except RuntimeError as exc:
        check(str(exc) == "lost exclusive lock", "unexpected lock failure")
        return True
    raise ValueError("shared lock not free")


def allowed(stage, state, root, *, registered=False):
    check(stage in ("D", "V"), "unknown phase")
    check(
        not os.path.lexists(state / "STOP") and not os.path.lexists(state / (stage + ".spent")),
        "globally stopped or spent",
    )
    if stage == "D":
        check(
            not os.path.lexists(state / "V.spent") and not os.path.lexists(root / f"{CAMPAIGN}-V"),
            "V already present",
        )
    else:
        check(
            (state / "D.spent").is_file()
            and (root / f"{CAMPAIGN}-D" / "batch-seal.json").is_file(),
            "missing D or seal",
        )
    output = root / (CAMPAIGN + "-" + stage)
    if not registered:
        check(not os.path.lexists(output), "output collision")
    else:
        check(
            output.resolve() == output
            and output.is_dir()
            and {p.name for p in output.iterdir()} == {"assigned.json", "preflight.json"}
            and sha(output / "assigned.json") == grade._hash(matrix(stage)),
            "bad registered matrix",
        )


def origin(e, q, *, ci=False):
    check(
        lock.ref("rev-parse", "refs/remotes/origin/main") == M
        and lock.ref("rev-parse", "refs/remotes/origin/" + BRANCH) == q,
        "local refs changed",
    )
    actual = lock.ref(
        "ls-remote", "--exit-code", "--heads", "origin", "refs/heads/main", "refs/heads/" + BRANCH
    )
    check(
        dict(line.split()[::-1] for line in actual.splitlines())
        == {"refs/heads/main": M, "refs/heads/" + BRANCH: q},
        "remote drift",
    )
    if ci:
        return {
            k: host.check_ci(sha1, branch)
            for k, sha1, branch in (("M", M, "main"), ("E", e, BRANCH), ("Q", q, BRANCH))
        }


def status(stage):
    deadline.session()
    check(
        OLD == island.linux.SPENT
        and not OLD.is_symlink()
        and sha(OLD) == SPENT
        and sha(host.OUTPUT / "batch-seal.json") == SEAL,
        "prior evidence changed",
    )
    root = island.target(stage)
    allowed(stage, STATE, root.parent)
    island.preflight(stage)


def consume(stage, fd, clock, preflight):
    """Only called by the locked coordinator after validating E, Q and proof."""
    old.lock_fd(fd)
    status(stage)
    root = island.target(stage)
    e, q = preflight["E"], preflight["Q"]
    check(clock.plan == preflight["cost"] and preflight["stage"] == stage, "wrong preflight")
    clock.admit(10)
    assigned = grade.assign(root, stage)
    grade._write(root / "preflight.json", preflight)
    grade._sync(root.parent)
    allowed(stage, STATE, root.parent, registered=True)
    check(
        sha(root / "preflight.json") == grade._hash(preflight) and assigned == preflight["matrix"],
        "registration mismatch",
    )
    old.lock_fd(fd)
    clock.admit(3)
    ticket = dict(
        id=CAMPAIGN + "-" + stage,
        stage=stage,
        grant=GRANT,
        M=M,
        E=e,
        Q=q,
        session=deadline.SESSION_SHA,
        matrix=assigned,
        preflight=sha(root / "preflight.json"),
        utc=deadline.utc(time.time()),
        monotonic_ns=time.monotonic_ns(),
    )
    create(island.spent(stage), canonical(ticket), 0o400)
    verify_ticket(ticket)
    return ticket


def verify_ticket(ticket):
    stage = ticket["stage"]
    fd = os.open(island.spent(stage), os.O_RDONLY | os.O_NOFOLLOW)
    try:
        island.credential(fd, ticket)
    finally:
        os.close(fd)
    root = island.target(stage)
    check(
        sha(root / "preflight.json") == ticket["preflight"]
        and sha(root / "assigned.json") == ticket["matrix"] == grade._hash(matrix(stage))
        and ticket["M"] == M
        and ticket["session"] == deadline.SESSION_SHA,
        "ticket binding",
    )


def stop(stage, order, reason):
    """Never remove a spent record, even if we cannot write the global stop."""
    if os.path.lexists(island.spent(stage)):
        record = dict(
            id=CAMPAIGN + "-" + stage,
            order=order,
            reason=reason,
            utc=deadline.utc(time.time()),
            monotonic_ns=time.monotonic_ns(),
        )
        try:
            create(STATE / "STOP", canonical(record), 0o400)
        except FileExistsError:
            pass


def next_cell(c, cells, completed):
    index = len(completed)
    check(
        index < len(cells)
        and c["order"] == index + 1
        and digest(cells[index]) == digest(c)
        and all(
            done["order"] == j + 1
            and done["proceed"] is True
            and done["run_id"] == cells[j]["run_id"]
            for j, done in enumerate(completed)
        ),
        "unexpected, duplicate or unsealed predecessor",
    )
