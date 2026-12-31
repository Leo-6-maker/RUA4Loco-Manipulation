"""Shared testbed34 isolation and staging for reviewed G3/B3 runners.

No authority is granted here. Each caller must enforce its own immutable
review gate both outside and inside. Keep the matrix coordinator alive and
pass_fds=pass_fds() to every per-cell Python subprocess.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_SHA = "010855989fe94d5ea2c0038425b324619e3ade7df5a3a8f98d11d7ca5a6926de"
G2_SHA = "efc9922e1dbf5ea1d1adb4194be94be256ddc4f259309ceeac25d62221b09e95"
G3_SHA = "7baa2cf7c8cf587022f5641f6de57dd29bdb5e1de41bfa761f6f16d800dc90e6"
B3_SHA = "6298150d621d7a8c056650776797d96ab00d07fca5075e2a74a6a494a72c88fb"
PLANS = {
    "research.r35b.g3.execute": ("b2/matrix.json", G3_SHA),
    "research.r35b.async31.execute": ("b3/preregistration.json", B3_SHA),
}
NAMESPACES = ("user", "mnt", "pid", "net", "ipc")
DEVICES = {"null": 3, "random": 8, "urandom": 9, "zero": 5}
SHAS = {"RUA_EXEC_SHA": 40, "RUA_CONFIGURATION_SHA": 64, "RUA_APPROVAL_SHA": 64}
USED = Path.home() / ".local/state/rua/r35b-consumed-v1"
LOCK = Path.home() / ".cache/rua/r35-physics.lock"


def _check(ok, why):
    if not ok:
        raise ValueError(why)


def _hash(p):
    _check(not p.is_symlink() and p.is_file(), "missing or linked " + p.name)
    with p.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def _pinned(p, digest):
    _check(_hash(p) == digest, "unreviewed " + p.name)
    return json.loads(p.read_bytes())


def _g2():
    return _pinned(ROOT / "reports/r35b/manifest.json", G2_SHA)


def _paths():
    build = _pinned(ROOT / "research/r34/results/build_sha.json", BUILD_SHA)
    files = {Path(k).name: Path(k) for k in build}
    exe = files["testbed34"]
    tree = exe.parents[3]
    files["scene_two_station.xml"] = tree / "research/r34/scenes/scene_two_station.xml"
    return files


def _template(files):
    return files["testbed34"].parents[1] / "cache_template"


def _cache(folder):
    _check(folder.is_dir() and folder.resolve() == folder, "invalid cache root")
    hashes = {}
    for p in sorted(folder.rglob("*")):
        _check(not p.is_symlink(), "cache symlink")
        if not p.is_dir():
            hashes[str(p.relative_to(folder))] = _hash(p)
    return hashes


def validate_assets():
    """Read-only verification against both the original build and G2 commitments."""
    g2 = _g2()
    files = _paths()
    exe = files["testbed34"]
    source = ROOT / "research/r34"
    _check(
        _pinned(source / "results/build_sha.json", BUILD_SHA)
        == json.loads((exe.parent / "sha.json").read_bytes()),
        "build inventory",
    )
    actual = {key: _hash(path) for key, path in files.items()}
    _check(actual == g2["physics_assets"] and os.access(exe, os.X_OK), "asset mismatch")
    _check(
        _hash(source / "scenes/scene_two_station.xml") == actual["scene_two_station.xml"],
        "scene mismatch",
    )
    _check(_cache(_template(files)) == g2["private_cache_before_launch"], "frozen cache mismatch")
    return actual


def _environment():
    values = {k: os.environ.get(k, "") for k in (*SHAS, "RUA_R35B_OUTPUT_ROOT", "RUA_REVIEW_DIR")}
    for k, n in SHAS.items():
        _check(re.fullmatch(r"[0-9a-f]{" + str(n) + r"}", values[k]), k)
    out = Path(values["RUA_R35B_OUTPUT_ROOT"])
    review = Path(values["RUA_REVIEW_DIR"])
    for d in (out, review):
        _check(
            d.is_absolute()
            and d.resolve() == d
            and d.is_dir()
            and d != Path("/")
            and not any(d.is_relative_to(t) for t in ("/tmp", "/run", "/dev", "/proc", "/sys"))
            and not any((p / ".git").exists() for p in (d, *d.parents)),
            "unsafe external directory",
        )
    _check(not out.is_relative_to(review) and not review.is_relative_to(out), "overlapping roots")
    return values


def _readonly():
    files = _paths()
    home = Path.home()
    roots = (
        ROOT,
        files["testbed34"].parents[3],
        files["policy.pt"].parents[6],
        files["scene.xml"].parent,
        home / ".cache/rua-r18-v2",
        home / ".cache/rua-e003-r2",
        Path(os.environ["RUA_REVIEW_DIR"]),
    )
    for p in roots:
        _check(p != Path("/") and p.resolve() == p and p.is_dir(), "read-only root")
    return roots


def _plan(module):
    name, digest = PLANS[module]
    return _pinned(ROOT / "research/r35b" / name, digest)


def _script(module, run_id, lines):
    plan = _plan(module)
    _check(
        isinstance(lines, (list, tuple))
        and lines
        and all(isinstance(s, str) and s and not any(ch in s for ch in "\r\n\0") for s in lines),
        "invalid disturbance lines",
    )
    raw = ("\n".join(lines) + "\n").encode()
    if module == "research.r35b.g3.execute":
        pins = {c["run_id"]: c["script_sha256"] for c in plan["cells"]}
        _check(hashlib.sha256(raw).hexdigest() == pins.get(run_id), "unregistered G3 script")
    else:
        _check(
            raw == b"CUBE_INIT 0.435 0.000 0.522\n"
            and run_id in {c["run_id"] for c in plan["cells"]},
            "unregistered B3 script",
        )
    return raw


def _destination(folder, output):
    _check(
        folder.is_absolute()
        and folder.parent == output
        and folder.resolve() == folder
        and re.fullmatch(r"[A-Za-z0-9_-]+", folder.name)
        and not folder.exists(),
        "run collision or outside root",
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


def _ns():
    return {k: os.readlink("/proc/self/ns/" + k) for k in NAMESPACES}


def lock_fd(fd=None):
    """Return the inherited open file description, never acquire a fresh run lock."""
    import fcntl

    fd = int(os.environ["RUA_LOCK_FD"]) if fd is None else fd
    _check(
        fd >= 3
        and os.path.samestat(os.fstat(fd), LOCK.lstat())
        and stat.S_ISREG(os.fstat(fd).st_mode),
        "wrong lock descriptor",
    )
    # A separate open must conflict. The inherited description must already
    # hold this lock and therefore be able to reassert it without blocking.
    with LOCK.open("rb") as probe:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        else:
            raise ValueError("unlocked island")
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return fd


def _stamp(env):
    """Bind a consumed authorization to one matrix, lock and output directory."""
    stage = {"research.r35b.g3.execute": "G3", "research.r35b.async31.execute": "B3"}[
        env["RUA_ISLAND_MODULE"]
    ]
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
    _check(os.environ.get("RUA_ISLAND_MODULE") in PLANS, "missing matrix identity")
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
        and args[3] in PLANS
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


def _occupied():
    # Old experiments may predate the run lock. Linux comm truncates at 15 bytes.
    for f in Path("/proc").glob("[0-9]*/comm"):
        try:
            name = f.read_text(errors="replace").strip()
        except (FileNotFoundError, ProcessLookupError):
            continue
        if name.startswith(("testbed", "rl_sim_mujoco", "go2_x5_ocs2", "mujoco")):
            return True
    return False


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

        def git(*args):
            return subprocess.check_output(
                ["git", "--no-optional-locks", *args],
                cwd=ROOT,
                env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
                text=True,
            ).strip()

        _check(
            git("rev-parse", "HEAD") == env["RUA_EXEC_SHA"] and not git("status", "--porcelain"),
            "dirty or wrong execution SHA",
        )
        _plan(argv[3])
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
            "research.r35b.island13",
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
