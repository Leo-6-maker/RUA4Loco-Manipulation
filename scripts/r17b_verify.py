"""Validate R17B against the frozen runs. Never starts ROS or a simulator."""

import json
import sys
from pathlib import Path

from r7_common import git, lines, read, require, sha, write
from r7_exit import ownership
from r17b_review import BASE, OLD, ROOT, records, validate

FREEZE = "ed241fc950898361deec5a7e24f8ddddbf9c4237"
V = ROOT / "verified-check"


def checks():
    validate()
    require(
        (ROOT / "freeze.txt").read_text().strip() == FREEZE
        and not git(
            "diff",
            FREEZE,
            "--",
            "scripts/r17b_island.py",
            "scripts/r17b_physics.py",
            "scripts/r17b_review.py",
            "scripts/r17b_worker.py",
            "scripts/r17b_windows.py",
            "scripts/r17_mpc.py",
            "scripts/r17_preview.py",
            "src/rua/harness/handoff_window.py",
        ),
        "candidate drift",
    )
    require(
        not git(
            "diff",
            BASE,
            "--",
            "scripts/native",
            "scripts/r17_online.py",
            "scripts/r17_feed.py",
            "configs",
            "src/rua/evaluation",
            "scripts/r14_online.py",
            "scripts/r16*.py",
        ),
        "frozen logic",
    )
    slots = records(V / "trials.csv")
    require(
        len(slots) == 7
        and all(
            r["launch"] == r["dispatch"] == r["effect"] == "NOT_RUN"
            and r["remaining_budget"] == "0"
            for r in slots
        ),
        "scope",
    )
    require(
        all(not t["allowed_next"] and not t["retry_allowed"] for t in read(V / "results.json")),
        "veto",
    )
    cases = records(V / "window_timing.csv")
    for key in ("F", "WX"):
        source = read(ROOT / (key + "-check") / "manifest.json")
        require(
            source["version"] == FREEZE
            and all(sha(Path(p)) == h for p, h in source["inputs"].items()),
            "inputs",
        )
    for stage in ("dev", "check"):
        history = ROOT / ("WX-" + stage)
        events = lines(history / "events.jsonl")
        require(
            events[-1]["rc"] == 0 and any(r["event"] == "idle_control" for r in events),
            "private exit",
        )
        sample = read(history / "samples.json")
        policies = read(history / "policy.json")
        require(len(sample) == len(policies) == len(cases) == 9, "solver records")
        for row, p, s in zip(cases, policies, sample, strict=True):
            wire = p["plan_target_trajectories"]
            value = [
                wire["time_trajectory"],
                *[[x["value"] for x in wire[k]] for k in ("state_trajectory", "input_trajectory")],
            ]
            require(
                s["key"] == row["key"] and s["window"] == value and s["hash"] == row["hash"],
                "payload",
            )
        require(
            sample[-3]["armed"]
            and sample[-3]["dim"] == 7
            and sample[-2]["dim"] == 14
            and not sample[-1]["armed"],
            "old request",
        )
        probe = read(ROOT / ("F-" + stage) / "summary.json")
        require(
            probe["identical"]
            and probe["injected_exit"] == 11
            and len(probe["local_interlock_ns"]) == 1
            and probe["command_sends"] == 0,
            "supervision",
        )
    require(
        all(
            r["loaded"] == "True" and sha(ROOT / "WX-check" / r["path"]) == r["sha256"]
            for r in records(V / "cache.csv")
        ),
        "private binaries",
    )
    for row in records(V / "physics.csv"):
        g = row["slot"]
        old = lines(OLD / "studio" / g / "frames.jsonl")
        data = read(V / f"{g}_frames.json")
        require(
            len(old) == len(data) == int(row["frames"])
            and row["B_changed"] == "0"
            and row["B_linked"] == row["B_samples"],
            "recorded frames",
        )
        require(
            all(
                x["wall"] == y["wall"] and x["tcp"][:3] == y["tcp"] and y["task_D"] is None
                for x, y in zip(old, data, strict=True)
            ),
            "same trajectory",
        )
    require(read(V / "E003_intervals.json")["C"] == "FAILED", "historical effect")
    require(not ownership()["processes"], "simulation process")


def index():
    return {
        str(p.relative_to(ROOT)): sha(p)
        for p in sorted(ROOT.rglob("*"))
        if p.is_file() and p != ROOT / "seal.json"
    }


if __name__ == "__main__":
    checks()
    seal = ROOT / "seal.json"
    mode = sys.argv[1]
    if mode == "seal":
        require(not git("status", "--porcelain"), "uncommitted")
        write(seal, index())
    elif mode == "check":
        print("pre-seal checks passed")
        sys.exit(0)
    elif mode != "verify":
        raise ValueError(mode)
    require(index() == read(seal), "local evidence")
    print(
        json.dumps(dict(files=len(read(seal)), sha256=sha(seal), frozen=FREEZE, locks=ownership()))
    )
