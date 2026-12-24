"""R20 read-only design and ledger checks. No robot or simulator entry point."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SLOTS = "N1 I1 I2 N2 N3 I3 H1 C1 C2 H2".split()
FIELDS = "scope case_id arm status started evidence reason".split()
DEPS = {
    "A0": [],
    "MAP": ["A0"],
    "LAB": ["A0"],
    "ALT": ["A0"],
    "SELECT": ["MAP", "LAB"],
    "N": ["MAP", "LAB"],
    "I": ["SELECT", "N1_ACCEPTED"],
    "HC": ["STATIC_QUALIFIED"],
    "SCORE": [],
    "Z": [],
}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(name):
    return json.loads((HERE / f"SYS0_R20_{name}.json").read_text(encoding="utf-8"))


def design(q, m):
    require(q["schema"] == "rua.r20.queue.v1" and m["schema"] == "rua.r20.matrix.v1", "schema")
    require(q["executable"] is False and m["executable"] is False, "data only")
    require(q["plan_ref"] == "plan/sys0-r20-static-handoff", "plan ref")
    require(q["plan_parent"] == "a6d7824976cea3ab339c004991de91e6f860a080", "plan base")
    require(q["application_base"] == "f657486019023a547e2eaa52ef66e1947d4c7457", "local base")
    require(
        q["source_branch"] == "research/sys0-r19-whole-body-admission"
        and q["local_branch"] == "research/sys0-r20-static-handoff",
        "branches",
    )
    limits = q["limits"]
    require(limits["simulation_only"] is True and limits["native_max"] == 10, "scope")
    for flag in "hardware automatic_launch controller_changes disable_protection remote_application_push training base_motion_request contact_task_native".split():
        require(limits[flag] is False, flag)
    require(
        len(set(q["files"])) == 14 and all((ROOT / f).is_file() for f in q["files"]),
        "missing plan inputs",
    )
    require([s["id"] for s in q["stages"]] == list(DEPS), "stage order")
    for s in q["stages"]:
        require(
            s["requires"] == DEPS[s["id"]] and s["always"] is (s["id"] in ("SCORE", "Z")), s["id"]
        )
    require(set(q["events"]) == {"N1_ACCEPTED", "STATIC_QUALIFIED"}, "qualification events")
    probes = m["probes"]
    require([r["id"] for r in probes] == [f"Q{i:02}" for i in range(1, 13)], "probe coverage")
    require(set(m["candidates"]) == {"N", "I7", "I14"}, "candidates")
    n = m["native"]
    require(n["max_cold_starts"] == len(SLOTS) and n["max_nonzero_tasks"] == 2, "native cap")
    require(n["per_slot"] == n["max_init_per_start"] == n["max_task_per_start"] == 1, "no retries")
    require([s["id"] for s in n["slots"]] == SLOTS, "native slots")
    for s in n["slots"]:
        arm = s["id"][0]
        require(s["arm"] == arm and s["pair"] == int(s["id"][1]), "pair")
        require(s["phase"] == ("static" if arm in ("N", "I") else "transfer"), "phase")
    a = m["secondary"]
    require(a["name"] == "E002-Handoff" and a["physics"] == "simplified_mujoco_only", "backend")
    require(a["seeds"] == list(range(40, 50)) and a["max_episodes"] == 60, "simplified budget")
    require(
        a["cases"] == ["clean", "retired_then_fresh", "fresh_same_geometry"]
        and a["arms"] == ["baseline", "owner_check"],
        "secondary design",
    )
    keys = [("lab", r["id"], r["topic"]) for r in probes]
    keys.extend(("native", s["id"], s["arm"]) for s in n["slots"])
    keys.extend(
        ("e002", f"{seed}-{case}", arm)
        for seed in a["seeds"]
        for case in a["cases"]
        for arm in a["arms"]
    )
    require(len(set(keys)) == len(keys) == 82, "unique fixed keys")
    return keys


def audit(path, keys):
    remaining = set(keys)
    counts = Counter()
    occupied = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        data = csv.DictReader(stream)
        require(data.fieldnames == FIELDS, "CSV header")
        for i, row in enumerate(data, 2):
            require(None not in row and None not in row.values(), f"malformed at {i}")
            key = tuple(row[f].strip() for f in FIELDS[:3])
            require(key in remaining, f"unknown or duplicate {key}")
            remaining.remove(key)
            status = row["status"].strip()
            started = row["started"].strip()
            require(started in ("0", "1"), f"started at {i}")
            if started == "1":
                require(status in ("OBSERVED", "FAILED", "INTERRUPTED"), f"started status at {i}")
                require(
                    row["evidence"].strip().upper() not in {"", "NA", "N/A", "NONE", "-"},
                    f"evidence at {i}",
                )
                if key[0] == "native":
                    occupied.add(key[1])
            else:
                require(status in ("BLOCKED", "NOT_RUN"), f"unstarted status at {i}")
            if status != "OBSERVED":
                require(row["reason"].strip(), f"reason at {i}")
            counts[f"{key[0]}/{status}"] += 1
    require(not remaining, f"missing {sorted(remaining)}")
    if occupied:
        require("N1" in occupied, "missing initial control")
    if occupied & {"I2", "I3"}:
        require("I1" in occupied, "missing initial intervention")
    if occupied & {"H1", "C1", "H2", "C2"}:
        require(
            {"N1", "N2", "N3"} <= occupied or {"I1", "I2", "I3"} <= occupied,
            "missing static cohort",
        )
        require("H1" in occupied, "missing hold control")
    require("C2" not in occupied or "C1" in occupied, "missing C1")
    return {"dispositions": dict(counts), "native_slots_consumed": len(occupied)}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--list", action="store_true", help="Print design keys as JSON lines")
    group.add_argument("--ledger", type=Path, help="Audit disposition coverage only")
    args = cli.parse_args()
    try:
        keys = design(read("QUEUE"), read("MATRIX"))
        if args.list:
            for key in keys:
                print(json.dumps(dict(zip(FIELDS[:3], key, strict=True))))
            return
        report = {
            "kind": "design_only",
            "counts": dict(Counter(k[0] for k in keys)),
            "grants_permission": False,
            "scientific_verdict": None,
        }
        if args.ledger:
            report.update(audit(args.ledger, keys))
            report["kind"] = "accounting_only"
        print(json.dumps(report))
    except (ValueError, KeyError, TypeError, IndexError, OSError, csv.Error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
