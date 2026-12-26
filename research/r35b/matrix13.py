"""Fail-closed two-stage launch protocol, one host lock and one child per cell.

CPU preflight does not read or mint grants. Execution requires a separate
stage-specific decision published by the reviewer on the verified main ref.
"""

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from . import driver13, island13
from .b2.intake import ROOT, digest, load, require, same, unique
from .settle import canonical
from .settle import digest as sha

PLAN = "b3763674f077208a6e34db5df762e8b18a51eb81"
BASE = "e1aaff4fc8bcf55d8fc74968e1f4d0f0225ea898"
MODULE = {"G3": "research.r35b.g3.execute", "B3": "research.r35b.async31.execute"}
PYTHON = str(ROOT / ".venv/bin/python")
HERE = Path(__file__).resolve().parent


def locked(stage):
    module = MODULE[stage]
    path = HERE / module.split(".")[2] / "config.json"
    cfg = load(path)
    plan = island13._plan(module)
    require(
        cfg["stage"] == stage
        and cfg["main"] == PLAN
        and cfg["b13"] == BASE
        and cfg["matrix_sha256"] == island13.PLANS[module][1]
        and len(plan["cells"]) == cfg["allocated"] == (12 if stage == "G3" else 24)
        and cfg["assets"] == load(ROOT / "reports/r35b/b13/assets.json")["assets"]
        and cfg["physical_approval"] is None,
        "configuration mismatch",
    )
    for name, h in cfg["sources"].items():
        source = ROOT / name
        require(
            source.resolve().is_relative_to(ROOT) and digest(source) == h,
            "changed dependency " + name,
        )
    return dict(
        stage=stage, module=module, config=cfg, config_sha256=digest(path), cells=plan["cells"]
    )


def expected(stage, version, review, context):
    return dict(
        stage=stage,
        decision="APPROVE_PHYSICAL",
        simulation_only=True,
        execution_sha=version,
        b13=BASE,
        config_sha256=context["config_sha256"],
        matrix_sha256=context["config"]["matrix_sha256"],
        review_sha256=sha(canonical(review)),
        count=len(context["cells"]),
        reruns=0,
    )


def _git(*args):
    return (
        subprocess.check_output(
            ["git", "--no-optional-locks", *args],
            cwd=ROOT,
            stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home())},
        )
        .decode()
        .strip()
    )


def check_decision(ctx, review, version, grant):
    require(
        len(version) == 40
        and int(version, 16) > 0
        and same(grant, expected(ctx["stage"], version, review, ctx)),
        "not approved for this matrix",
    )


def _host(ctx, review, version):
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
    path = f"reports/audit_r35/{ctx['stage']}_APPROVAL.json"
    grant = json.loads(_git("show", f"{main}:{path}"), object_pairs_hook=unique)
    check_decision(ctx, review, version, grant)
    require(
        same(grant, load(Path(os.environ["RUA_REVIEW_DIR"]) / "approval.json")),
        "grant copy mismatch",
    )
    os.environ.update(
        RUA_EXEC_SHA=version,
        RUA_APPROVAL_SHA=sha(canonical(grant)),
        RUA_CONFIGURATION_SHA=ctx["config_sha256"],
    )
    return island13.isolate([PYTHON, "-B", "-m", ctx["module"], "--inner"])


def _inside(ctx):
    island13.verify_isolation()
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


def batch(ctx, dispatch, check, summary, root):
    """Stop on the first affected assignment. Always retain allocation and first fault."""
    require(root.is_dir() and not any(root.iterdir()), "output not empty")
    rows = []
    results = []
    failure = None
    driver13.store(root / "request.json", dict(config=ctx["config"], review=ctx["review"]))
    for i, cell in enumerate(ctx["cells"]):
        name = cell["run_id"]
        folder = root / name
        driver13.store(root / f"intent-{i:02}.json", cell)
        record = dict(run_id=name, start_ns=time.monotonic_ns(), cold_start=None)
        rows.append(record)
        try:
            rc = dispatch(name)
            record.update(end_ns=time.monotonic_ns(), returncode=rc)
            if (folder / "start.json").exists():
                record["cold_start"] = True
                witness = load(folder / "start.json")
                require(
                    witness["run_id"] == name
                    and record["start_ns"] <= witness["ns"] <= record["end_ns"],
                    "start attribution",
                )
            record["seal"] = digest(folder / "hashes.json")
            raw = load(folder / "result.json")
            if raw.get("started") is False and record["cold_start"] is None:
                record["cold_start"] = False
            require(raw.get("started") is record["cold_start"], "missing start witness")
            result = check(root, cell, ctx, results)
            results.append(result)
            driver13.store(root / f"checked-{i:02}.json", result)
            require(
                rc == 0 and record["cold_start"] and not result.get("red_lines"),
                "interrupted or red line",
            )
        except Exception as exc:
            record.setdefault("end_ns", time.monotonic_ns())
            if (folder / "start.json").is_file():
                record["cold_start"] = True
            failure = dict(run_id=name, error=type(exc).__name__, reason=str(exc)[:320])
            break
    driver13.store(root / "runs.json", rows)
    report = dict(
        allocated=len(ctx["cells"]),
        attempted=len(rows),
        cold_starts=sum(x["cold_start"] is True for x in rows),
        unknown_starts=sum(x["cold_start"] is None for x in rows),
        checked=len(results),
        missing=[x["run_id"] for x in ctx["cells"][len(results) :]],
        reruns=0,
        first_fault=failure,
    )
    try:
        report["analysis"] = summary(ctx, results)
    except Exception as exc:
        report["analysis_failure"] = type(exc).__name__
    driver13.store(root / "report.json", report)
    driver13.store(
        root / "matrix_seal.json",
        {p.name: digest(p) for p in sorted(root.iterdir()) if p.is_file()},
    )
    return report


def dispatch(module, name):
    return subprocess.run(
        [PYTHON, "-B", "-m", module, "--cell", name],
        pass_fds=island13.pass_fds(),
        stdin=subprocess.DEVNULL,
        check=False,
    ).returncode


def cli(stage, preflight, validate, spec, check, summary):
    parser = argparse.ArgumentParser()
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--launch", action="store_true")
    opts.add_argument("--inner", action="store_true")
    opts.add_argument("--cell")
    opts.add_argument("--inspect", type=Path, help="read-only review directory")
    args = parser.parse_args()
    try:
        ctx = locked(stage)
        preflight(ctx)
        if not (args.launch or args.inner or args.cell):
            if args.inspect:
                ctx["review"] = load(args.inspect / "review.json")
                validate(ctx, args.inspect)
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
        validate(ctx, external)
        version = review["integration_sha" if stage == "G3" else "execution_sha"]
        if args.launch:
            return _host(ctx, review, version)
        _inside(ctx)
        if args.cell:
            cell = next(c for c in ctx["cells"] if c["run_id"] == args.cell)
            inputs, lines, ref = spec(ctx, cell)
            return driver13.execute_cell(ctx, cell, inputs, lines, ref)
        root = Path(os.environ["RUA_R35B_OUTPUT_ROOT"])
        report = batch(ctx, lambda name: dispatch(ctx["module"], name), check, summary, root)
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
