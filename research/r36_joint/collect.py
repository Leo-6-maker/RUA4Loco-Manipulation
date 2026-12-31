"""Run on clean E after push CI. Stage offline evidence outside the repository."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from research.r35b.b2.intake import digest, require
from research.r36b.allocation import ROOT
from scripts import r36_j1_gate as gate

from . import host, island, proof

TEST = "tests/r36_joint/"
SDK = "research/r36_joint/sdk.py"
SCRIPTS = {
    "sync.log": "uv sync --locked",
    "ruff.log": "uv run --locked ruff check .",
    "format.log": "uv run --locked ruff format --check .",
    "ledger.log": "python -I -B scripts/check_r34_ledgers.py",
    "negative.log": "python -B -m pytest -q -rs tests/r36_joint tests/r36b/g1",
    "all.log": "uv run --locked pytest -q -rs",
    "headless.log": "uv run --locked python scripts/check_mujoco.py",
    "e001.log": "uv run --locked python scripts/run_eval.py --config configs/experiments/E001.yaml",
    "allocation.log": "python -B -m research.r36b.allocation",
    "fx.json": "python -B -m research.r36_joint.fx",
    "stress.json": "python -B -m research.r36_joint.stress",
    "terminals.csv": "python -I -B tests/r36b/g1/emit_cases.py",
    "history.json": "python -B " + TEST + "history_night.py",
    "prefixes.json": "python -B " + TEST + "history_prefix.py",
    "matrix.json": "python -B -m research.r36_joint.recount",
    "island.json": "python -B " + TEST + "isolation_night.py",
    "sdk.json": "python -B " + SDK,
    "portable.json": "python -B " + SDK + " --portable-cpu",
}
A_COMMAND = "python -B -m pytest -q -rs -p no:cacheprovider tests/r36a/g1"


def clean():
    require(not gate._text("status", "--porcelain", "--untracked-files=all"), "dirty E")
    return gate._text("rev-parse", "HEAD")


def collect(e, folder):
    require(ROOT == Path.cwd() and e == clean() and not island.old._occupied(), "not isolated E")
    gate._remote(host.MAIN, e)
    ci = host.ci_set(e)
    files = dict(execution_sha=e, lock=host.verify(), host=host.capacity(), ci=ci, results={})
    folder.mkdir(mode=0o700, parents=True)

    def run(name, cmd, where=ROOT):
        require(not island.old._occupied(), "other experiment")
        print("begin", name, flush=True)
        args = shlex.split(cmd)
        env = dict(
            os.environ,
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
            PYTHONDONTWRITEBYTECODE="1",
            PYTHONNOUSERSITE="1",
            RUA_B4_PREFIX_B3=str(host.HOME / "r35b/b3-ce7f2a28-run"),
        )
        for key in (
            "PYTHONPATH",
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "PYTHONOPTIMIZE",
            "OPENBLAS_CORETYPE",
        ):
            env.pop(key, None)
        if args[0] == "python":
            args[0] = sys.executable
        if name in {"history.json", "prefixes.json", "island.json", "a.log"}:
            env["PYTHONPATH"] = ".:src"
        # The SDK-only tool owns its own flock. Never double-wrap it.
        if name not in {"sdk.json", "portable.json"}:
            args = ["flock", "-w", "300", str(island.old.LOCK), *args]
        start = time.monotonic_ns()
        with (folder / name).open("xb") as out, (folder / (name + ".stderr")).open("xb") as err:
            run = subprocess.run(
                args,
                cwd=where,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                check=False,
                timeout=900,
            )
        result = dict(
            command=cmd,
            exit=run.returncode,
            sha256=digest(folder / name),
            elapsed_ms=(time.monotonic_ns() - start) / 1e6,
            stderr_sha256=digest(folder / (name + ".stderr")),
        )
        if name == "a.log":
            result.update(working_tree="git archive " + gate.A)
        files["results"][name] = result
        print(name, json.dumps(result, sort_keys=True), flush=True)
        run.check_returncode()

    with tempfile.TemporaryDirectory(prefix="A-source-") as tmp:
        subprocess.run(["tar", "-x", "-C", tmp], input=gate._git("archive", gate.A), check=True)
        run("a.log", A_COMMAND, Path(tmp))
    for name, cmd in SCRIPTS.items():
        run(name, cmd)
    require(clean() == e and host.verify() == files["lock"], "E drift")
    with (folder / "jobs.json").open("xb") as f:
        f.write(proof.encode(files))


def main():
    cli = argparse.ArgumentParser(allow_abbrev=False)
    actions = cli.add_mutually_exclusive_group(required=True)
    actions.add_argument("--collect", action="store_true")
    actions.add_argument("--bind", type=Path, metavar="REVIEWER_JSON")
    args = cli.parse_args()
    os.umask(0o077)
    e = clean()
    folder = proof.raw_dir(e)
    if args.collect:
        collect(e, folder)
        return
    require(gate._text("branch", "--show-current") == gate.BRANCH and host.verify(), "wrong E")
    data = args.bind.read_bytes()
    file = folder / "independent.json"
    if not file.exists():
        with file.open("xb") as f:
            f.write(data)
    require(file.read_bytes() == data, "independent input changed")
    docs = proof.reconstruct(e)
    require(clean() == e, "not a clean E")
    acceptance = ROOT / gate.PREFIX
    acceptance.mkdir()
    for group, raw in docs.items():
        with (acceptance / (group + ".json")).open("xb") as f:
            f.write(raw)
    print(docs["binding"].decode())


if __name__ == "__main__":
    main()
