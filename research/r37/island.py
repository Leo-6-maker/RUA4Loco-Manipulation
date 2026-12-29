"""R37 one-cell Linux island. Shares only frozen, non-authorizing H tools."""

import fcntl
import json
import os
import stat
import subprocess
from pathlib import Path

from research.r35b import island13 as old
from research.r35b.b2.intake import unique
from research.r36_joint import island as linux

from .deadline import session
from .design import CAMPAIGN, GRANT, LOCK, OUT, ROOT, STAGES, STATE
from .records import check, digest


def target(stage):
    check(stage in STAGES, "unregistered stage")
    return OUT / f"{CAMPAIGN}-{stage}"


def preflight(stage):
    root = target(stage)
    check(
        LOCK == old.LOCK
        and ROOT == linux._roots()[0] == Path.cwd()
        and not root.is_relative_to(STATE)
        and STATE.resolve() == STATE,
        "different mount or lock",
    )
    session()
    return linux.preflight(root)


def spent(stage):
    check(stage in STAGES, "bad credential")
    return STATE / f"{stage}.spent"


def credential(fd, ticket):
    st = os.fstat(fd)
    stage = ticket["stage"]
    source = spent(stage)
    check(
        os.path.samestat(st, source.lstat())
        and source.resolve() == source
        and stat.S_ISREG(st.st_mode)
        and st.st_uid == os.geteuid()
        and stat.S_IMODE(st.st_mode) == 0o400
        and st.st_nlink == 1
        and 0 < st.st_size <= 8192
        and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY,
        "different consumption descriptor",
    )
    read = json.loads(os.pread(fd, st.st_size, 0), object_pairs_hook=unique)
    check(
        digest(ticket) == digest(read)
        and ticket["grant"] == GRANT
        and ticket["id"] == CAMPAIGN + "-" + stage
        and not os.path.lexists(STATE / "STOP"),
        "incorrect or stopped credential",
    )
    session()


def _mount(folder):
    linux._mount(folder)
    subprocess.run(["mount", "--bind", STATE, STATE], check=True, stdin=subprocess.DEVNULL)
    subprocess.run(["mount", "-o", "remount,bind,ro", STATE], check=True, stdin=subprocess.DEVNULL)


def _verify(folder, parent_ns, fd):
    old.lock_fd(fd)
    linux._verify(folder, parent_ns)
    check(os.statvfs(STATE).f_flag & os.ST_RDONLY and os.getpid() == 1, "unconfined permit")


def _enter(folder, fd, callback):
    """PDEATHSIG propagates coordinator loss down to our private PID 1."""
    old.lock_fd(fd)
    check(len(list(Path("/proc/self/task").iterdir())) == 1, "single-threaded fork required")
    parent_ns = old._ns()

    def inner():
        _mount(folder)
        _verify(folder, parent_ns, fd)
        return callback(lambda: _verify(folder, parent_ns, fd))

    def bootstrap():
        uid, gid = os.getuid(), os.getgid()
        home = Path.home()
        files = old._paths()
        install = files["policy.pt"].parents[6] / "install"
        os.umask(0o077)
        os.environ.clear()
        os.environ.update(
            HOME=str(home),
            PATH="/usr/bin:/usr/sbin:/bin:/sbin",
            LANG="C.UTF-8",
            TMPDIR="/tmp",
            XDG_CACHE_HOME="/tmp/cache",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONNOUSERSITE="1",
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            ROS_PACKAGE_PATH=str(install / "share"),
            AMENT_PREFIX_PATH=str(install),
            RUA_OCS2_TASK_INFO=str(files["task_floating.info"]),
        )
        linux._syscall("unshare", linux.NEWUSER)
        Path("/proc/self/setgroups").write_text("deny\n")
        Path("/proc/self/uid_map").write_text(f"0 {uid} 1\n")
        Path("/proc/self/gid_map").write_text(f"0 {gid} 1\n")
        linux._syscall("unshare", linux.NEWNS | linux.NEWIPC | linux.NEWNET | linux.NEWPID)
        return linux._fork(inner)

    return linux._fork(bootstrap)


def isolate(folder, fd, ticket, work):
    """One registered cell. Never accept a path or a fake ticket via CLI."""
    check(folder.resolve() == folder and folder.parent == target(ticket["stage"]), "foreign output")
    marker = os.open(spent(ticket["stage"]), os.O_RDONLY | os.O_NOFOLLOW)
    try:
        credential(marker, ticket)

        def run(verify):
            def proof():
                verify()
                credential(marker, ticket)

            proof()
            return work(proof)

        return _enter(folder, fd, run)
    finally:
        os.close(marker)
