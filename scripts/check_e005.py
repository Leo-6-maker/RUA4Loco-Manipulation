"""Independent evidence and pairing checks. Never start a simulator or edit a run."""

import csv
import hashlib
import json
import sys
from math import dist, isclose
from pathlib import Path

from rua.evaluation.record import run_dir, write_json
from rua.studio.archive import replay
from rua.studio.session import DIGEST

ROOT = Path("outputs/E005")


def need(condition, context):
    if not condition:
        raise ValueError(context)


def read(p):
    return json.loads(p.read_text())


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def lines(p):
    return [json.loads(line) for line in p.read_text().splitlines()]


def pilot_row(row, events, last):
    return dict(
        seed=row["seed"],
        fault=row["case"],
        arm=row["arm"],
        physical=int(row["task_success"]),
        reported=int(row["reported"]),
        false_success=int(row["false_success"]),
        stop=int(row["safety_stop"]),
        calls=row["calls"],
        retries=row["retries"],
        sim_s=round(row["duration"], 5),
        terminal_error_mm=round(row["terminal_error_mm"], 5),
        terminal_tcp_z_mm=round(1000 * last["ee"][2], 3),
        failures="|".join(row["failures"]),
        end_skill=[e["data"]["skill_name"] for e in events if e["kind"] == "request"][-1],
        terminal_code=row["terminal"],
    )


def check(d):
    seal = read(d / "seal.json")
    meta = read(d / "schedule.json")
    need(not meta["git_dirty"] and meta["config"] == read(Path("configs/experiments/E005.json")), d)
    for name, h in seal["files"].items():
        need(sha(d / name) == h, name)
    rows = lines(d / "results.jsonl")
    keys = [(r["seed"], r["case"], r["arm"]) for r in rows]
    need(
        list(map(list, keys)) == meta["slots"] and len(set(keys)) == len(rows) == len(seal["runs"]),
        d,
    )
    initial = {}
    expected = {}
    if meta["group"] == "development":
        with open("outputs/E002B/source/pilot/all_episodes.csv") as f:
            expected = {(int(a["seed"]), a["fault"], a["arm"]): a for a in csv.DictReader(f)}
    matched = frames_count = 0
    errors = []
    for key, r in zip(keys, rows, strict=True):
        folder = d / "runs" / r["run"]
        ledger = folder / "sha256.json"
        need(sha(ledger) == seal["runs"][folder.name], ledger)
        for path, h in read(ledger).items():
            need(sha(folder / path) == h, (folder, path))
        if r["status"] != "complete":
            errors.append(r["run"])
            continue
        m = read(folder / "manifest.json")
        need(
            m["model"] == DIGEST
            and m["git_commit"] == meta["git_commit"]
            and not m["git_dirty"]
            and (m["seed"], m["fault"], m["arm"]) == key,
            key,
        )
        frames = replay(str(folder), "skills")
        samples = lines(folder / "truth.jsonl")
        events = lines(folder / "events.jsonl")
        fired = read(folder / "injections.json")
        need(len({e["index"] for e in fired}) == r["triggered"], key)
        state = (m["initial"], m["initial_ctrl"], frames[0]["q"])
        need(initial.setdefault(r["seed"], state) == state, key)
        need(
            len(frames) == len(samples) + 1
            and frames[-1]["metrics"] == read(folder / "metrics.json"),
            key,
        )
        need(all(r[k] == v for k, v in frames[-1]["metrics"].items()), key)
        for i, (frame, s) in enumerate(zip(frames[1:], samples, strict=True), 1):
            need(
                frame["q"][9:12] == s["xyz"]
                and isclose(frame["t"], i * 0.02, abs_tol=1e-8)
                and abs(s["t"] - i * 0.02) < 1e-8
                and len(frame["q"]) == 16
                and bool(frame["contacts"]) == s["pad"],
                key,
            )
        frames_count += len(frames)
        ok = (
            len(samples) >= 25
            and not r["safety_stop"]
            and all(
                dist(s["xyz"], (0.94, 0.14, 0.23)) < 0.015
                and sum(v * v for v in s["velocity"]) < 0.0001
                and s["table"]
                and not s["pad"]
                for s in samples[-25:]
            )
        )
        need(ok == r["task_success"] and r["false_success"] == (r["reported"] and not ok), key)
        need(
            r["calls"] == sum(e["kind"] == "request" for e in events) <= 24
            and r["retries"] <= 2
            and r["duration"] <= 45 + 1e-9
            and r["replans"] == 0,
            key,
        )
        results = [e["data"] for e in events if e["kind"] == "result"]
        need(len(results) == r["calls"] and all(v["duration_s"] <= 4 + 1e-9 for v in results), key)
        need(not any(v["failure_code"] == "safety_stop" for v in results[:-1]), key)
        if key in expected:
            actual = pilot_row(r, events, frames[-1])
            need(
                {k: str(v) for k, v in actual.items()} == expected[key],
                (key, actual, expected[key]),
            )
            matched += 1
    need(sorted(errors) == sorted(seal["errors"]) and matched == len(expected), errors)
    return dict(
        group=meta["group"],
        run=d.name,
        seed_count=len(initial),
        n=len(rows),
        errors=errors,
        frames=frames_count,
        pilot_matched=matched,
        seal=sha(d / "seal.json"),
        commit=meta["git_commit"],
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "audit")
    print(out, flush=True)
    for run in sys.argv[1:]:
        try:
            result = check(ROOT / run)
            write_json(out / (run + ".json"), result)
            print(result, flush=True)
        except Exception as exc:
            write_json(out / (run + ".error.json"), str(exc))
            raise
