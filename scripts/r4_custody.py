"""Read-only fingerprint of the historical worktree, its runs and the external installation."""

import csv
import hashlib
import json
import subprocess
import sys
from functools import cache
from pathlib import Path

from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, fingerprint

ROOT = Path(__file__).resolve().parents[1]
OLD = ROOT.parent / "rua-loco-mani"
WS = ROOT.parent / "wbc_mujoco_minimal"
OUT = ROOT / "outputs/E003-R4"
R3 = OLD / "outputs/E003-R3"
OFF = R3 / "offline/20261221T085632.944126Z_ef7ecde0"
R2 = OLD / "outputs/E003-R2/runs"
CACHE = Path.home() / ".cache"
BASE = "a274c48a26479177d9df2a04ccdd350f67084bbd"
IDS = ["df2b2b44", "c2e2adff", "fcd8496f"]


def read(p):
    return json.loads(p.read_text())


def need(test, detail):
    if not test:
        raise ValueError(str(detail))


@cache
def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=OLD)


@cache
def blob(rev, k):
    return hashlib.sha256(git("show", rev + ":" + k)).hexdigest()


def snapshot():
    win = Path((OUT / "windows-root.txt").read_text().strip())
    need((win / "MuJoCo.cmd").is_file() and (win / "local_mujoco").is_dir(), "launcher root")
    data = {}
    for tag, base in [
        ("src", WS / "src"),
        ("install", WS / "install"),
        ("launch", WS / "local_mujoco"),
        ("trace", CACHE / "rua-e003-r2"),
        ("pair", CACHE / "rua-e003-r3"),
        ("local", win / "local_mujoco"),
        ("r3", R3),
    ]:
        for p in base.rglob("*"):
            if p.is_file() and (
                tag != "local" or p.suffix in (".ps1", ".bat", ".cmd", ".py", ".vbs", ".sh", ".lnk")
            ):
                data[f"{tag}/{p.relative_to(base)}"] = sha(p)
    for p in [*win.glob("*.cmd"), *WS.glob("*.sh")]:
        data["launcher/" + p.name] = sha(p)
    for k in git("ls-files", "-z").decode().split("\0")[:-1]:
        data["tracked/" + k] = sha(OLD / k)
    return data


def audit():
    need(
        git("rev-parse", "HEAD").decode().strip() == BASE
        and git("status", "-sb").decode().strip() == "## research/e003-r3-handoff",
        "R3 status",
    )
    for rev in ("867887b", "6f41d5c", "aabb628", "b26ad55", "54cf9a5", "b41890e", "a6f25ae"):
        git("merge-base", "--is-ancestor", rev, BASE)
    pins = read(ROOT / "configs/experiments/E003-R4.json")
    for path, h in pins["files"].items():
        need(sha(R3 / path) == h, path)
    need(sha(OUT / "plan.md") == pins["plan"], "plan")
    ledger = R3 / "audit/history.json"
    files = {
        str(p.relative_to(OLD)): sha(p)
        for name in ["E003", "E003-R1", "E003-R2", "E003-S1"]
        for p in (OLD / "outputs" / name).rglob("*")
        if p.is_file()
    }
    need(files == read(ledger), "R3 historical inventory")
    checked = git("status", "--porcelain")
    need(not checked, "dirty")
    # Execute only the archived read-only ledger verifier, bypassing its write-capable CLI.
    checks = subprocess.check_output(
        [
            sys.executable,
            "-B",
            "-c",
            "import sys;sys.path.insert(0,'scripts');sys.path.insert(0,'src');from audit_r3_hashes import verify;c=verify();print(len(c),sum(c.values()))",
        ],
        cwd=OLD,
        text=True,
    ).split()
    need(checks == ["968", "968"], checks)
    model = fingerprint(WS / SCENE)
    meta = read(OFF / "meta.json")
    need(meta["model"] == model and not meta["git_dirty"], "R3-B model")
    revisions = {}

    def verify_code(m):
        rev = m["git_commit"]
        need(not m["git_dirty"], rev)
        for k, h in m["code"].items():
            need(blob(rev, k) == h, (rev, k))
        revisions[rev] = m["code"]

    verify_code(meta)
    rows = list(csv.DictReader((ROOT / "reports/E003_R3.csv").read_text().splitlines()))
    runs = {p.name[-8:]: p for p in (R3 / "runs").iterdir()}
    rows = [x for x in rows if x["manifest"]]
    need(set(runs) == {x["id"] for x in rows}, "R3 slots")
    native = read(R3 / "verify/20261221T090000.169218Z_79b119bc/native.json")
    for x in rows:
        p = runs[x["id"]]
        gate = native[p.name]["gate"]
        need(
            gate == x["proof"]
            or (x["id"] == "fa8d7a2a" and not x["proof"] and x["result"] == "TECHNICAL_ERROR"),
            p.name,
        )
        for f, h in [
            (p / "manifest.json", x["manifest"]),
            (p / "hashes.json", x["hashes"]),
            (R3 / "gates" / (p.name + ".json"), gate),
        ]:
            need(sha(f) == h, f)
    trace = CACHE / "rua-e003-r2"
    pair = CACHE / "rua-e003-r3/pair1"
    for id in IDS:
        (runs[id],) = R2.glob("*" + id)
    for id, p in runs.items():
        for f, h in read(p / "hashes.json").items():
            need(sha(p / f) == h, f)
        m = read(p / "manifest.json")
        verify_code(m)
        need(m["model"] == model and m["trace_build"] == read(trace / "build.json"), id)
        for f, h in m["inputs"].items():
            need(sha(WS / f) == h, f)
        if "pair" in m:
            need(
                m["pair"] == read(pair / "build.json")
                and sha(pair / "build.json") == m["r3"]["build_sha256"],
                id,
            )
            need(
                sha(pair.parent / "build_local.py") == m["pair"]["probe"]
                and sha(WS / "build/mujoco/bin/rl_sim_mujoco") == m["native_build"]["baseline"],
                id,
            )
        for key, d in [("pair", pair), ("trace_build", trace)]:
            if key in m:
                for folder, items in [(WS, m[key]["inputs"]), (d, m[key]["products"])]:
                    for f, h in items.items():
                        need(sha(folder / f) == h, f)
    data = snapshot()
    data.update(files)
    return dict(
        verified_ledger=int(checks[0]),
        historical=len(files),
        r3_runs=len(rows),
        model=model,
        code=revisions,
        files=data,
        baseline=BASE,
        branch=git("status", "-sb").decode().strip(),
    )


if __name__ == "__main__":
    d = run_dir(OUT, "custody")
    print(d, flush=True)
    write_json(d / "meta.json", revision())
    try:
        a = audit()
        write_json(d / "inventory.json", a)
        if len(sys.argv) > 1:
            before = read(OUT / "custody" / sys.argv[1] / "inventory.json")
            need(
                before == a,
                [
                    k
                    for k in before["files"].keys() | a["files"].keys()
                    if before["files"].get(k) != a["files"].get(k)
                ]
                or "metadata",
            )
        print(
            a["verified_ledger"],
            a["historical"],
            a["r3_runs"],
            len(a["files"]),
            sha(d / "inventory.json"),
        )
    except Exception as e:
        write_json(d / "error.json", repr(e))
        raise
