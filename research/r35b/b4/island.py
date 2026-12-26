"""B4.3-only namespace boundary. No B3/G3 launch identities or fallback.

The frozen island13 helpers provide host checks, lock descriptor validation,
asset commitments and canonical input/output roots. The namespace bootstrap,
grant stamp and first-use transaction below follow the same sequence, but
only the B4.3 module, B4.3 cell set and a fresh reviewed decision can enter it.
"""

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path

from ..b2.intake import INIT, load, same
from ..island13 import (
    DEVICES,
    LOCK,
    ROOT,
    USED,
    _cache,
    _check,
    _destination,
    _environment,
    _g2,
    _ns,
    _occupied,
    _paths,
    _pinned,
    _readonly,
    _template,
    lock_fd,
    validate_assets,
)
from ..settle import canonical, digest
from .phase import DESIGN, DESIGN_SHA, allocations

MODULE = "research.r35b.b4.execute"
STAGE = "B4.3"


def _plan(module):
    _check(module == MODULE, "wrong B4 coordinator")
    plan = _pinned(DESIGN, DESIGN_SHA)
    cells = allocations()
    _check(
        len(cells) == len(plan["cells"]) == 12 and plan["authorized_starts"] == 0,
        "wrong B4 allocation",
    )
    for fixed, cell in zip(plan["cells"], cells, strict=True):
        expected = dict(
            fixed,
            run_id=f"b4_{fixed['order']:02}",
            pair_id=f"b4-{fixed['pair']}",
            transport="xr",
            task="F1",
            family="F1",
            obs_mode="oracle",
            layout="parallel",
            seed=0,
            async_rt=True,
            delay_ms=0,
        )
        _check(same(cell, expected), "unregistered B4 cell")
    return dict(plan, cells=cells)


def _script(module, run_id, lines):
    plan = _plan(module)
    _check(
        isinstance(lines, (list, tuple))
        and list(lines) == [INIT]
        and run_id in {c["run_id"] for c in plan["cells"]},
        "unregistered B4 script",
    )
    return (INIT + "\n").encode()


def _review(env):
    # Recheck Git authority under the host lock before creating the marker.
    from .execute import authority, locked

    ctx = locked()
    folder = Path(env["RUA_REVIEW_DIR"])
    review = load(folder / "review.json")
    grant = authority(ctx, review, review["execution_sha"])
    _check(
        ctx["stage"] == STAGE == grant["stage"]
        and ctx["module"] == MODULE
        and env["RUA_EXEC_SHA"] == review["execution_sha"] == grant["execution_sha"]
        and env["RUA_CONFIGURATION_SHA"] == ctx["config_sha256"] == grant["config_sha256"]
        and env["RUA_APPROVAL_SHA"] == digest(canonical(grant))
        and same(grant, load(folder / "approval.json"))
        and same(ctx["cells"], _plan(MODULE)["cells"]),
        "wrong B4 authority",
    )


def prepare(folder, lines):
    """Stage exactly one previously absent child. Preserve all partial evidence."""
    verify_isolation()
    folder = Path(folder)
    _destination(folder, Path(os.environ["RUA_R35B_OUTPUT_ROOT"]))
    raw = _script(os.environ["RUA_ISLAND_MODULE"], folder.name, lines)
    assets = validate_assets()
    files = _paths()
    folder.mkdir(mode=0o700)
    cache = folder / "cache"
    shutil.copytree(_template(files), cache, symlinks=True)
    copied = _cache(cache)
    _check(copied == _g2()["private_cache_before_launch"], "private cache mismatch")
    dist = folder / "disturbances.txt"
    with dist.open("xb") as output:
        output.write(raw)
    cmd = [
        files["testbed34"],
        files["scene_two_station.xml"],
        files["task_floating.info"],
        cache,
        files["arx5_ac1_floating.urdf"],
        0,
        0,
        4200,
        dist,
        0.044,
    ]
    return list(map(str, cmd)), assets, copied


def _stamp(env):
    """Bind a consumed authorization to one matrix, lock and output directory."""
    _check(env["RUA_ISLAND_MODULE"] == MODULE, "foreign B4 grant")
    stage = STAGE
    sha = env["RUA_APPROVAL_SHA"]
    _check(re.fullmatch(r"[a-f0-9]{64}", sha), "invalid approval digest")
    _check(
        USED.resolve() == USED
        and USED.is_dir()
        and USED.stat().st_uid == os.geteuid()
        and stat.S_IMODE(USED.stat().st_mode) == 0o700,
        "unsafe consumption store",
    )

    def identity(p):
        s = p.stat()
        return [str(p), s.st_dev, s.st_ino]

    record = dict(
        schema="R35B-single-use-v1",
        stage=stage,
        module=MODULE,
        design=DESIGN_SHA,
        approval=sha,
        configuration=env["RUA_CONFIGURATION_SHA"],
        execution=env["RUA_EXEC_SHA"],
        lock=identity(LOCK),
        output=identity(Path(env["RUA_R35B_OUTPUT_ROOT"])),
        review=identity(Path(env["RUA_REVIEW_DIR"])),
    )
    return USED / f"{stage}-{sha}.json", json.dumps(record, sort_keys=True).encode()


def _consume(env):
    """After host approval only. Interrupted attempts permanently consume this grant."""
    lock_fd(int(env["RUA_LOCK_FD"]))
    USED.mkdir(mode=0o700, parents=True, exist_ok=True)
    path, raw = _stamp(env)
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o400)
    try:
        _check(os.write(fd, raw) == len(raw), "grant consumption failed")
        os.fsync(fd)
        created = os.fstat(fd)
    finally:
        os.close(fd)
    directory = os.open(USED, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    _check(os.path.samestat(created, path.lstat()), "grant marker replaced")
    inherited = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    if not os.path.samestat(created, os.fstat(inherited)):
        os.close(inherited)
        raise ValueError("grant inode changed on reopen")
    return inherited


def pass_fds():
    """Both descriptors must survive each re-exec. Neither goes to the plant."""
    import fcntl

    lock = lock_fd()
    fd = int(os.environ["RUA_CONSUMPTION_FD"])
    path, raw = _stamp(os.environ)
    item = os.fstat(fd)
    _check(
        fd >= 3
        and fd != lock
        and stat.S_ISREG(item.st_mode)
        and stat.S_IMODE(item.st_mode) == 0o400
        and item.st_uid == os.geteuid()
        and item.st_nlink == 1
        and os.path.samestat(item, path.lstat())
        and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
        and os.pread(fd, len(raw) + 1, 0) == raw,
        "foreign consumption evidence",
    )
    return lock, fd


def _confined():
    _environment()
    _check(os.environ.get("RUA_ISLAND_MODULE") == MODULE, "missing matrix identity")
    initial = json.loads(os.environ["RUA_HOST_NAMESPACES"])
    _check(all(initial[k] != v for k, v in _ns().items()), "shared host namespace")
    pass_fds()


def verify_isolation():
    """Mandatory at coordinator entry and again before each cell is staged."""
    _confined()
    _check(socket.if_nameindex() == [(1, "lo")], "non-loopback network")
    _check(set(os.listdir("/dev")) == set(DEVICES) | {"shm"}, "device exposure")
    for name, minor in DEVICES.items():
        item = os.stat("/dev/" + name)
        _check(
            stat.S_ISCHR(item.st_mode) and item.st_rdev == os.makedev(1, minor), "unexpected device"
        )
    mounts = {}
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        prefix, info = line.split(" - ", 1)
        fields = prefix.split()
        if fields[4] in ("/dev", "/tmp", "/run", "/proc"):
            _check(not any(f.startswith("shared:") for f in fields), "propagating mount")
            mounts[fields[4]] = info.split()[0]
    _check(
        mounts == {"/dev": "tmpfs", "/tmp": "tmpfs", "/run": "tmpfs", "/proc": "proc"},
        "unisolated mounts",
    )
    _check(
        Path.cwd() == ROOT and os.statvfs(".").f_flag & os.ST_RDONLY, "writable working directory"
    )
    _check(
        all(os.statvfs(p).f_flag & os.ST_RDONLY for p in (*_readonly(), USED, *_paths().values())),
        "writable input tree",
    )
    _check(
        not (os.statvfs(os.environ["RUA_R35B_OUTPUT_ROOT"]).f_flag & os.ST_RDONLY),
        "read-only output",
    )
    _check(
        not any(
            k in os.environ for k in ("CHANNEL", "TOKEN", "DISPLAY", "ROS_MASTER_URI", "PYTHONPATH")
        ),
        "ambient control environment",
    )


def _command(argv):
    args = list(map(str, argv))
    _check(
        len(args) == 5
        and args[1:3] == ["-B", "-m"]
        and args[3] == MODULE
        and args[4] == "--inner"
        and Path(args[0]).absolute() == ROOT / ".venv/bin/python",
        "unreviewed coordinator",
    )
    return args


def _setup(argv):
    """Internal namespace bootstrap. No invocation path to a standalone cell."""
    argv = _command(argv)
    _confined()
    _check(os.getpid() == 1 and argv[3] == os.environ["RUA_ISLAND_MODULE"], "wrong coordinator")
    os.umask(0o077)

    def mount(*args):
        subprocess.run(["mount", *args], check=True)

    mount("--make-rprivate", "/")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for p in ("/tmp", "/run"):
        mount("-t", "tmpfs", "tmpfs", p)
    hidden = Path("/tmp/devices")
    hidden.mkdir()
    for dev in DEVICES:
        (hidden / dev).touch()
        mount("--bind", "/dev/" + dev, hidden / dev)
    mount("-t", "tmpfs", "tmpfs", "/dev")
    Path("/dev/shm").mkdir()
    for dev in DEVICES:
        target = Path("/dev") / dev
        target.touch()
        mount("--bind", hidden / dev, target)
    for tree in (*_readonly(), USED):
        mount("--bind", tree, tree)
        mount("-o", "remount,bind,ro", tree)
    # Drop the cwd reference to the original writable mount.
    os.chdir(ROOT)
    verify_isolation()
    validate_assets()
    for fd in pass_fds():
        os.set_inheritable(fd, True)
    os.execv(argv[0], argv)


def isolate(argv):
    """After separate review gates only. Return 75 on contention, never retry."""
    import fcntl
    import pwd

    _check(Path.home() == Path(pwd.getpwuid(os.getuid()).pw_dir), "noncanonical host home")
    argv = _command(argv)
    _check(Path.cwd() == ROOT, "wrong working tree")
    env = _environment()
    out = Path(env["RUA_R35B_OUTPUT_ROOT"])
    _check(
        not any(out.iterdir()) and not any(out.is_relative_to(p) for p in _readonly()),
        "unsafe output root",
    )
    review = Path(env["RUA_REVIEW_DIR"])
    _check(not any(p.is_symlink() for p in review.rglob("*")), "linked review input")
    _check(
        all(not p.is_relative_to(USED) and not USED.is_relative_to(p) for p in (out, review)),
        "overlapping grant storage",
    )
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 75
        if _occupied():
            return 75
        _check(not any(out.iterdir()), "output changed while acquiring lock")

        _review(env)
        validate_assets()
        files = _paths()
        install = files["policy.pt"].parents[6] / "install"
        env.update(
            HOME=str(Path.home()),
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
            RUA_HOST_NAMESPACES=json.dumps(_ns()),
            RUA_LOCK_FD=str(fd),
            RUA_ISLAND_MODULE=argv[3],
        )
        command = [
            "unshare",
            "-Urnimpf",
            "--mount-proc",
            argv[0],
            "-B",
            "-m",
            "research.r35b.b4.island",
            "--bootstrap",
            *argv,
        ]
        marker = _consume(env)
        try:
            env["RUA_CONSUMPTION_FD"] = str(marker)
            return subprocess.run(
                command, pass_fds=(fd, marker), stdin=subprocess.DEVNULL, env=env
            ).returncode
        finally:
            os.close(marker)
    finally:
        os.close(fd)


if __name__ == "__main__":
    _check(sys.argv[1:2] == ["--bootstrap"], "not a standalone launcher")
    _setup(sys.argv[2:])
