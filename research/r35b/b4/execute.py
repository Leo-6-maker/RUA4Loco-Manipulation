"""B4.3. A default invocation only checks pinned CPU inputs and cannot consume a grant."""

import argparse
import json
import os
import re
import secrets
import socket
import subprocess
import time
from pathlib import Path

from rua.backends.system0 import System0Session
from rua.harness.mobile import MobileRequest
from rua.harness.runtime import Runtime

from .. import judge, settle, xr
from ..b2.intake import INIT, ROOT, digest, load, require, same, unique
from ..b2.provider import provider
from ..driver13 import collect, seal, store
from ..matrix13 import BASE, PYTHON, _git, batch, check_decision
from ..settle import canonical
from ..settle import digest as sha
from . import island
from .phase import DESIGN_SHA, GUARD_NS, STALE_NS, PhaseDispatch

STAGE = island.STAGE
PLAN = "0b295488c3854f8d7f3ba8d8f112c91c9c0e485f"
B3 = "267bfecf630bbee1e6d2a045ba163d82a5bf3aad"
CONFIG = Path(__file__).with_name("config.json")
APPROVAL = "reports/audit_r35/B4_APPROVAL.json"


def locked():
    plan = island._plan(island.MODULE)
    cfg = load(CONFIG)
    old = load(CONFIG.parent.parent / "async31/config.json")
    fixed = dict(
        old["fixed"],
        injection="target_only_published_previous_tick",
        guard_ns=GUARD_NS,
        other_delay_ms=0,
    )
    require(
        cfg["stage"] == STAGE
        and cfg["main"] == PLAN
        and cfg["b13"] == BASE
        and cfg["matrix_sha256"] == DESIGN_SHA
        and plan["reference_b3_result"] == B3
        and cfg["allocated"] == 12
        and cfg["physical_approval"] is None
        and cfg["capture_limit_ms"] == 25
        and cfg["latest_arrival_limit_ms"] * 1000000 == STALE_NS
        and cfg["xr_revision"] == xr.REVISION
        and cfg["xr_sha256"] == xr.ARCHIVE
        and same(cfg["fixed"], fixed)
        and same(cfg["assets"], old["assets"])
        and same(cfg["cache"], old["cache"]),
        "changed B4 inputs",
    )
    required = (
        set(old["sources"])
        | {str(p.relative_to(ROOT)) for p in CONFIG.parent.glob("*.py")}
        | {"research/r35b/async31/config.json", "research/r35b/b4/B4_CONTACT_DESIGN.json"}
    )
    require(
        required <= cfg["sources"].keys() and old["sources"].items() <= cfg["sources"].items(),
        "source inventory",
    )
    for name, h in cfg["sources"].items():
        p = ROOT / name
        require(p.resolve().is_relative_to(ROOT) and digest(p) == h, "dependency " + name)
    return dict(
        stage=STAGE,
        module=island.MODULE,
        config=cfg,
        config_sha256=digest(CONFIG),
        cells=plan["cells"],
    )


def review_template(ctx, version):
    require(re.fullmatch("[a-f0-9]{40}", version) and int(version, 16), "execution SHA")
    return dict(
        stage=STAGE,
        version="B4.3",
        execution_sha=version,
        plan_sha=PLAN,
        b13=BASE,
        config_sha256=ctx["config_sha256"],
        matrix_sha256=DESIGN_SHA,
        cells=12,
        pairs=6,
        reruns=0,
        launch_allowed=False,
    )


def validate(ctx, review, version):
    require(same(review, review_template(ctx, version)), "B4 review mismatch")


def authority(ctx, review, version):
    validate(ctx, review, version)
    require(
        _git("remote", "get-url", "origin")
        == "https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git"
        and _git("rev-parse", "HEAD") == version
        and not _git("status", "--porcelain"),
        "unreviewed checkout",
    )
    main = _git("rev-parse", "origin/main")
    require(main != PLAN and _git("merge-base", PLAN, main) == PLAN, "no subsequent main decision")
    # Only the designated Git object is an approval. Never trust a CLI
    # flag, a local CPU_OK report, a review mapping or the other stage.
    path = APPROVAL
    grant = json.loads(_git("show", f"{main}:{path}"), object_pairs_hook=unique)
    check_decision(ctx, review, version, grant)
    require(
        same(grant, load(Path(os.environ["RUA_REVIEW_DIR"]) / "approval.json")),
        "grant copy mismatch",
    )

    require(_git("merge-base", B3, version) == B3, "wrong branch lineage")
    cache = Path.home() / ".cache/rua-r18-v2"
    require(
        os.access(cache / "xrenv/bin/python", os.X_OK)
        and xr._archive(cache / "xr")["sparse_sha256"] == ctx["config"]["xr_sha256"],
        "XR inputs",
    )
    return grant


def _host(ctx, review, version):
    grant = authority(ctx, review, version)
    os.environ.update(
        RUA_EXEC_SHA=version,
        RUA_APPROVAL_SHA=sha(canonical(grant)),
        RUA_CONFIGURATION_SHA=ctx["config_sha256"],
    )
    return island.isolate([PYTHON, "-B", "-m", ctx["module"], "--inner"])


def _inside(ctx):
    island.verify_isolation()
    grant = load(Path(os.environ["RUA_REVIEW_DIR"]) / "approval.json")
    require(
        ctx["module"] == os.environ["RUA_ISLAND_MODULE"]
        and ctx["config_sha256"] == os.environ["RUA_CONFIGURATION_SHA"]
        and sha(canonical(grant)) == os.environ["RUA_APPROVAL_SHA"],
        "wrong authority",
    )
    check_decision(ctx, ctx["review"], os.environ["RUA_EXEC_SHA"], grant)


def check_child(ctx, cell):
    _inside(ctx)
    root = Path(os.environ["RUA_R35B_OUTPUT_ROOT"])
    idx = ctx["cells"].index(cell)
    require(
        same(cell, ctx["cells"][idx])
        and not (root / cell["run_id"]).exists()
        and same(load(root / f"intent-{idx:02}.json"), cell)
        and all((root / f"checked-{i:02}.json").is_file() for i in range(idx))
        and not (root / "report.json").exists(),
        "cell not next or already consumed",
    )


def dispatch(module, name):
    return subprocess.run(
        [PYTHON, "-B", "-m", module, "--cell", name],
        pass_fds=island.pass_fds(),
        stdin=subprocess.DEVNULL,
        check=False,
    ).returncode


def _run(folder, cmd, options):
    parent, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    key = secrets.randbelow(2**27) + 1
    req = MobileRequest(folder.name)
    s = proc = supervisor = host = endpoint = None
    errors = []
    rc = None
    try:
        s = System0Session(
            parent, key, folder, async_rt=True, scheduler=options["scheduler"], delay_ms=0
        )
        endpoint = PhaseDispatch(s, options)
        host = s.host = xr.XRHost(endpoint)
        task = Runtime.mobile(req, s, provider)
        env = dict(
            os.environ,
            R34_ISLAND="1",
            CHANNEL=str(child.fileno()),
            TOKEN=str(key),
            OCS2_CODEGEN_DIR=str(folder / "cache"),
            ASYNC_REALTIME=str(int(options["async_rt"])),
        )
        with host, (folder / "plant.log").open("xb") as log:
            island.verify_isolation()
            require(digest(Path(cmd[0])) == settle.PLANT, "untrusted plant")
            proc = subprocess.Popen(
                cmd,
                cwd=folder,
                pass_fds=[child.fileno()],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            store(
                folder / "start.json",
                dict(pid=proc.pid, ns=time.monotonic_ns(), run_id=req.task_id),
            )
            child.close()
            supervisor = settle.SupervisedRun(task, proc)
            task.run()
    except Exception as exc:
        errors.append("transport:" + type(exc).__name__)
    finally:
        child.close()
        try:
            parent.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        if proc:
            try:
                rc = proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                errors.append("child_stop_timeout")
                proc.kill()  # only this newly-created, isolated child
                rc = proc.wait()
        if s and s.thread:
            s.thread.join(3)
            if s.thread.is_alive():
                errors.append("receiver_did_not_stop")
        parent.close()
    try:
        entered = time.monotonic_ns()
        result = collect(folder, s, None, supervisor, rc, errors)
        returned = time.monotonic_ns()
        store(
            folder / "phase.json",
            dict(
                target=endpoint.trace if endpoint else [],
                collect_start_ns=entered,
                collect_return_ns=returned,
            ),
        )
        return result
    finally:
        if s and s.journal:
            s.journal.close()


def execute_cell(context, cell):
    check_child(context, cell)
    folder = Path(os.environ["RUA_R35B_OUTPUT_ROOT"]) / cell["run_id"]
    inputs = dict(
        cell,
        sha=context["review"]["execution_sha"],
        config_sha256=context["config_sha256"],
        matrix_sha256=DESIGN_SHA,
    )
    cmd, assets, cache = island.prepare(folder, [INIT])
    require(cache == context["config"]["cache"], "cache mismatch")
    require(assets == context["config"]["assets"], "changed frozen assets")
    inputs = dict(
        inputs,
        assets=assets,
        cache=cache,
        judge=digest(Path(judge.__file__)),
        dist=digest(folder / "disturbances.txt"),
        dirty=False,
    )
    store(folder / "inputs.json", inputs)
    try:
        result = _run(folder, cmd, inputs)
    except Exception as exc:
        store(folder / "failure.json", dict(error=type(exc).__name__, run_id=cell["run_id"]))
        seal(folder)
        raise
    store(folder / "result.json", result)
    seal(folder)
    return 1 if result["errors"] else 0


def cli():
    stage = STAGE
    parser = argparse.ArgumentParser()
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--launch", action="store_true")
    opts.add_argument("--inner", action="store_true")
    opts.add_argument("--cell")
    opts.add_argument("--inspect", type=Path, help="read-only review directory")
    args = parser.parse_args()
    try:
        ctx = locked()
        if not (args.launch or args.inner or args.cell):
            if args.inspect:
                ctx["review"] = load(args.inspect / "review.json")
                validate(ctx, ctx["review"], ctx["review"]["execution_sha"])
            print(
                json.dumps(
                    dict(
                        stage=stage,
                        preflight="CPU_OK",
                        config_sha256=ctx["config_sha256"],
                        cells=len(ctx["cells"]),
                        approved=False,
                        launch_allowed=False,
                        physical_starts=0,
                        review_checked=bool(args.inspect),
                    ),
                    sort_keys=True,
                )
            )
            return 0
        external = Path(os.environ["RUA_REVIEW_DIR"])
        review = ctx["review"] = load(external / "review.json")
        version = review["execution_sha"]
        validate(ctx, review, version)
        if args.launch:
            return _host(ctx, review, version)
        _inside(ctx)
        if args.cell:
            cell = next(c for c in ctx["cells"] if c["run_id"] == args.cell)
            return execute_cell(ctx, cell)
        root = Path(os.environ["RUA_R35B_OUTPUT_ROOT"])
        from .adjudicate import check, summary

        report = batch(
            ctx,
            lambda name: dispatch(ctx["module"], name),
            check,
            lambda c, r: summary(c, r, root),
            root,
        )
        return int(bool(report["first_fault"] or report["missing"] or "analysis_failure" in report))
    except (
        OSError,
        StopIteration,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        print(
            json.dumps(
                dict(
                    stage=stage,
                    error=type(exc).__name__,
                    reason=str(exc)[:240],
                    launch_allowed=False,
                )
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
