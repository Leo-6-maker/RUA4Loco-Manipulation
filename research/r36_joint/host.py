"""Live GitHub push and clock witness, original WSL capacity and source lock."""

import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from research.r35b.b2.intake import digest, load, require, same
from research.r36b.allocation import ROOT, allocations
from scripts import r36_j1_gate as gate

from . import island, lock, watch

MAIN = "34134040553ef248398bae335af6165c7078a038"
PROJECT = "Leo-6-maker/RUA4Loco-Manipulation"
WORKFLOW = ".github/workflows/ci.yml"
EXEC = lock.REPORT / "execution_lock.json"
HISTORY = Path.home() / "projects" / "rua-sys0-r34-decision" / "outputs" / "SYS0-R34"
HOME = Path.home() / "rua-experiments"
OUTPUT = HOME / "r36-j1-pilot32-v1"
COMMAND = "OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 .venv/bin/python -u -B -m research.r36_joint.night --execute"
GIB = 1 << 30


def permit():
    g = gate._policy(gate._blob(MAIN, gate.PERMIT))
    require(gate._text("rev-parse", "refs/remotes/origin/main") == MAIN, "unexpected M")
    require(
        gate._blob(MAIN, g["conditional_runner"]) == Path(gate.__file__).read_bytes(), "wrong gate"
    )
    return g


def ci_verdict(doc, sha, branch, pinned=None):
    require(
        doc["head_sha"] == sha == doc["head_commit"]["id"]
        and doc["event"] == "push"
        and doc["head_branch"] == branch
        and doc["repository"]["full_name"] == doc["head_repository"]["full_name"] == PROJECT
        and doc["name"] == "CI"
        and doc["path"] == WORKFLOW
        and doc["workflow_id"] == 461982507
        and doc["status"] == "completed"
        and doc["conclusion"] == "success"
        and (pinned is None or doc["id"] == pinned)
        and doc["html_url"] == f"https://github.com/{PROJECT}/actions/runs/{doc['id']}",
        "CI is not exact successful repository push",
    )
    return {
        k: doc[k]
        for k in (
            "head_sha",
            "head_branch",
            "path",
            "id",
            "run_attempt",
            "workflow_id",
            "event",
            "status",
            "conclusion",
            "html_url",
        )
    }


def check_ci(sha, branch, pinned=None):
    # Request a fresh response, without an ambient credential or a local CI mirror.
    require(re.fullmatch("[0-9a-f]{40}", sha), "sha")
    url = (
        f"https://api.github.com/repos/{PROJECT}/actions/workflows/ci.yml/runs"
        f"?event=push&head_sha={sha}&per_page=20&_={time.time_ns()}"
    )
    req = urllib.request.Request(
        url, headers={"Cache-Control": "no-cache", "Accept": "application/vnd.github+json"}
    )
    start = time.time()
    with urllib.request.urlopen(req, timeout=12) as h:
        require(h.status == 200 and h.url == url, "untrusted CI endpoint")
        stamp = parsedate_to_datetime(h.headers["Date"])
        data = gate._read(h.read())
    end = time.time()
    require(
        stamp.tzinfo is not None
        and end - start <= 12
        and start - 2.5 <= stamp.timestamp() <= end + 1.5,
        "network clock",
    )
    hits = [x for x in data["workflow_runs"] if x["head_branch"] == branch and x["event"] == "push"]
    require(len(hits) == 1, "missing or ambiguous push")
    return dict(
        ci_verdict(hits[0], sha, branch, pinned),
        server_date=stamp.isoformat(),
        utc=datetime.fromtimestamp(end, UTC).isoformat(),
        rtt_s=round(end - start, 6),
    )


def ci_set(e, q=None):
    fixed = permit()["source_ci_runs"]
    data = dict(
        M=check_ci(MAIN, "main"),
        A=check_ci(gate.A, "research/r36a-agy", fixed["a"]),
        B=check_ci(gate.B, "engineering/r36b-codex", fixed["b"]),
        E=check_ci(e, gate.BRANCH),
    )
    if q is not None:
        data["Q"] = check_ci(q, gate.BRANCH)
    for doc in data.values():
        require(
            gate._blob(doc["head_sha"], WORKFLOW) == (ROOT / WORKFLOW).read_bytes(),
            "CI definition changed",
        )
    return data


def _history_peak():
    def size(d):
        return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())

    groups = {}
    for name, pattern, count in (
        ("B3", "b3-ce7f2a28-run/b3_*", 24),
        ("B43", "run-b43-xAYlNrA7/b4_*", 12),
    ):
        dirs = [p for p in (HOME / "r35b").glob(pattern) if (p / "states.bin").is_file()]
        require(len(dirs) == count, "wrong historical host")
        groups[name] = dict(n=len(dirs), peak_bytes=max(map(size, dirs)))
    cache = size(island.old._template(island.old._paths()))
    largest = max(r["peak_bytes"] for r in groups.values())
    # Peak already includes the cache. Allow additional full audit and replay
    # sidecars, two copies, kernel/disk overhead and a fixed non-batch margin.
    per_cell = max(96 << 20, largest * 4 + cache)
    return dict(
        history=groups,
        cache_bytes=cache,
        per_cell_bytes=per_cell,
        copies=2,
        reserve_bytes=8 * GIB,
        required_bytes=160 * per_cell * 2 + 8 * GIB,
    )


def capacity():
    require(
        "microsoft" in os.uname().release.lower()
        and os.geteuid() == os.getuid() == 1000
        and ROOT.is_relative_to(Path.home() / "projects")
        and ROOT == Path.cwd()
        and Path(sys.executable).parent == ROOT / ".venv/bin"
        and os.getgid() == 1000
        and not sys.flags.optimize
        and not any(
            os.environ.get(k)
            for k in (
                "LD_PRELOAD",
                "LD_LIBRARY_PATH",
                "ROS_DOMAIN_ID",
                "ROS_MASTER_URI",
                "RMW_IMPLEMENTATION",
                "RUA_XR_ROOT",
                "RUA_XR_PYTHON",
            )
        ),
        "different host, interpreter or runtime",
    )
    estimate = _history_peak()
    free = shutil.disk_usage(HOME).free
    backing = min(shutil.disk_usage(d).free for d in ("/mnt/c", "/mnt/d"))
    mem = (
        int(
            next(
                x.split()[1]
                for x in Path("/proc/meminfo").read_text().splitlines()
                if x.startswith("MemAvailable:")
            )
        )
        * 1024
    )
    cores = len(os.sched_getaffinity(0))
    loadavg = os.getloadavg()[0]
    require(
        min(free, backing) > estimate["required_bytes"]
        and mem >= 4 * GIB
        and cores >= 4
        and loadavg < cores
        and not island.old._occupied(),
        "host has insufficient headroom",
    )
    return dict(
        **estimate,
        free_bytes=free,
        min_backing_free=backing,
        mem_available=mem,
        available_cpus=cores,
        load_1m=loadavg,
        host="original WSL2",
        collection_s=watch.GATHER,
        analysis_s=watch.REPORT,
    )


def linked():
    # Static inspection only: no binary, simulator or dynamic loader invocation.
    def tags(path):
        raw = subprocess.check_output(
            ["/usr/bin/readelf", "-d", path], env={"LC_ALL": "C"}, timeout=5
        ).decode()
        places = []
        for spec in re.findall(r"\((?:RPATH|RUNPATH)\).*?\[(.*?)\]", raw):
            places.extend(
                Path(x.replace("$ORIGIN", str(path.parent))) for x in spec.split(":") if x
            )
        return re.findall(r"\(NEEDED\).*?\[(.*?)\]", raw), places

    exe = island.old._paths()["testbed34"]
    deps, roots = tags(exe)
    found = {}
    work = [(x, roots) for x in deps]
    while work:
        name, dirs = work.pop()
        if name in found:
            continue
        p = next((d / name for d in dirs if (d / name).is_file()), None)
        require(p and p.is_absolute(), "unresolved dependency " + name)
        found[name] = digest(p.resolve())
        more, search = tags(p)
        work.extend((x, search + roots) for x in more)
    return found


def files():
    paths = gate._git("ls-files", "-z").decode().split("\0")
    out = {}
    for rel in paths:
        if not rel or ROOT / rel == EXEC or rel.startswith(gate.PREFIX):
            continue
        p = ROOT / rel
        require(p.is_file() and p.resolve() == p, "untrusted source")
        out[rel] = digest(p)
    return out


def describe():
    g = permit()
    inner = lock.verify()
    env = load(lock.B_ENV)
    return dict(
        schema="rua.r36.J1.execution.v2",
        authorization=MAIN,
        permit_sha256=gate.DIGEST,
        branch=gate.BRANCH,
        selector=lock.SELECTOR,
        source_a=gate.A,
        source_b=gate.B,
        joint_lock=inner,
        environment=env,
        source_files=files(),
        dependencies=linked(),
        private_cache=island.old._cache(island.old._template(island.old._paths())),
        command=COMMAND,
        default="closed",
        legacy_policy="disabled without separate v1 approval",
        cold_starts=160,
        order=g["order"],
        matrix=g["pilot_sha256"],
        deadline=g["deadline"],
        supervision=dict(
            drift_s=watch.DRIFT,
            cell_s=watch.CELL_LIMIT,
            abort_reserve_s=watch.ABORT_MARGIN,
            collect_s=watch.GATHER,
            analysis_s=watch.REPORT,
        ),
        plant=dict(
            arguments=[
                "testbed34",
                "scene_two_station.xml",
                "task_floating.info",
                "private cache",
                "arx5_ac1_floating.urdf",
                "phase",
                "shift",
                "4200",
                "disturbances.txt",
                "0.044",
            ],
            async_realtime=True,
            ros_stack=False,
            backend="isolated_mujoco",
            network="lo",
            transport="xr",
            initial_grip=sorted({x["init_grip"] for x in allocations()}),
            output=OUTPUT.name,
            approach="single-use PID, mount, user, IPC, network namespace per cell",
        ),
    )


def verify():
    require(same(load(EXEC), describe()), "outer execution drift")
    return digest(EXEC)
