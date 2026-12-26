"""R13 r02. Authorized isolated stand/air macro only. One immutable batch per slot."""

import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import run_sys0 as native
from r7_common import BENCH, R6, WS, git, read, require, sha, write
from r7_exit import ownership
from r10_campaign import index
from r10_read import definitions
from r12_life import PRIVATE
from r13_registry import BIN, LIFE, NODE, ROOT, freeze
from r13_stage import PREFIX, SCRIPT, environment, validate
from run_handoff import clear
from run_wbc_harness import loadmap
from wbc_cache import collect, stable

from rua.studio.feed import own

R02 = ROOT.parent / "r02"
APPOINTED = "115518c83fef001c97b97ec27a110c1a4491f272e90380c1595ea45a32bb2b8a"
SLOTS = ("X1", "X2", "Q-D", "Q-A")
PROGRAM = (
    PRIVATE.split('cd "$1"')[0]
    + """
test "$ROS_DOMAIN_ID" = 72
export OCS2_CODEGEN_DIR="$RUA_PRIVATE_CACHE"
export ROS_LOG_DIR="$1/logs" ROS_HOME=/tmp/ros XDG_CACHE_HOME=/tmp/cache
mkdir -p "$ROS_LOG_DIR" "$ROS_HOME" "$XDG_CACHE_HOME"
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
test ! -e /dev/input
cd "$1"
ps -eo pid,ppid,pgid,cmd > prelaunch.txt
rc=0
xvfb-run -a -s '-screen 0 800x600x24' /usr/bin/python3 -Bu "$2" "$1" "$3" || rc=$?
ps -eo pid,ppid,pgid,cmd > postlaunch.txt
exit "$rc"
"""
)


def preflight():
    return inherited(freeze(), ROOT, SCRIPT)


def inherited(ref, root, script):
    prefix = root / "staging-v2"
    require(
        sha(root / "seal.json") == APPOINTED
        and read(root / "seal.json") == {k: v for k, v in index(root).items() if k != "seal.json"},
        "r01",
    )
    validate(root, script)
    evidence = read(prefix / "sources.json")
    require(
        index(prefix / "overlay") == evidence["overlay"]
        and all(sha(script / k) == v for k, v in evidence["scripts"].items()),
        "private management pins",
    )
    for k in ("A1-2", "A1-4"):
        r = read(root / k / "result.json")
        require(
            r["entry"] == "managed"
            and r["matched"] == r["targets"] > 0
            and r["status"] == "CLEAN"
            and r["disabled"] > 0
            and r["spin_return_ms"] <= r["executor_ms"] <= r["destroy_ms"] <= r["shutdown_ms"],
            "managed path",
        )
        require(
            all(sha(Path(p)) == h for p, h in read(root / k / "identity.json")["binaries"].items()),
            "ROS libraries",
        )
    require(
        shutil.disk_usage(root).free > 4 * 1024**3 and "microsoft" in os.uname().release.lower(),
        "host",
    )
    require(
        not any(
            os.environ.get(k)
            for k in (
                "LD_PRELOAD",
                "RUA_PRIVATE_CACHE",
                "RUA_OVERLAY",
                "SYS0_SCENE",
                "RUA_TRACE",
                "ROS_DOMAIN_ID",
                "WBC_ROS_DOMAIN_ID",
            )
        ),
        "foreign graph",
    )
    require(not git("status", "--porcelain"), "dirty")
    spec = clear()
    baseline = read(next(R6.glob("runs/*83e643a0/manifest.json")))
    for k in (
        "pair",
        "trace_build",
        "inputs",
        "config",
        "protocol",
        "policy",
        "domain",
        "timestep",
        "layout2",
    ):
        require(spec[k] == baseline[k], k)
    require(sha(BIN.parent / "receiver_test") == ref["build"]["test"], "driver")
    subprocess.run([BIN.parent / "receiver_test"], check=True)
    info = read(BENCH / "result.json")
    require(
        len(info["tests"]) == 9
        and all(t["passed"] for t in info["tests"])
        and info["model"]["assets"] == native.asset_hashes()
        and sha(BENCH / "scene.xml") == sha(WS / native.r3.SCENE) == ref["scene"]
        and info["model"] == ref["model"],
        "model",
    )
    link = Path("outputs/SYS0/bench") / BENCH.name
    if not link.exists():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(BENCH.resolve(), target_is_directory=True)
    require(link.resolve() == BENCH.resolve(), "mapping")
    require(
        all(
            sha(Path("configs/experiments") / (k + ".json")) == h for k, h in ref["limits"].items()
        ),
        "protection",
    )
    cache = read(R6 / "cache-review.json")
    require(
        collect(WS / ".cache/ocs2") == cache["output"]
        and all(sha(WS / p) == h for p, h in cache["cache"].items()),
        "shared cache",
    )
    for v in stable(read(R6 / "slots/W0-01/active.json")).values():
        require(
            all(sha(Path(p)) == h for p, h in v["libraries"].items()), "previous runtime dependency"
        )
    require(all(sha(Path(p)) == h for p, h in ref["probe"].items()), "probe")
    require(
        sha(Path("scripts/run_sys0.py")) == ref["interface"]
        and sha(root / "source/receiver_lifecycle.py") == LIFE,
        "source",
    )
    spec.update(sys0=baseline["sys0"], trial="hold", build_id=baseline["build_id"])
    return spec


def env(folder, root=ROOT):
    codegen = folder.parent.parent / "codegen"
    codegen.mkdir()
    data = dict(
        HOME=str(Path.home()),
        PATH="/usr/sbin:/usr/bin:/bin",
        LANG="C.UTF-8",
        WBC_ROOT_R8=str(WS),
        MAPPED_USER=str(os.getuid()),
        PYTHONDONTWRITEBYTECODE="1",
        **environment(root),
        RUA_STATE_FILE=str(folder / "sim.bin"),
        RUA_TRACE=str(folder),
        RUA_PRIVATE_CACHE=str(codegen),
        SYS0_SCENE=str((BENCH / "scene.xml").resolve()),
        LIBGL_ALWAYS_SOFTWARE="1",
        GO2_FAST_VIEW="1",
        LP_NUM_THREADS="2",
        R13_RUN=read(folder / "manifest.json")["r13"]["run_id"],
    )
    for k in ("net", "mnt", "pid", "ipc"):
        data["OUTER_" + k] = os.readlink("/proc/self/ns/" + k)
    return data


def execute(folder, ws, binary, old, *, root=ROOT, entry="r13_online.py"):
    require(binary == BIN and not old and folder.is_absolute() and ws == WS, "existing binary")
    out = folder.parent.parent
    command = [
        "unshare",
        "-Urnimpf",
        "--kill-child",
        "--mount-proc",
        "bash",
        "-ec",
        PROGRAM,
        "slot",
        str(folder),
        str(SCRIPT / entry),
        str(binary),
    ]
    environ = env(folder, root)
    write(out / "launch.json", dict(argv=command, env=environ, wall=time.monotonic()))
    stop = threading.Event()
    with ThreadPoolExecutor(2) as pool, (folder / "probe.log").open("x") as log:
        maps = pool.submit(loadmap, stop, out)
        capture = pool.submit(native.r3.drain, folder, stop)
        try:
            proc = subprocess.Popen(
                command,
                cwd=ws,
                env=environ,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            write(out / "pid.json", dict(unshare=proc.pid))
            try:
                rc = proc.wait(timeout=210)
            finally:
                for sig, seconds in [(signal.SIGINT, 25), (signal.SIGTERM, 4), (signal.SIGKILL, 3)]:
                    if proc.poll() is not None:
                        break
                    write(out / ("interruption-" + sig.name + ".json"), dict(mono=time.monotonic()))
                    os.killpg(proc.pid, sig)
                    try:
                        proc.wait(timeout=seconds)
                    except subprocess.TimeoutExpired:
                        continue
        finally:
            stop.set()
            maps.result()
            write(
                folder / "buffer.json", dict(rows=capture.result(), capacity=65536, overflow=False)
            )
    libraries = read(out / "libraries.json")
    loaded = {k: dict(pid=v["pid"], sha=sha(Path(v["exe"]))) for k, v in libraries.items()}
    for p, h in libraries.get("fixed", {}).get("libraries", {}).items():
        if "libmujoco.so" in p:
            loaded["libmujoco"] = h
    write(folder / "loaded.json", loaded)
    return rc


def check():
    spec = preflight()
    require(not R02.exists(), "existing round")
    R02.mkdir()
    log = R02 / "management.json"
    write(
        log,
        dict(
            r01=APPOINTED,
            appointed=LIFE,
            node=NODE,
            authority="Owner designated this fixed manager for the R13 independent simulation copy, verify X and Q under inherited conditions",
            protocol=sha(Path("docs/protocols/SYS0_R13.md")),
            slots=SLOTS,
            original="a995d665 SAFETY_STOP",
        ),
    )
    dry_run(R02, ROOT)
    decision = definitions("scripts/r9_exit.py", ("decision",)).decision(
        distinct=True, matched=True, shared=False, common=True
    )
    require(decision["ONLINE_GATE"] == "ELIGIBLE_FOR_X2", "independent gate")
    write(
        R02 / "qualification.json",
        dict(
            **decision,
            seed=spec["seed"],
            management=sha(R02 / "management.json"),
            lifecycle=["A1-2", "A1-4"],
            provider=sha(R6 / "provider.json"),
            entry=sha(PREFIX / "sources.json"),
            code={
                f.name: sha(f)
                for f in sorted(SCRIPT.glob("r13*.py"))
                if f.name
                in (
                    "r13_online.py",
                    "r13_trial.py",
                    "r13_manager.py",
                    "r13_batch.py",
                    "r13_stage.py",
                )
            },
            stop="original key 2, HOLD acknowledgment, 1.6 s, original close, each leaf or stop",
        ),
    )
    print(decision)


def dry_run(round_dir, root):
    tmp = round_dir / "dry" / "runs" / "offline"
    tmp.mkdir(parents=True)
    write(tmp / "manifest.json", dict(r13=dict(run_id=uuid4().hex)))
    stub = tmp / "no_graph.py"
    stub.write_text(f"""import sys,os,json
from pathlib import Path
sys.path.insert(0,{str(SCRIPT)!r})
import r13_online
from r13_manager import resolve
r13_online.private()
import sys0_probe as p
run,ros,manager=resolve()
assert not ros.ok()
assert Path(os.environ["SYS0_SCENE"]).is_file()
assert os.access(sys.argv[2],os.X_OK)
assert os.statvfs(os.environ['WBC_ROOT_R8']).f_flag & os.ST_RDONLY
assert Path(os.environ["OCS2_CODEGEN_DIR"]).is_dir()
assert os.environ["DISPLAY"]
Path('env_ok.json').write_text(json.dumps(dict(manager=manager.__name__,ROS=ros.ok(),
    node=run.__code__.co_filename,devices=os.listdir('/dev'),policy='no graph',namespace=os.readlink('/proc/self/ns/net'))))
""")
    with (tmp / "log").open("x") as log:
        subprocess.run(
            [
                "unshare",
                "-Urnimpf",
                "--kill-child",
                "--mount-proc",
                "bash",
                "-ec",
                PROGRAM,
                "offline",
                str(tmp.resolve()),
                str(stub.resolve()),
                str(BIN),
            ],
            cwd=WS,
            env=env(tmp.resolve(), root),
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=30,
        )
    require(not read(tmp / "env_ok.json")["ROS"] and not ownership()["processes"], "preflight")


def launch(slot):
    pos = SLOTS.index(slot)
    gate = read(R02 / "qualification.json")
    require(
        gate["ONLINE_GATE"] == "ELIGIBLE_FOR_X2"
        and gate["management"] == sha(R02 / "management.json")
        and all(sha(SCRIPT / k) == h for k, h in gate["code"].items()),
        "qualification",
    )
    for prior in SLOTS[:pos]:
        require(
            index(R02 / prior) == read(R02 / (prior + ".seal"))
            and read(R02 / prior / "verdict.json")["qualified"] is True,
            "prior slot",
        )
    spec = preflight()
    intent = dict(
        slot=slot,
        run_id=uuid4().hex,
        gate="READY",
        revision=git("rev-parse", "HEAD"),
        binary=str(BIN),
        identity=sha(R02 / "qualification.json"),
        stamp=time.monotonic(),
        change=[
            "first native managed standing shutdown",
            "independent managed cold start",
            "withdraw valid permit",
            "allow same air macro",
        ][pos],
        exclude=[
            "isolated traffic alone",
            "one successful exit",
            "startup or implicit macro invocation",
            "no physical response",
        ][pos],
        next=["X2", "Q-D", "Q-A", "stop and report"][pos],
        on_failure="stop shared online path",
    )
    out = R02 / slot
    with own(WS, native.r3.r2.OUT):
        out.mkdir()
        write(out / "admission.json", intent)
        spec.update(experiment_id=str(out.relative_to("outputs")), r13=intent)
        spec["sys0"]["stage"] = "stand" if pos < 2 else "fingers"
        try:
            result = native.r3.r2.run(
                WS,
                spec,
                BIN,
                "H0",
                "preflight",
                pos % 2 + 1,
                "batch",
                group=slot,
                executor=execute,
                count=2,
            )
            print(result["run"], result.get("status"), flush=True)
        except BaseException:
            (out / "interrupted.txt").write_text(traceback.format_exc())
            raise
    write(out / "after.json", ownership())


if __name__ == "__main__":
    if sys.argv[1] == "check":
        check()
    else:
        launch(sys.argv[1])
