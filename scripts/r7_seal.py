"""Local-only bundle for closed R7 g01. No launch, slot reuse, repair or online retry."""

import csv
from pathlib import Path
from shutil import copyfile

from r7_audit import identity, sealed
from r7_common import R6, ROOT, SCOPE, finish, git, read, require, sha, stage_dir, write
from r7_exit import ownership
from run_r7 import check_archive, check_files, state

REPORT = Path("reports/SYS0_R7")


def table(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def consistency(d):
    indexed = {}
    for stage, p in d.items():
        for f in p.glob("*.csv"):
            if (REPORT / f.name).exists():
                require(sha(f) == sha(REPORT / f.name), f.name)
                indexed[f.name] = stage
    require(len(indexed) == len(list(REPORT.glob("*.csv"))), "unregistered summary")
    meta = read(REPORT / "capabilities.json")
    require(meta["new_starts"] == 0 and meta["availability"] == "OFFLINE_ONLY", "authority")
    require(
        len(table(REPORT / "trials.csv")) == 20
        and not any(
            int(x["claimed"]) or int(x["native_starts"]) for x in table(REPORT / "trials.csv")
        ),
        "trial table",
    )
    for r in table(REPORT / "historical_sequences.csv"):
        require(
            r["episode_success"] == "True" and r["research_sequence"] == "UNASSESSABLE", "censoring"
        )
    require(len(table(REPORT / "paired_verdicts.csv")) == 9, "nested comparisons")
    require(len(table(REPORT / "faults.csv")) == 54, "challenge count")
    require(len(table(REPORT / "station_relative.csv")) == 50, "sweep count")
    require(len(table(REPORT / "replay.csv")) == 22, "replay count")
    require(
        all(
            r["same_S"] == r["same_T"] == "True" and r["can_dispatch"] == "False"
            for r in table(REPORT / "header.csv")
        ),
        "header",
    )
    return indexed


def check():
    stages = state()
    require("Z0" not in stages, "already closed")
    inputs, _ = sealed()
    require(len(inputs) == 1935, "R6 identity")
    current = identity(next((R6 / "runs").glob("*9b4a5c2a")))
    prior = read(stages["A0"] / "identity.json")
    for key, val in current.items():
        if key not in ("groups", "runs"):
            require(val == prior[key], key)
    require(
        not git(
            "diff",
            "--name-only",
            SCOPE["base"],
            "HEAD",
            "--",
            "scripts/native",
            "scripts/run_sys0.py",
            "configs/experiments/SYS0.json",
            "scripts/build_sys0.py",
            "src/rua/evaluation/r1_request.py",
        ),
        "frozen paths",
    )
    check_archive(stages["Studio"])
    return stages, consistency(stages)


def seal_records():
    """Protect the original plan's nested manifest like any other input."""
    require(not (ROOT / "SHA256SUMS.txt").exists(), "existing root manifest")
    records = []
    for p in sorted(ROOT.rglob("*")):
        require(not p.is_symlink(), f"link in campaign: {p}")
        if p.is_file():
            records.append(f"{sha(p)}  {p.relative_to(ROOT)}\n")
    return records


def close():
    stages, summaries = check()
    require(not git("status", "--porcelain"), "uncommitted work")
    health = ownership()
    require(not health["processes"] and health["released_after_check"] == 3, "resources")
    log = sorted(ROOT.glob("regression/*/regression.log"))[-1]
    require(log.read_text().rstrip().endswith("COMPLETE"), "regression")
    proof = read(stages["Studio"] / "catalogue/proof.json")
    win = ROOT / "windows"
    require(
        any(
            f"complete 22 27777 70 {proof['index']}" in p.read_text(encoding="utf-8-sig")
            for p in win.glob("test-*.log")
        ),
        "Windows evidence",
    )
    seal_records()  # Fail before recording Z0 if the existing tree is unsuitable.
    out = stage_dir("Z0")
    export = out / "evidence"
    export.mkdir()
    for name, stage in summaries.items():
        copyfile(stages[stage] / name, export / name)
    for stage, files in {
        "A0": ["identity.json", "registration.json"],
        "H01": ["event_chain.jsonl", "summary.json", "sample_truth.csv"],
        "X0audit": ["boundary.json", "timeline.json"],
        "Studio": ["catalogue/proof.json"],
        "W2": ["installation.json"],
        "W2geometry": ["interior_points.json"],
    }.items():
        for name in files:
            copyfile(stages[stage] / name, export / Path(name).name)
    for f in [
        REPORT / "R6_review.md",
        REPORT / "maintenance.md",
        REPORT / "capabilities.json",
        REPORT.with_suffix(".md"),
    ]:
        copyfile(f, export / f.name)
    paths = [*REPORT.iterdir(), REPORT.with_suffix(".md"), Path("docs/protocols/SYS0_R7.md")]
    write(
        out / "summary.json",
        dict(
            resources=health,
            native_starts=0,
            regression=str(log.relative_to(ROOT)),
            win=proof,
            summaries=summaries,
            files={str(p): sha(p) for p in paths if p.is_file()},
        ),
    )
    finish(
        "Z0",
        out,
        "CLOSED_OFFLINE",
        "只读交付已封存。X0 节点内部异常未解除，禁止启动或续发。余量 X0/Q0/V1/R1/W2 为 2/2/6/8/2。",
    )
    records = seal_records()
    with (ROOT / "SHA256SUMS.txt").open("x") as sink:
        sink.writelines(records)
    check_files()


if __name__ == "__main__":
    close()
