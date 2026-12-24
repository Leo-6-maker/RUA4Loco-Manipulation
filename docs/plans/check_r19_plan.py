"""Read-only R19 design and disposition audit. No runtime or admission authority."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PREFIX = "SYS0_R19_"
EXPECTED = {
    "A0": ([], []),
    "AUDIT": (["A0"], []),
    "TIME": (["A0"], ["AUDIT"]),
    "CORE": (["A0"], ["TIME"]),
    "HIST": (["AUDIT", "TIME", "CORE"], []),
    "LINEAGE": (["A0"], ["AUDIT", "TIME"]),
    "ISO": (["A0", "LINEAGE"], []),
    "BRIDGE": (["ISO", "LINEAGE"], ["AUDIT", "CORE"]),
}


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(name):
    return json.loads((HERE / f"{PREFIX}{name}.json").read_text(encoding="utf-8"))


def design(q, m):
    need(
        q["schema"] == "rua.r19.queue.v1" and m["schema"] == "rua.r19.matrix.v1",
        "schema",
    )
    need(q["executable"] is False and m["executable"] is False, "design only")
    need(q["plan_parent"] == "3f8caa848de17f13f7c2b9b6e3793b959abf2e62", "plan parent")
    need(q["local_commit"] == "82427b22d5b163bd615b8e268373eb3a2ddbac8a", "application")
    need(q["xr_commit"] == "6865484ca739228f814a6a1485e0d66db23846c5", "XR")
    need(q["plan_ref"] == "plan/sys0-r19-whole-body-admission", "plan branch")
    need(
        q["new_branch"] == "research/sys0-r19-whole-body-admission"
        and q["local_branch"] == "research/sys0-r18-xr-skill-handoffs",
        "research lineage",
    )
    limits = q["limits"]
    counts = {"native_launches", "native_writes"}
    flags = {
        "hardware",
        "remote_push",
        "training",
        "external_models",
        "modify_controller",
    }
    need(set(limits) == counts | flags, "limit keys")
    need(
        all(type(limits[k]) is int and limits[k] == 0 for k in counts),
        "zero native budget",
    )
    need(all(limits[k] is False for k in flags), "restricted features")
    need(
        q["priority"]
        == "UNTRACEABLE EMPTY NO_POSITIVE INCONCLUSIVE REVIEW_STATIC".split(),
        "decision order",
    )
    need(
        len(set(q["files"])) == 10
        and all((ROOT / path).is_file() for path in q["files"]),
        "planning inputs",
    )
    seen = set()
    for s in q["stages"]:
        name = s["id"]
        need(name not in seen and s["objective"].strip(), name)
        deps, after = s["requires"], s["after_terminal"]
        need(set(deps + after) <= seen, "missing or unordered dependency")
        if name in ("SCORE", "Z"):
            need(
                s["always"] is True and not deps and set(after) == seen, "finalization"
            )
        else:
            need(EXPECTED.get(name) == (deps, after), name)
        seen.add(name)
    need(
        seen == set(EXPECTED) | {"SCORE", "Z"}
        and [s["id"] for s in q["stages"][-2:]] == ["SCORE", "Z"],
        "stage set",
    )
    levels = "freshness entry window body".split()
    arms = {f"S{i}": levels[: i + 1] for i in range(4)}
    need(m["arms"] == arms and m["primary"] == ["S2", "S3"], "nested admission checks")
    need(m["historical"]["count"] is None, "discover the actual cohort")
    cases = {r["id"]: r["family"] for r in m["fixture"]}
    expected = {"N01": "N1", "N02": "N2"}
    for prefix, n, family in [("P", 3, "P"), ("U", 4, "U"), ("F", 2, "guard")]:
        expected.update({f"{prefix}{i:02}": family for i in range(1, n + 1)})
    expected["N03"] = "N2"
    expected.update({f"N{i:02}": "N3" for i in range(4, 8)})
    need(len(m["fixture"]) == 16 and cases == expected, "fixture matrix")
    bridge = {r["id"]: r["source"] for r in m["bridge"]}
    need(
        bridge == dict(B01="X11/M09", B02="M10", B03="M11", B04="M16")
        and len(m["bridge"]) == 4,
        "bridge matrix",
    )
    need(m["bridge_arms"] == ["XC", "XD"], "bridge arms")
    need(
        all(r["condition"].strip() for r in m["fixture"] + m["bridge"]), "empty design"
    )
    return [
        (scope, case, arm)
        for scope, ids, methods in [
            ("fixture", cases, arms),
            ("bridge", bridge, m["bridge_arms"]),
        ]
        for case in ids
        for arm in methods
    ]


def audit(path, rows):
    remaining = set(rows)
    stats = Counter()
    columns = "scope case_id arm status evidence reason".split()
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.DictReader(src)
        need(reader.fieldnames == columns, "ledger header")
        for line, r in enumerate(reader, 2):
            need(None not in r and None not in r.values(), f"malformed row {line}")
            key = tuple(r[c].strip() for c in columns[:3])
            need(key in remaining, f"unknown or duplicate {key}")
            remaining.remove(key)
            status = r["status"].strip()
            need(
                status in {"OBSERVED", "FAILED", "BLOCKED", "NOT_RUN", "INTERRUPTED"},
                f"status {line}",
            )
            if status in {"OBSERVED", "FAILED"}:
                need(
                    r["evidence"].strip()
                    and r["evidence"].strip().upper() not in {"NA", "NONE", "N/A", "-"},
                    f"evidence {line}",
                )
            if status != "OBSERVED":
                need(r["reason"].strip(), f"reason {line}")
            stats[f"{key[0]}/{status}"] += 1
    need(not remaining, f"missing {sorted(remaining)}")
    return dict(stats)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument(
        "--list",
        action="store_true",
        help="print fixed design keys, never feed them to a tested decision rule",
    )
    group.add_argument(
        "--ledger", type=Path, help="check disposition coverage, not evidence validity"
    )
    args = cli.parse_args()
    try:
        rows = design(read("QUEUE"), read("MATRIX"))
        if args.list:
            for scope, case, arm in rows:
                print(json.dumps({"scope": scope, "case_id": case, "arm": arm}))
            return
        report = {
            "kind": "design_only",
            "counts": dict(Counter(r[0] for r in rows)),
            "native_launches": 0,
            "historical": "enumerate_locally",
            "scientific_verdict": None,
        }
        if args.ledger:
            report["kind"] = "accounting_only"
            report["dispositions"] = audit(args.ledger, rows)
        print(json.dumps(report))
    except (ValueError, KeyError, TypeError, AttributeError, OSError, csv.Error) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
