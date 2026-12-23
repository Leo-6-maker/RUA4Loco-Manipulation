"""Join outcomes by sealed attempt. No graph, no retry, no inferred scores."""

import ast
import csv
import sys
from pathlib import Path

import numpy as np
from r7_common import lines, read, require, rows, sha, write
from r10_campaign import index
from r14_score import runpath, startup
from review_sys0 import hand

from rua.evaluation.r2 import table

ROOT = Path("outputs/SYS0-R14")


def records(root):
    meta = read(root / "registration.json")
    blocked = False
    with (root / "results/trials.csv").open() as file:
        results = {r["slot"]: r for r in csv.DictReader(file)}
    for name in meta["slots"]:
        slot = root / name
        record = dict(
            version=meta["version"],
            revision=meta["revision"],
            slot=name,
            stage="development" if name == "D0" else "confirmation",
        )
        if blocked:
            require(not slot.exists() and results[name]["attempts"] == "0", "post-stop execution")
            yield dict(**record, status="NOT_ADMITTED", attempts=0)
            continue
        require(index(slot) == read(root / (name + ".seal")), name)
        path = runpath(slot)
        v = read(slot / "verdict.json")
        require(
            v["run"] == path.name and read(slot / "admission.json")["revision"] == meta["revision"],
            "slot",
        )
        events = lines(path / "ros.jsonl")
        clicks = [v for _, k, v in events if k == "published"]
        journal = lines(path / "startup.jsonl")
        control = table(path, "sim2")
        key = control[(control[:, 3] == 3) & (control[:, 4] > 0)]
        require([27 + int(k) for k in clicks] == list(key[:, 4]), "real reads")
        result = results[name]
        require(result["run"] == path.name, "index")
        closure = read(root / "results" / name / "exit.json")
        require(
            closure["stable"] and closure["codegen"] and not closure["after"]["processes"],
            "provenance",
        )
        startup_data = startup(path, events) if "1" in clicks else {}
        checks = [x for x in journal if x["event"] == "CHECK"]
        last = checks[-1]
        age = (last["mono"] - last["facts"]["times"][4]) * 1000
        valid = last["facts"]["times"][4] > next(
            x["receipt"] for x in journal if x["event"] == "DONE"
        )
        caller = lines(path / "caller.jsonl") if (path / "caller.jsonl").exists() else []
        receiver = lines(path / "receiver.jsonl")
        received = [
            e
            for e in receiver
            if e["kind"] == "call" and e["method"] == "exercise" and e["stage"] == "fingers"
        ]
        decisions = [e["kind"] for e in caller if e["kind"] in ("DENY", "SUBMIT_INTENT")]
        fingers = hand(path)
        chain = read(path / "metrics.json")["chain"]
        require(
            not v["qualified"]
            or all(closure["clean"].values())
            and closure["probe"] == 0
            and chain["class"] == "PASS"
            and chain["late_apply"] == 0
            and clicks == list("01352"),
            "invalid pass",
        )
        blocked = not v["qualified"]
        row = dict(
            **record,
            attempts=1,
            run=path.name,
            status=result["status"],
            qualification=v["qualified"],
            original_failure=result["first_failure"],
            sim_s=result["sim_s"],
            frames=len(fingers),
            keys="-".join(clicks),
            key0=int(key[0, 86]),
            last_arm_ms=age,
            post_event_arm=valid,
            RL_published=clicks.count("1"),
            RL_read=int(sum(key[:, 4] == 28)),
            RL_cycle=startup_data.get("cycle", "NA"),
            RL_active_cycle=startup_data.get("active_cycle", "NA"),
            receipt_to_issue_ms=startup_data.get("dispatch_ms", "NA"),
            before_home_inferences=startup_data.get("inferences_before_home", "NA"),
            modes="/".join(v for _, k, v in events if k == "mode"),
            macro_opportunity=sum(e["kind"] == "OPPORTUNITY" for e in caller),
            macro_decision=" ".join(decisions) or "NA",
            macro_received=len(received),
            hand_sent=sum(k == "hand_sent" for _, k, _ in events),
            hand_acked=int(sum(fingers[:, 3] == 1)),
            last_applied=int(fingers[-1, 4]),
            hold=result["hold"],
            hold_ack_ms=chain.get("ms", {}).get("ack", "NA"),
            late_applications=chain.get("late_apply", "NA"),
            clean_leaves=sum(closure["clean"].values()),
            probe_rc=closure["probe"],
        )
        if result["first_failure"].startswith("Stale feedback: "):
            ages = ast.literal_eval(result["first_failure"].split(": ", 1)[1])
            row["stale_ee_ms"] = ages["ee"] * 1000
        yield row


def estimated_progress(root, trial):
    """Offline only. Reconstruct the two-pass path only if both full redraws are present."""
    path = runpath(root / trial["slot"])
    data = (path / "sim.log").read_bytes().split(b"\x1b[0m Getting up completed", 1)
    if (
        len(data) != 2
        or data[0].count(b"\r") != 602
        or data[0].count(b"% - Pre Getting up") != 200
        or data[0].count(b"% - Getting up") != 400
    ):
        return {}
    f = np.float32
    start = trial["key0"] + 201
    progress = f(0)
    result = {}
    for cycle in range(start, start + 401):
        progress = min(f(1), progress + f(1 / 400))
        result[str(cycle)] = f"{progress:.9f}"
    require(result[str(start + 399)] == "0.999999166" and progress == 1, "rounding")
    return result


def summary(dest):
    roots = sorted(p.parent for p in ROOT.glob("c*/registration.json"))
    trials = []
    for p in roots:
        trials.extend(records(p))
    progress = {
        trial["run"]: estimated_progress(p, trial)
        for p in roots
        for trial in trials
        if trial["attempts"] and trial["version"] == read(p / "registration.json")["version"]
    }
    joins = {}
    for name in ("dispatch", "startup_events"):
        seq = []
        for p in roots:
            with (p / "results" / (name + ".csv")).open() as f:
                for r in csv.DictReader(f):
                    if r.get("evidence") == "DERIVED":
                        r["progress"] = progress[r["run"]].get(r["cycle"], "UNKNOWN")
                    seq.append(dict(batch=p.name, **r))
        joins[name] = seq
    dest.mkdir()
    rows(dest / "trials.csv", trials)
    for k, v in joins.items():
        rows(dest / (k + ".csv"), v)
    actual = [x for x in trials if x["attempts"]]
    stats = dict(
        native=len(actual),
        frames=sum(int(r["frames"]) for r in actual),
        report_inputs={p.name: sha(p / "registration.json") for p in roots},
    )
    write(dest / "counts.json", stats)
    print(stats)


def check():
    data = index(ROOT)
    require(data.pop("seal.json") and data == read(ROOT / "seal.json"), "campaign seal")
    for p in ROOT.glob("c*/registration.json"):
        print(p.parent.name, [(r["slot"], r["status"]) for r in records(p.parent)])
    print("verified", len(data), sha(ROOT / "seal.json"))


if __name__ == "__main__":
    if len(sys.argv) == 3:
        require(sys.argv[2] == "R14.2", "unknown archive")
        ROOT = Path("outputs/SYS0-R14.2")
    if sys.argv[1] == "verify":
        check()
    else:
        summary(ROOT / sys.argv[1])
