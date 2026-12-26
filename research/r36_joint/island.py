"""One Linux namespace per cold cell, entered only by fork from the locked host.

No worker CLI, inherited environment switch or stand-alone plant entry point.
The launch closure and the open lock exist only in the consuming process tree.
"""

import ctypes
import json
import os
import select
import shutil
import signal
import socket
import stat
import subprocess
from pathlib import Path

from research.r35b import island13 as old
from research.r35b.b2.intake import digest, require, same, unique
from research.r36b.g1 import authority

# linux/sched.h. NEWPID applies to the *next child* after unshare.
NEWUSER = 0x10000000
NEWNS = 0x00020000
NEWIPC = 0x08000000
NEWPID = 0x20000000
NEWNET = 0x40000000
PROC_OPTIONS = ("nosuid", "nodev", "noexec", "noatime")
SPENT = Path.home() / ".local/state/rua/r36-joint-consumed-v1/r36-j1-pilot32-v1.spent"


def _roots():
    assets = old._paths()
    return (
        authority.ROOT,
        assets["testbed34"].parents[3],
        assets["policy.pt"].parents[6],
        assets["scene.xml"].parent,
        Path.home() / ".cache/rua-r18-v2",
        Path.home() / ".cache/rua-e003-r2",
        SPENT.parent,
    )


def preflight(root):
    """Host checks only. Never create, clean or reuse an output directory."""
    require(
        root.is_absolute()
        and root == root.resolve()
        and root.parent.is_dir()
        and not root.exists()
        and not root.is_symlink()
        and not any((p / ".git").exists() for p in root.parents)
        and not any(
            root.is_relative_to(p) for p in (*_roots(), "/tmp", "/dev", "/run", "/proc", "/sys")
        ),
        "unsafe or existing output",
    )
    require(
        all(p.resolve() == p and p != Path("/") and p.is_dir() for p in _roots()[:-1])
        and len(list(Path("/proc/self/task").iterdir())) == 1
        and all(
            shutil.which(name, path="/usr/bin:/usr/sbin:/bin:/sbin") for name in ("ip", "mount")
        )
        and os.access(root.parent, os.W_OK),
        "unavailable isolation prerequisites",
    )
    old.validate_assets()
    return True


def _consume_proof(fd, grant, review):
    import fcntl

    item = os.fstat(fd)
    require(
        stat.S_ISREG(item.st_mode)
        and stat.S_IMODE(item.st_mode) == 0o400
        and item.st_uid == os.geteuid()
        and item.st_nlink == 1
        and os.path.samestat(item, SPENT.lstat())
        and SPENT == SPENT.resolve()
        and fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE == os.O_RDONLY
        and 0 < item.st_size <= 4096,
        "invalid consumption descriptor",
    )
    record = json.loads(os.pread(fd, item.st_size, 0), object_pairs_hook=unique)
    require(same(record, dict(grant=grant, review_sha=review)), "wrong consumption record")


def _syscall(fn, *args):
    libc = ctypes.CDLL(None, use_errno=True)
    if getattr(libc, fn)(*args) == -1:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _fork(work):
    """Keep the parent alive and propagate death down to the namespace init."""
    parent = os.pidfd_open(os.getpid())
    try:
        pid = os.fork()
    except BaseException:
        os.close(parent)
        raise
    if pid == 0:
        ok = False
        try:
            _syscall("prctl", 1, signal.SIGKILL, 0, 0, 0)  # PR_SET_PDEATHSIG
            require(not select.select([parent], [], [], 0)[0], "lost parent")
            os.close(parent)
            ok = work() is True
        except BaseException as exc:
            os.write(2, (f"isolated failure {type(exc).__name__}: {str(exc)[:160]}\n").encode())
        finally:
            os._exit(0 if ok else 1)
    os.close(parent)
    try:
        _, status = os.waitpid(pid, 0)
        return os.waitstatus_to_exitcode(status) == 0
    except BaseException:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
        raise


def _mount(folder):
    def mount(*args):
        subprocess.run(["mount", *args], check=True, stdin=subprocess.DEVNULL)

    require(os.getpid() == 1, "not private PID init")
    mount("--make-rprivate", "/")
    mount("-t", "proc", "-o", ",".join(PROC_OPTIONS), "proc", "/proc")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    for p in ("/tmp", "/run"):
        mount("-t", "tmpfs", "tmpfs", p)
    hidden = Path("/tmp/devices")
    hidden.mkdir()
    for dev in old.DEVICES:
        (hidden / dev).touch()
        mount("--bind", "/dev/" + dev, hidden / dev)
    mount("-t", "tmpfs", "tmpfs", "/dev")
    Path("/dev/shm").mkdir()
    for dev in old.DEVICES:
        dest = Path("/dev") / dev
        dest.touch()
        mount("--bind", hidden / dev, dest)
    for tree in (*_roots(), folder.parent):
        mount("--bind", tree, tree)
        if tree == folder.parent:
            mount("--bind", folder, folder)
        mount("-o", "remount,bind,ro", tree)
    os.chdir(authority.ROOT)


def _verify(folder, parent_ns):
    require(
        os.getpid() == 1
        and all(parent_ns[k] != v for k, v in old._ns().items())
        and socket.if_nameindex() == [(1, "lo")]
        and set(os.listdir("/dev")) == set(old.DEVICES) | {"shm"},
        "namespace, network or device exposure",
    )
    for name, minor in old.DEVICES.items():
        item = os.stat("/dev/" + name)
        require(
            stat.S_ISCHR(item.st_mode) and item.st_rdev == os.makedev(1, minor),
            "unexpected device",
        )
    mounts = {}
    proc_flags = set()
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields, info = line.split(" - ", 1)
        parts = fields.split()
        if parts[4] in ("/proc", "/dev", "/tmp", "/run"):
            require(not any(x.startswith("shared:") for x in parts), "shared mount")
            mounts[parts[4]] = info.split()[0]
            if parts[4] == "/proc":
                proc_flags = set(parts[5].split(","))
    require(
        mounts == {"/proc": "proc", "/dev": "tmpfs", "/tmp": "tmpfs", "/run": "tmpfs"}
        and proc_flags.issuperset(PROC_OPTIONS)
        and Path.cwd() == authority.ROOT
        and all(
            os.statvfs(p).f_flag & os.ST_RDONLY
            for p in (*_roots(), *old._paths().values(), folder.parent)
        )
        and not os.statvfs(folder).f_flag & os.ST_RDONLY,
        "unconfined input or output",
    )


def isolate(folder, lock_fd, grant, review, work):
    """Only host-side callback. A worker cannot acquire a new shared lock."""
    old.lock_fd(lock_fd)
    require(len(list(Path("/proc/self/task").iterdir())) == 1, "fork requires a single thread")
    parent_ns = old._ns()
    marker = os.open(SPENT, os.O_RDONLY | os.O_NOFOLLOW)
    try:

        def check():
            old.lock_fd(lock_fd)
            _consume_proof(marker, grant, review)
            _verify(folder, parent_ns)

        def inner():
            _mount(folder)
            check()
            return work(check)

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
            _syscall("unshare", NEWUSER)
            Path("/proc/self/setgroups").write_text("deny\n")
            Path("/proc/self/uid_map").write_text(f"0 {uid} 1\n")
            Path("/proc/self/gid_map").write_text(f"0 {gid} 1\n")
            _syscall("unshare", NEWNS | NEWIPC | NEWNET | NEWPID)
            return _fork(inner)

        _consume_proof(marker, grant, review)
        return _fork(bootstrap)
    finally:
        os.close(marker)


def prepare(folder, cell):
    """Stage the exact frozen one-cell inputs. No subprocess is started here."""
    assets = old.validate_assets()
    files = old._paths()
    cache = folder / "cache"
    shutil.copytree(old._template(files), cache, symlinks=True)
    require(old._cache(cache) == old._g2()["private_cache_before_launch"], "cache mismatch")
    script = folder / "disturbances.txt"
    with script.open("xb") as f:
        f.write(("\n".join(cell["disturbances"]) + "\n").encode())
    require(digest(script) == cell["script_sha256"], "different perturbation")
    cmd = [
        files["testbed34"],
        files["scene_two_station.xml"],
        files["task_floating.info"],
        cache,
        files["arx5_ac1_floating.urdf"],
        cell["phase"],
        cell["shift"],
        cell["duration_ticks"],
        script,
        cell["init_grip"],
    ]
    return list(map(str, cmd)), assets
