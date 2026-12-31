"""Exact-E offline exercises. Their files are immutable inputs to the ten-file review."""

import os
import re
import subprocess
import sys
import time

from research.r36_joint import host

from . import deadline, lock
from .design import BRANCH, STATE
from .records import ROOT, check, data, digest, save, sha

PY = ".venv/bin/python"
REGRESSIONS = {
    "sync": "uv sync --locked",
    "lint": "uv run --locked ruff check .",
    "format": "uv run --locked ruff format --check .",
    "r34": "uv run --locked python -I -B scripts/check_r34_ledgers.py",
    "plan": "python3 -I -B scripts/check_r37_plan.py",
    "oldscore": "python3 -S -B -m research.r36_j1_results.recount",
    "tests": "uv run --locked pytest -q -rs",
    "generic": "uv run --locked python scripts/check_mujoco.py",
    "e001": "uv run --locked python scripts/run_eval.py --config configs/experiments/E001.yaml",
    "recovery": "uv run --locked python scripts/run_demo.py --backend mock --task mobile_pick --fault first_grasp_failure --seed 42",
    "abort": "uv run --locked python scripts/run_demo.py --backend mock --task mobile_pick --fault safety_stop --seed 42",
}
REVIEW = {
    "auditor": f"{PY} -I -B research/r37/review/prefix_audit.py --compare",
    "challenges": f"{PY} -I -B research/r37/review/prefix_challenges.py",
    "baseline": f"{PY} -B -m research.r37.baseline original.json",
    "prefix": f"{PY} -B -m research.r37.prefix visible --only 1 10 13 19 22 --rules original limit stall budget",
    "blind": f"{PY} -B -m research.r37.history historical.json",
    "sdk": f"{PY} -B research/r37/sdk.py",
}


def folder(stage, e):
    check(stage in ("D", "V") and re.fullmatch("[0-9a-f]{40}", e), "wrong evidence root")
    return STATE / f"acceptance-{stage}-{e}"


def command_set(stage):
    return {
        **REGRESSIONS,
        **REVIEW,
        "host": f"{PY} -B -m research.r37.host_test {stage} host.json --locked",
    }


def local_env():
    env = dict(
        os.environ,
        RAW=str(host.OUTPUT),
        SPENT=str(host.island.SPENT),
        RUA_B4_PREFIX_B3=str(host.HOME / "r35b/b3-ce7f2a28-run"),
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        PYTHONDONTWRITEBYTECODE="1",
    )
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "PYTHONPATH"):
        env.pop(key, None)
    return env


def execute(directory, key, command):
    args = [
        str(directory / k)
        if k in {"original.json", "visible", "historical.json", "host.json"}
        else k
        for k in command.split()
    ]
    start = time.time()
    print("begin", key, flush=True)
    with (
        (directory / (key + ".log")).open("xb") as log,
        (directory / (key + ".err")).open("xb") as err,
    ):
        code = subprocess.run(
            args,
            cwd=ROOT,
            env=local_env(),
            stdout=log,
            stderr=err,
            stdin=subprocess.DEVNULL,
            timeout=1200,
            check=False,
        ).returncode
    finish = time.time()
    check(code == 0 and finish >= start, f"failed {key} ({code})")
    row = dict(
        command=command,
        started=deadline.utc(start),
        finished=deadline.utc(finish),
        stdout=sha(directory / (key + ".log")),
        stderr=sha(directory / (key + ".err")),
        exit_code=code,
    )
    save(directory / (key + ".json.receipt"), row)
    print("done", key, round(finish - start, 1), "s", flush=True)


def receipts(directory, stage):
    checks = {}
    for key, command in command_set(stage).items():
        item = data(directory / (key + ".json.receipt"))
        check(
            item["exit_code"] == 0
            and item["command"] == command
            and item["stdout"] == sha(directory / (key + ".log"))
            and item["stderr"] == sha(directory / (key + ".err")),
            "bad evidence for " + key,
        )
        checks[key] = item

    def output(k):
        return (directory / (k + ".log")).read_text()

    tests = output("tests")
    total = re.search(r"(\d+) passed", tests)
    omitted = re.search(r"(\d+) skipped", tests)
    check(
        total
        and "failed," not in tests
        and "ERROR collecting" not in tests
        and "404 records match" in output("r34")
        and "Verified 90 mock episodes" in output("e001")
        and "E0 mock" in output("recovery")
        and "E0 mock" in output("abort")
        and "All checks passed" in output("lint")
        and "already formatted" in output("format")
        and "P2A" in output("generic"),
        "regression not established",
    )
    skipped = [x for x in tests.splitlines() if x.startswith("SKIPPED")]
    check(all("/home/" not in x and "\\" not in x for x in skipped), "private skip detail")
    return dict(
        receipts=checks,
        passed=int(total[1]),
        skipped=int(omitted[1]) if omitted else 0,
        detail=skipped,
        r34=404,
        E001=90,
        headless=output("generic").splitlines()[0],
    )


def collect(stage):
    from .accept import predecessor

    e = lock.ref("rev-parse", "HEAD")
    lock.detached(e)
    ref = lock.verify(stage, predecessor(stage)[0])
    check(
        not (STATE / f"{stage}.spent").exists() and not (STATE / "STOP").exists(), "closed campaign"
    )
    directory = folder(stage, e)
    directory.mkdir(mode=0o700)
    save(
        directory / "manifest.json",
        dict(E=e, stage=stage, execution=digest(ref), ci=host.check_ci(e, BRANCH)),
    )
    for key, cmd in command_set(stage).items():
        execute(directory, key, cmd)
    lock.detached(e)
    tests = receipts(directory, stage)
    print(dict(E=e, total=tests["passed"], skips=tests["detail"]), flush=True)


if __name__ == "__main__":
    check(len(sys.argv) == 2 and sys.argv[1] in ("D", "V"), "stage required")
    collect(sys.argv[1])
