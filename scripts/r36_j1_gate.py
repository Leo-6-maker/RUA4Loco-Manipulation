"""R36 J1 conditional gate. Inert without the pinned joint tree and host callbacks.

Copy this file verbatim into E. Read the protocol in docs/plans/R36_NIGHT.md on
origin/main. A successful offline inspection does not produce a launch ticket.
"""

import hashlib
import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

PERMIT = "reports/audit_r36/J1_CONDITIONAL.json"
DIGEST = "82f105b75fa2f85cb3bcd6b39440ab2b61a2d22bbec3c33e2cfcef85d0a86e20"
PREFIX = "reports/r36_joint/acceptance/"
A = "a614740bacc8ec641f329bbf538db3e7d5f4ccd5"
B = "d98116924d6a40409aaf771e6c9e65cf9da667de"
BRANCH = "integration/r36-joint"
ROOT = Path(__file__).resolve().parents[1]


def _need(ok, problem):
    if not ok:
        raise ValueError(problem)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _unique(pairs):
    result = dict(pairs)
    _need(len(result) == len(pairs), "duplicate key")
    return result


def _read(raw):
    return json.loads(raw, object_pairs_hook=_unique)


def _git(*args):
    return subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=45,
        check=True,
    ).stdout


def _text(*args):
    return _git(*args).decode().strip()


def _blob(ref, path):
    return _git("show", f"{ref}:{path}")


def _policy(raw):
    _need(_sha(raw) == DIGEST, "absent, changed or withdrawn decision")
    return _read(raw)


def _clock(g, now, *, first):
    times = g["deadline"]
    _need(now >= datetime.fromisoformat(times["not_before"]), "too early")
    if first:
        _need(now <= datetime.fromisoformat(times["latest_batch_start"]), "batch expired")
    _need(now < datetime.fromisoformat(times["last_new_cell_before"]), "cell deadline")


def _facts(g, row, identity, bundles):
    _need(type(row) is dict and row.keys() == set(identity) | {"metrics", "evidence"}, "binding")
    _need(all(row[k] == v for k, v in identity.items()), "stale candidate or wrong lock")
    metrics = row["metrics"]
    _need(type(metrics) is dict and metrics.keys() == g["minimums"].keys(), "metrics")
    for k, n in g["minimums"].items():
        _need(type(metrics[k]) is int and metrics[k] >= n, "insufficient " + k)
        if k not in {"xr_loopbacks", "terminal_cases", "reachable_action_changes"}:
            _need(metrics[k] == n, "wrong denominator " + k)
    evidence = row["evidence"]
    required = set(g["evidence_groups"])
    _need(type(evidence) is dict and evidence.keys() == bundles.keys() == required, "groups")
    for k in required:
        _need(_sha(bundles[k]) == evidence[k], "changed evidence " + k)
        doc = _read(bundles[k])
        _need(
            doc["group"] == k
            and doc["execution_sha"] == identity["execution_sha"]
            and doc["pass"] is True
            and isinstance(doc["records"], list)
            and doc["records"],
            "unverified " + k,
        )


def _checkout(legacy):
    _need(ROOT == legacy.ROOT == Path.cwd(), "wrong root")
    _need(_text("remote", "get-url", "origin") == legacy.ORIGIN, "wrong origin")
    _need(_text("branch", "--show-current") in ("", BRANCH), "wrong branch")
    _need(not _text("status", "--porcelain", "--untracked-files=all"), "dirty tree")
    e = _text("rev-parse", "HEAD")
    m = _text("rev-parse", "refs/remotes/origin/main")
    q = _text("rev-parse", "refs/remotes/origin/" + BRANCH)
    _need(_text("show", "-s", "--format=%P", q) == e, "Q must be a direct child of E")
    _need(_text("merge-base", B, e) == B, "B baseline")
    _need(_text("merge-base", legacy.G1, m) == legacy.G1, "review ancestry")
    changed = _git("diff", "--name-only", "--no-renames", "-z", e, q).split(b"\0")
    _need(all(p.startswith(PREFIX.encode()) for p in changed if p), "Q changes execution")
    g = _policy(_blob(m, PERMIT))
    path = g["conditional_runner"]
    _need(Path(__file__).resolve() == ROOT / path, "foreign gate path")
    _need(_blob(m, path) == _blob(e, path) == Path(__file__).read_bytes(), "gate drift")
    for p in ("research/r36b/g1/authority.py", "research/r36b/allocation.py"):
        _need(_blob(B, p) == _blob(e, p) == (ROOT / p).read_bytes(), "base guard drift")
    _need(_sha(_blob(m, g["pilot"])) == g["pilot_sha256"] == legacy.PILOT_SHA, "matrix")
    for p, digest in g["a_code_sha256"].items():
        _need(_sha(_blob(e, p)) == digest == _sha((ROOT / p).read_bytes()), "selector drift")
    for name, digest in g["a_fixture_sha256"].items():
        _need(_sha(_blob(A, "reports/r36a/g1/" + name)) == digest, "A fixtures")
    pin = _read(_blob(e, g["selector_pin"]))
    _need(
        pin["commit"] == pin["fixture_commit"] == A
        and pin["manifest_sha256"] == g["a_manifest_sha256"]
        and pin["module"] == "research.r36a.g1.selector_h2_v2"
        and pin["contract"] == "R36/common-v2",
        "wrong A source",
    )
    lock = _blob(e, g["execution_lock"])
    _need(lock == (ROOT / g["execution_lock"]).read_bytes() and _read(lock), "execution lock")
    identity = dict(
        grant_id=g["grant_id"],
        authorization_sha=m,
        permit_sha256=DIGEST,
        execution_sha=e,
        lock_sha256=_sha(lock),
        selector_sha256=_sha(_blob(e, g["selector_pin"])),
        pilot_sha256=g["pilot_sha256"],
        a_sha=A,
        b_sha=B,
    )
    row = _read(_blob(q, g["acceptance"]))
    bundles = {k: _blob(q, PREFIX + k + ".json") for k in g["evidence_groups"]}
    _facts(g, row, identity, bundles)
    return g, row, q


def _remote(m, q):
    expected = {"refs/heads/main": m, "refs/heads/" + BRANCH: q}
    rows = _text("ls-remote", "--exit-code", "origin", *expected).splitlines()
    _need(len(rows) == 2 and {r.split()[1]: r.split()[0] for r in rows} == expected, "stale refs")


def run(preflight, cell_and_seal):
    """WSL only. Both mandatory callbacks return literal True on full verification.

    preflight(binding, q_sha) independently rechecks CI, evidence, safety, time,
    machine and frozen assets under lock. cell_and_seal(cell, fd) enforces the
    absolute watchdog, validates and seals one cell, and implements stop rules.
    """
    import fcntl

    from research.r36b.g1 import authority as legacy

    _need(callable(preflight) and callable(cell_and_seal), "callbacks")
    home = legacy._home()
    lock = home / ".cache/rua/r35-physics.lock"
    _need(lock == legacy.island13.LOCK == lock.resolve(), "host lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        legacy.island13.lock_fd(fd)
        _need(not legacy.island13._occupied(), "existing experiment")
        g, row, q = _checkout(legacy)
        _clock(g, datetime.now(UTC), first=True)
        m, e, digest = row["authorization_sha"], row["execution_sha"], row["lock_sha256"]
        _remote(m, q)
        cells = legacy.allocations()
        _need(len(cells) == 160, "cell count")
        _need(preflight(_read(json.dumps(row)), q) is True, "preflight")
        # Reuse v1's strict shape checks. This in-memory value is not a v1 permission file.
        legacy.validate(
            dict(
                schema="rua.r36.joint_grant.v1",
                stage=g["stage"],
                decision="APPROVE_ONCE",
                branch=BRANCH,
                execution_sha=e,
                lock_sha256=digest,
                pilot_sha256=g["pilot_sha256"],
                environment=g["environment"],
                physical_authorized=1,
                count=160,
                reruns=0,
                robot_starts=0,
            ),
            execution_sha=e,
            lock_sha256=digest,
        )
        _need(_checkout(legacy) == (g, row, q), "changed during preflight")
        _remote(m, q)
        legacy.island13.lock_fd(fd)
        _need(not legacy.island13._occupied(), "host no longer free")
        _clock(g, datetime.now(UTC), first=True)
        legacy._consume(home, dict(binding=row, evidence_sha=q), m)
        ticket = legacy._Ticket(fd, cells)
        done = 0

        def checked(cell, owned_fd):
            nonlocal done
            _clock(g, datetime.now(UTC), first=done == 0)
            _need(cell_and_seal(cell, owned_fd) is True, "stop and retain evidence")
            done += 1
            return True

        _need(ticket.run(checked) == done == 160, "incomplete batch")
        return done
    finally:
        os.close(fd)
