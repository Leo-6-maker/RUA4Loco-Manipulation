"""Verify the previous E005-R1 seal once, writing only in this worktree."""

import csv
import json
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

from check_e005 import lines, need, read, sha
from handoff_data import CFG, ROOT, csvout

from rua.evaluation.record import revision, run_dir, write_json


def main(out):
    source = Path("../rua-e005-r1")
    need(
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source)
        .decode()
        .startswith(CFG["secondary"]),
        "secondary revision",
    )
    need(
        not subprocess.check_output(["git", "status", "--porcelain"], cwd=source), "secondary dirty"
    )
    records = source / "outputs/E005-R1"
    check = read(next(records.glob("verification/*c0a97234/verified.json")))
    root = records / "confirmation" / check["run"]
    need(sha(root / "seal.json") == check["seal"], "batch seal")
    (out / "source.json").write_text(
        json.dumps(
            dict(
                git=CFG["secondary"],
                seal=check["seal"],
                audit=sha(source / "scripts/check_e005_r1.py"),
            )
        )
    )
    command = """import sys,json
from pathlib import Path
sys.path.insert(0,'scripts')
from check_e005_r1 import verify
print(json.dumps(verify(Path(sys.argv[1]),Path(sys.argv[2]))))"""
    data = json.loads(
        subprocess.check_output(
            [".venv/bin/python", "-B", "-c", command, str(root.resolve()), str(out.resolve())],
            cwd=source,
        )
    )
    need(data == check, "prior check")
    write_json(out / "verified.json", data)
    summary = next(records.glob("summary/*9ff9b9b8/confirmation.csv"))
    with summary.open() as stream:
        rows = list(csv.DictReader(stream))
    raw = lines(root / "results.jsonl")
    ledger = {r["run"]: r for r in raw}
    need(len(ledger) == len(rows) == len({r["run"] for r in rows}) == 1296, "grid")
    counts = defaultdict(Counter)
    pair = defaultdict(dict)
    stops = []
    repairs = []
    for item in rows:
        r = ledger[item["run"]]
        for k in (
            "arm",
            "seed",
            "case",
            "task_success",
            "reported",
            "false_success",
            "false_failure",
            "safety_stop",
            "timeline",
            "prefix",
            "prefix_state",
        ):
            need(str(r[k]) == item[k], k)
        arm = r["arm"]
        key = r["case"], r["seed"]
        pair[key][arm] = r
        c = counts[arm]
        c["n"] += 1
        for k in (
            "task_success",
            "reported",
            "false_success",
            "false_failure",
            "safety_stop",
            "terminal_started",
            "terminal_opportunity",
        ):
            c[k] += int(r[k])
        c["unknown"] += int("UNKNOWN" in (r["check"], r["second"]))
        c["events"] += r["injections"]
        c["planned"] += r["planned"]
        c["triggered"] += r["triggered"]
        c["exposed"] += int(bool(r["triggered"]))
        if r["safety_stop"]:
            stops.append(
                {
                    k: r[k]
                    for k in (
                        "arm",
                        "seed",
                        "case",
                        "stop_phase",
                        "stop_reason",
                        "cutoff_s",
                        "injections",
                    )
                }
            )
    need(len(pair) == 216 and all(len(v) == 6 for v in pair.values()), "pairs")
    outpairs = []
    for test in ["R1 R0", "A1 A0", "R2 R1", "A2 A1", "A2 R2"]:
        first, second = test.split()
        for case in ["all", *sorted({k[0] for k in pair})]:
            cells = Counter()
            for (scene, seed), arms in pair.items():
                if case not in ("all", scene):
                    continue
                a, b = arms[first], arms[second]
                cells[int(a["task_success"]), int(b["task_success"])] += 1
                if case == "all" and second[1] == "1" and a["terminal_started"]:
                    repairs.append(
                        dict(
                            policy=first,
                            case=scene,
                            seed=seed,
                            before=b["task_success"],
                            after=a["task_success"],
                            recheck=a["second"],
                        )
                    )
            outpairs.append(
                dict(
                    test=first + "-" + second,
                    case=case,
                    both=cells[1, 1],
                    neither=cells[0, 0],
                    first_only=cells[1, 0],
                    second_only=cells[0, 1],
                    net=cells[1, 0] - cells[0, 1],
                )
            )
    csvout(out / "pairs.csv", outpairs)
    csvout(out / "stops.csv", stops)
    csvout(out / "repairs.csv", repairs)
    csvout(out / "cells.csv", [dict(arm=a, **counts[a]) for a in sorted(counts)])
    print(
        "stops",
        Counter((x["case"], x["stop_phase"], tuple(x["stop_reason"])) for x in stops),
        Counter(sum(v["safety_stop"] for v in a.values()) for a in pair.values()),
    )
    print("samples", data["samples"], "repairs", len(repairs))
    print(
        "dev interruption",
        read(next(records.glob("verification/*1cdf6ae4/failed.json"))).split(":")[0],
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "pairs")
    print(out, flush=True)
    write_json(out / "registration.json", revision())
    main(out)
