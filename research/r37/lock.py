"""Content and live-module freeze. No launcher, no writes to other trees."""

import inspect
import os
import subprocess
import sys
from pathlib import Path
from types import CodeType

from research.r35b import island13 as old
from research.r36_joint import host
from research.r36_joint import lock as frozen
from research.r36b import policy, vision
from research.r36b.g1 import environment
from research.r36b.g1 import provider as common
from rua.backends import admission, system0

from . import choice, design, provider, runtime, terminal
from .deadline import END, EXIT, FREEZE, LAST, SESSION_SHA, T0
from .design import BRANCH, GRANT, PARENT, PLAN, STAGES, H, M, matrix, phase, request_for
from .records import REPORT, ROOT, check, data, digest, save, sha

ORIGIN = "https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git"
IMPORTS = (
    "docs/plans/R37_12H.md",
    "reports/audit_r37/CONDITIONAL.json",
    "reports/audit_r37/DEV8.csv",
    "reports/audit_r37/EVAL24.csv",
    "scripts/check_r37_plan.py",
    "tests/test_r37_plan.py",
)
DYNAMIC = (
    "research/r37/choice.py",
    "research/r37/provider.py",
    "research/r37/runtime.py",
    "research/r37/design.py",
    "research/r36b/g1/provider.py",
    "research/r36b/policy.py",
    "research/r36b/vision.py",
    "research/r34/policies34.py",
    "research/r34/common34.py",
    "src/rua/backends/system0.py",
    "src/rua/backends/admission.py",
    "src/rua/harness/mobile.py",
    "src/rua/harness/receipts.py",
)


def git(*args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args],
        cwd=ROOT,
        timeout=35,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"},
    )


def ref(*args):
    return git(*args).decode().strip()


def provenance():
    check(
        ref("remote", "get-url", "origin") == ref("remote", "get-url", "--push", "origin") == ORIGIN
        and ref("rev-parse", "refs/remotes/origin/main") == M
        and ref("show", "-s", "--format=%P", M) == PARENT
        and ref("merge-base", H, "HEAD") == H
        and ref("rev-parse", "--is-shallow-repository") == "false",
        "unapproved repository or parent",
    )
    for rel in IMPORTS:
        check((ROOT / rel).read_bytes() == git("show", M + ":" + rel), "changed plan import")
    changed = ref("diff", "--no-renames", "--name-only", H, "HEAD").splitlines()
    check(
        all(
            name.startswith(("research/r37/", "reports/r37/", "tests/r37/")) or name in IMPORTS
            for name in changed
        ),
        "changes outside scope",
    )
    import hashlib

    published = {}
    for line in (REPORT / "g0/M.sha256").read_text().splitlines():
        key, rel = line.split(maxsplit=1)
        check(hashlib.sha256(git("show", M + ":" + rel)).hexdigest() == key, "M stream")
        published[rel] = key
    check(set(published) == set(ref("diff", "--name-only", PARENT, M).splitlines()), "incomplete M")
    return published


def detached(e):
    check(
        ref("rev-parse", "HEAD") == e
        and not ref("status", "--porcelain", "--untracked-files=all")
        and ref("rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
        and ROOT == Path.cwd()
        and not sys.flags.optimize
        and sys.dont_write_bytecode
        and Path(sys.executable) == ROOT / ".venv/bin/python"
        and not any(
            k in os.environ
            for k in (
                "GIT_DIR",
                "GIT_INDEX_FILE",
                "GIT_WORK_TREE",
                "LD_PRELOAD",
                "ROS_MASTER_URI",
                "PYTHONPATH",
                "CHANNEL",
                "TOKEN",
            )
        ),
        "unclean or non-detached execution tree",
    )


def _compare_code(m):
    """H's helper expects bare functions. Also bind properties and the vision LRU."""
    path = ROOT / (m.__name__.replace(".", "/") + ".py")
    check(Path(m.__file__) == path, "imported elsewhere")
    code = compile(path.read_bytes(), str(path), "exec", dont_inherit=True)

    def compare(space, c):
        for part in c.co_consts:
            if not isinstance(part, CodeType) or part.co_name.startswith("<"):
                continue
            value = vars(space)[part.co_name]
            if inspect.isclass(value):
                check(value.__module__ == m.__name__, "foreign class")
                compare(value, part)
            else:
                fn = inspect.unwrap(value.fget if isinstance(value, property) else value)
                check(fn.__code__ == part and fn.__globals__ is vars(m), "unbound live function")

    compare(m, code)


def live():
    frozen._frozen()
    for m in (choice, provider, runtime, terminal, design, common):
        frozen._live(m)
    for m in (policy, vision):
        _compare_code(m)
    check(vision.DELAY == 3 and vision.N_FEEDS == 4260, "perception contract changed")
    for m in (system0, admission):
        frozen._live(m, ROOT / "src" / (m.__name__.replace(".", "/") + ".py"))
    check(
        runtime.WitnessSession.__bases__ == (system0.System0Session,)
        and runtime.Placement is provider.Placement
        and provider.Placement.__bases__ == (common.Common,)
        and provider.choice is choice
        and system0.before_write is admission.before_write,
        "substituted provider or writer",
    )


def environment_proof():
    live()
    refhost = data(ROOT / "reports/r36_joint/execution_lock.json")
    env = environment.snapshot()
    libraries = host.linked()
    check(
        sha(frozen.B_ENV) == frozen.ENVIRONMENT
        and data(frozen.B_ENV) == env == refhost["environment"]
        and old.validate_assets() == env["frozen"]
        and len(libraries) == 35
        and libraries == refhost["dependencies"],
        "numeric or frozen host drift",
    )
    return dict(
        runtime=digest(env["runtime"]),
        sources=digest(env["code"]),
        assets=digest(env["frozen"]),
        sdk=digest(env["sdk"]),
        codegen=digest(env["cache"]),
        libraries=digest(libraries),
        loaded=len(libraries),
        reference=frozen.ENVIRONMENT,
    )


def filename(stage):
    check(stage in STAGES, "invalid release")
    return REPORT / f"execution-{stage}.json"


def inventory(stage):
    target = filename(stage)
    files = {}
    for file in git("ls-files", "-z").decode().split("\0"):
        if not file or ROOT / file == target:
            continue
        p = ROOT / file
        check(p.is_file() and p.resolve() == p, "linked source")
        files[file] = sha(p)
    check(len(files) > 1500 and all(k in files for k in DYNAMIC), "incomplete checkout")
    return files


def release(stage, prior=None):
    spec = phase(stage)[0]
    check((prior is None) == (stage == "D"), "missing or unexpected G2")
    files = inventory(stage)
    matrices = {k: matrix(k) for k in STAGES}
    models = {}
    for c in matrices[stage]:
        req = request_for(c)
        models[c["run_id"]] = digest(provider.Placement(req, c["rule"]).identity())
    return dict(
        schema="r37.execution.1",
        stage=stage,
        M=M,
        H=H,
        branch=BRANCH,
        plan_sha256=PLAN,
        grant_sha256=GRANT,
        publication=provenance(),
        protocol=sha(REPORT / "ENDPOINTS.md"),
        candidate=sha(REPORT / "CANDIDATES.md"),
        session_sha256=SESSION_SHA,
        utc_epoch=dict(start=T0, no_new=LAST, exit=EXIT, freeze=FREEZE, end=END),
        command=f"OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 .venv/bin/python -u -B -m research.r37.launch {stage}",
        phase=spec,
        matrices={k: digest(v) for k, v in matrices.items()},
        identity=models,
        behavior=digest({f: files[f] for f in DYNAMIC}),
        cost_floor=75,
        stage_overhead_s=300,
        cell_limit_s=150,
        cutoff_margin_s=45,
        prior=prior,
        environment=environment_proof(),
        files=files,
    )


def verify(stage, prior=None):
    item = data(filename(stage))
    check(item == release(stage, prior), "execution lock drift")
    return item


def frozen_tree(stage, reference):
    """Usable inside the read-only island. No dependency on a writable Git checkout."""
    live()
    check(
        data(filename(stage)) == reference
        and all(
            (ROOT / f).resolve() == ROOT / f and sha(ROOT / f) == h
            for f, h in reference["files"].items()
        ),
        "execution sources changed",
    )
    check(environment_proof() == reference["environment"], "host or assets changed")
    check(digest(matrix(stage)) == reference["matrices"][stage], "allocation drift")


def publish(stage, prior=None):
    check(
        ref("branch", "--show-current") == BRANCH
        and not ref("diff", "--name-only")
        and not ref("ls-files", "-o", "--exclude-standard"),
        "stage all files on owned branch before freezing",
    )
    save(filename(stage), release(stage, prior))
