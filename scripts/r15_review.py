"""Reconcile the two closed ledgers offline, including inter-callback gaps across abort."""

import csv
import sys
from ast import literal_eval
from pathlib import Path

import numpy as np
from r7_common import git, lines, read, require, rows, sha, write
from r10_campaign import index
from r14_score import runpath
from r15_export import compare, record
from r15_watch import clock_cases
from review_sys0 import hand

from rua.evaluation.r2 import table

ROOT = Path("outputs/SYS0-R15")


def channels(slot):
    path = runpath(slot)
    events = lines(path / "ros.jsonl")
    log = lines(path / "caller.jsonl")
    trace = lines(path / "receiver.jsonl")
    macro = [
        x["mono_ns"] * 1e-9 for x in trace if x["kind"] == "call" and x["method"] == "exercise"
    ]
    end = next(x for x in log if x["kind"] in {"SUBMIT_INTENT", "DENY"})["mono_ns"] * 1e-9
    stop = next(t for t, k, v in events if k == "phase" and v in {"abort", "E_cancel"})
    errors = [v for t, k, v in events if k == "abort_cause"]
    ages = literal_eval(errors[0].split(": ", 1)[1]) if errors else {}
    sim = table(path, "sim2")
    h = hand(path)
    for key in ("ac", "bc", "ee", "arm", "odom", "obs", "policy"):
        times = np.array([t for t, k, v in events if k == key])
        i = int(times.searchsorted(end))
        require(0 < i < len(times), "bracketing callbacks")
        a, b = times[i - 1 : i + 1]
        native = sim[(sim[:, 1] > a) & (sim[:, 1] < b)]
        x = h[(h[:, 0] > a) & (h[:, 0] < b)]
        age = next(event for event in log if event["kind"] == "FINAL_CHECK")["reading"]["age"][key]
        yield dict(
            slot=slot.name,
            run=path.name,
            signal=key,
            callback_before=a,
            callback_after=b,
            callback_gap_ms=1000 * (b - a),
            crosses_end=bool(b >= stop),
            opportunity_age_ms=1000 * log[1]["reading"]["age"][key],
            final_age_ms=1000 * age,
            decision=end,
            macro=macro[0] if macro else "NA",
            stop=stop,
            error_age_ms=ages[key] * 1000 if ages else "NA",
            arm_rx=int(sum(native[:, 3] == 8)),
            arm_used=int(sum((native[:, 3] == 9) & (native[:, 4] == 1))),
            samples=len(x),
            support_all=bool(len(x) and np.all(x[:, 10] == 15)),
            sim_span_ms=1000 * (x[-1, 1] - x[0, 1]) if len(x) else "NA",
        )


def load(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def verify(root, *, before_seal=False):
    campaign = index(root)
    seal = root / "seal.json"
    if before_seal:
        require(not seal.exists(), "already sealed")
    else:
        require(campaign.pop("seal.json") and campaign == read(seal), "campaign integrity")
    contract = read(root / "contract.json")
    manifest = read(root / "manifest.json")
    require(
        all(sha(Path(p)) == digest for p, digest in contract["score"].items()), "scoring sources"
    )
    require(
        sha(root / "contract.json") == manifest["contract"]
        and sha(Path("docs/protocols/SYS0_R15.md")) == manifest["protocol"],
        "registration",
    )
    close = read(root / "closed.json")
    records = load(root / "trials.csv")
    require([r["slot"] for r in records] == manifest["slots"], "ledger")
    group = {}
    effects = []
    history = []
    timeline = []
    for row in records:
        key = row["slot"]
        slot = root / key
        if row["attempts"] == "0":
            require(key in close["slots_closed"] and not slot.exists(), "unused")
            continue
        require(sha(root / (key + ".seal")) == close["executed"][key], "closed identity")
        require((root / "results" / key / "recovery.json").is_file(), "missing replay")
        data = record(slot, root / "results", history, [], effects)
        require(all(row[k] == str(v) for k, v in data.items()), "trial drift " + key)
        timeline.extend(channels(slot))
        group[key] = data
    require(close["stop"] == read(root / next(reversed(group)) / "verdict.json"), "stop")
    for row in load(root / "pairs.csv"):
        d = compare(root, row["pair"], group)
        require(all(row[k] == str(v) for k, v in d.items()), "pair drift")
    for file, expected in (
        ("callback_intervals", timeline),
        ("effects", effects),
        ("watchdog_matrix", list(clock_cases())),
    ):
        if expected:
            require(
                load(root / (file + ".csv"))
                == [{k: "" if v is None else str(v) for k, v in r.items()} for r in expected],
                file,
            )
    require(
        lines(root / "refresh_events.jsonl")
        == sorted(history, key=lambda r: (r["episode"], r.get("mono", r.get("mono_ns", 0) * 1e-9))),
        "event drift",
    )
    print(
        root.name,
        len(campaign),
        "files",
        len(group),
        "starts",
        len(effects),
        "physical windows",
        "checked" if before_seal else sha(seal),
    )


def main(action):
    require(action in ("intervals", "seal", "verify"), "action")
    first, second = [ROOT / name for name in ("g01", "g02")]
    a, b = [read(root / "manifest.json") for root in (first, second)]
    require(
        a["revision"] == b["initial_version"]
        and git("diff", "--name-only", a["revision"], b["revision"]) == "scripts/r15_second.py"
        and all(
            a[k] == b[k]
            for k in (
                "base",
                "protocol",
                "contract",
                "plan",
                "binary",
                "entry",
                "startup",
                "listener",
            )
        ),
        "frozen",
    )
    for root in (first, second):
        if action == "intervals":
            rows(
                root / "callback_intervals.csv",
                (
                    row
                    for r in load(root / "trials.csv")
                    if r["attempts"] == "1"
                    for row in channels(root / r["slot"])
                ),
            )
        elif action == "seal":
            verify(root, before_seal=True)
            write(root / "seal.json", index(root))
        else:
            verify(root)


if __name__ == "__main__":
    main(sys.argv[1])
