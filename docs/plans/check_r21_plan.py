"""R21 read-only design and ledger checks. No robot or simulator entry point."""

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
    "BASE": [],
    "AUDIT": ["BASE"],
    "GUARD": ["BASE"],
    "CLEAR": ["BASE"],
    "LAB": ["BASE", "GUARD"],
    "LOCK": ["BASE"],
    "STATIC": ["LOCK", "N_READY"],
    "TRANSFER": ["STATIC", "ROUTE_READY"],
    "SCORE": [],
    "Z": [],
}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def read(name):
    return json.loads((HERE / f"SYS0_R21_{name}.json").read_text(encoding="utf-8"))


def design(q, m):
    require(q["schema"] == "rua.r21.queue.v1" and m["schema"] == "rua.r21.matrix.v1", "schema")
    require(q["executable"] is False and m["executable"] is False, "data only")
    require(q["plan_ref"] == "plan/sys0-r21-early-guard-i7", "plan ref")
    require(q["plan_parent"] == "675b67cc2042d7263757c2f1e943b47bfa0895ac", "plan base")
    require(q["application_base"] == "7deccf4beadc3e23118ca00c4075d72f8699633b", "local base")
    require(
        q["source_branch"] == "research/sys0-r20-static-handoff"
        and q["local_branch"] == "research/sys0-r21-early-guard-i7",
        "branches",
    )
    limits = q["limits"]
    require(limits["simulation_only"] is True and limits["native_max"] == 10, "scope")
    for flag in "hardware automatic_launch remote_push controller_changes relax_protection external_models base_motion_request contact_task online_I14".split():
        require(limits[flag] is False, flag)
    require(
        len(set(q["files"])) == 17 and all((ROOT / f).is_file() for f in q["files"]),
        "missing plan inputs",
    )
    require([s["id"] for s in q["stages"]] == list(DEPS), "stage order")
    for s in q["stages"]:
        require(
            s["requires"] == DEPS[s["id"]] and s["always"] is (s["id"] in ("SCORE", "Z")), s["id"]
        )
    require(set(q["events"]) == {"N_READY", "N1_ACCEPTED", "I_READY", "ROUTE_READY"}, "events")
    for index, s in enumerate(q["stages"]):
        after = (
            list(DEPS)[:index]
            if s["always"]
            else (["AUDIT", "GUARD", "CLEAR", "LAB"] if s["id"] == "LOCK" else [])
        )
        require(s["after_terminal"] == after, "terminal dependencies")
    expected = [
        f"{letter}{i:02}"
        for letter, size in (("A", 4), ("G", 4), ("S", 4), ("D", 2))
        for i in range(1, size + 1)
    ]
    require([r["id"] for r in m["checks"]] == expected, "audit coverage")
    require(
        [r["id"] for r in m["isolated"]] == [f"L{i:02}" for i in range(1, 9)], "isolation coverage"
    )
    require(m["baseline"] == "N" and m["intervention"] == "I7", "treatment")
    n = m["native"]
    require(n["static_cap"] == 6 and n["transfer_cap"] == 4, "allocation")
    require(n["max_cold_starts"] == len(SLOTS) and n["max_nonzero_tasks"] == 2, "native cap")
    require(
        n["per_slot"]
        == n["max_init_intents_per_start"]
        == n["max_transfer_intents_per_start"]
        == 1,
        "no retries",
    )
    require([s["id"] for s in n["slots"]] == SLOTS, "native slots")
    for s in n["slots"]:
        arm = s["id"][0]
        require(s["arm"] == ("I7" if arm == "I" else arm) and s["pair"] == int(s["id"][1]), "pair")
        require(s["phase"] == ("static" if arm in ("N", "I") else "conditional_transfer"), "phase")
    keys = [("check", r["id"], "audit") for r in m["checks"]]
    keys.extend(("isolated", r["id"], r["topic"]) for r in m["isolated"])
    keys.extend(("native", s["id"], s["arm"]) for s in n["slots"])
    require(len(set(keys)) == len(keys) == 32, "unique fixed keys")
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
