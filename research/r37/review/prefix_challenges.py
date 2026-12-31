"""Negative controls for the independent R37 J1 auditor, using in-memory copies only.

Run from a clean export with RAW set and prefix_audit.py next to this file.
These probes test the independent implementation. They do not qualify the R37
transport, terminal type, simulation runner, or any operational permissions.
"""

import argparse
import csv
import io
import json
import os
import runpy
from copy import deepcopy
from pathlib import Path


def reject(func, *args, why):
    try:
        func(*args)
    except ValueError as exc:
        if why not in str(exc):
            raise
        return str(exc)
    raise ValueError(f"unexpected acceptance of {why}")


def challenge_reports(code, repo, runs):
    """Rehash each mutated witness. Reject on its semantics, not a stale row digest."""
    root = repo / "reports/r37/screen"
    witnesses = json.loads((root / "witnesses.json").read_bytes())
    summary = code["csv_rows"]((root / "first.csv").read_bytes())
    item = next(
        r for r in witnesses if r["rule"] == "budget" and r["difference"] and r["arm"] == "01"
    )
    csv_item = next(
        r
        for r in summary
        if r["rule"] == "budget" and r["arm"] == "01" and r["order"] == str(item["order"])
    )
    base = next(
        r
        for r in witnesses
        if r["arm"] == "01" and r["rule"] == "original" and r["order"] == item["order"]
    )
    mutant = deepcopy(item)
    post = next(w for w in base["witnesses"] if w["tick"] > mutant["through"])

    class Blob(bytes):
        def read_bytes(self):
            return bytes(self)

    class Screen:
        def __truediv__(self, key):
            if key == "witnesses.json":
                return Blob(code["canonical"](witnesses))
            if key == "first.csv":
                data = io.StringIO()
                out = csv.DictWriter(data, fieldnames=list(summary[0]))
                out.writeheader()
                out.writerows(summary)
                return Blob(data.getvalue().encode())
            raise ValueError("unexpected screen input")

    class Snapshot:
        def __truediv__(self, key):
            return Screen() if key == "reports/r37/screen" else repo / key

    snapshot = Snapshot()
    code["compare"](snapshot, runs)

    def probe(why):
        csv_item["hash"] = code["fingerprint"](item)
        result = reject(code["compare"], snapshot, runs, why=why)
        item.clear()
        item.update(deepcopy(mutant))
        return result

    results = {}
    item["difference"]["alternative_outcome"] = True
    results["invented_alternate_success"] = probe("invalid departure or outcome")
    item["difference"]["new_op"] = 1
    results["unchanged_op_at_departure"] = probe("invalid departure or outcome")
    item["witnesses"][-1]["activity"][-1]["active"] -= 1
    results["advance_public_effect"] = probe("active ID clocks")
    item["witnesses"][-1]["now"]["consecutive"] += 1
    results["extend_stable_streak"] = probe("categorical witness")
    item["matched"] += 1
    results["include_departing_packet"] = probe("common prefix matched")
    item["witnesses"].append(post)
    results["attach_original_suffix"] = probe("zip()")
    return results


def challenge_legacy(code, j1, repo, runs):
    """No changes on disk. Only controls at the historical alarm boundary are probed."""
    check = code["check"]
    index = {
        e["path"]: e["sha256"]
        for e in code["csv_rows"](
            code["pinned"](repo / "reports/r36_joint/results/evidence/raw_index.csv", code["INDEX"])
        )
    }

    def raw(key):
        return code["pinned"](j1 / key, index[key])

    alarm_run = next(r for r in runs if r["protected_extra"] == 1)
    cell = json.loads(raw("assigned.json"))[alarm_run["order"] - 1]

    def load(name):
        return raw(cell["run_id"] + "/" + name)

    files = {name: load(name) for name in ["markers.csv", "states.bin", "ticks.bin"]}
    feed = list(code["FEED"].iter_unpack(load("feed.bin")))
    gate = json.loads(load("gate_evidence.json"))
    events = code["csv_rows"](load("events.csv"))
    saved = json.loads(load("record.json"))
    moves = deepcopy(alarm_run["moves"])
    end = code["completion"]
    args = (cell, feed, gate, events, saved, files.__getitem__, moves)
    check(end(*args) == alarm_run["terminal"], "terminal fixture")
    results = {}

    def probe(why):
        return reject(end, *args, why=why)

    for col, label in ((6, "foreign_active_id"), (5, "wrong_epoch")):
        changed = list(feed[-1])
        changed[col] += 1
        old, feed[-1] = feed[-1], tuple(changed)
        results[label] = probe("alarm and final state")
        feed[-1] = old
    events.append(events[-1].copy())
    results["duplicate_stop"] = probe("missing or duplicate alarm")
    events.pop()
    old = gate["observed"][-1][-1]
    gate["observed"][-1][-1] = saved["export_ns"] + 1
    results["alarm_observed_after_export"] = probe("event after export")
    gate["observed"][-1][-1] = old
    old = gate["session_id"]
    gate["session_id"] = "another-session"
    results["cross_session"] = probe("legacy binding")
    gate["session_id"] = old
    old = saved["online"]["status"]
    saved["online"]["status"] = "verified"
    results["claim_at_alarm"] = probe("safety clock or claim")
    saved["online"]["status"] = old
    last = max(saved["sent"].values(), key=lambda entry: entry["end_ns"])
    old = last["end_ns"]
    last["end_ns"] = int(events[-1]["mono_ns"]) + 1
    results["late_send"] = probe("safety clock or claim")
    last["end_ns"] = old
    gate["terminal_ns"] = gate["visibility_ns"][-1]
    results["backfill_legacy_termination"] = probe("expected historical unbound termination")
    gate["terminal_ns"] = None
    check(end(*args) == alarm_run["terminal"], "mutated baseline")

    def frames(rows):
        return list(code["project"](rows, cell["vision_seed"], saved["vision"]))

    original = frames(feed)
    swapped = [(*r[:36], 3 - r[36], 4 - r[37], *r[38:]) if not r[29] else r for r in feed]
    check(frames(swapped) == original, "raw contact data reached the observation")
    altered = feed.copy()
    x = list(altered[10])
    x[30] += 0.001
    altered[10] = tuple(x)
    results["changed_pose_reaches_camera"] = reject(frames, altered, why="camera ")
    return dict(unchanged_when_replacing_both_raw_contact_fields=len(original), rejections=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("j1", nargs="?", default=os.environ.get("RAW"), type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    a = parser.parse_args()
    if a.j1 is None:
        parser.error("supply the J1 path or set RAW")
    code = runpy.run_path(str(Path(__file__).with_name("prefix_audit.py")))
    runs = code["audit"](a.j1, a.repo)["runs"]
    report = dict(
        screen=challenge_reports(code, a.repo, runs),
        historical=challenge_legacy(code, a.j1, a.repo, runs),
    )
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
