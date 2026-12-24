"""Read-only design check. It cannot launch a trial or grant execution permission."""

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def read(name):
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def index(rows):
    result = {row["id"]: row for row in rows}
    require(len(result) == len(rows), "duplicate ID")
    return result


def validate(queue, legacy, matrix):
    for doc in (queue, legacy, matrix):
        require(doc["executable"] is False, "design only")
    require(
        legacy["native_launches"] == matrix["native_launches"] == 0, "launch budget"
    )
    for key in (
        "hardware_allowed",
        "standing_annex_enabled",
        "auto_launch",
        "remote_application_push",
    ):
        require(queue[key] is False, key)
    require(
        queue["native_cap"] == queue["native_reference_trials"] == 0, "native scope"
    )
    require(queue["plan_parent"] == "c83da6c8f746284d6b07f8b5a001c82664a21b05", "base")
    require(
        queue["xr_commit"] == "6865484ca739228f814a6a1485e0d66db23846c5", "upstream"
    )
    require(
        all((ROOT / path).is_file() for path in queue["files"]), "missing planning file"
    )
    old, new, steps = (
        index(legacy["cases"]),
        index(matrix["cases"]),
        index(queue["stages"]),
    )
    require(
        set(steps) == set("A0 A1 R0 R1 R2 F H D XR0 XR1 XR2 XR3 SCORE Z".split()),
        "stage set",
    )
    require(
        set(steps["Z"]["after_terminal"]) == set(steps) - {"Z"}
        and steps["Z"]["always"],
        "seal",
    )
    require(
        set(steps["SCORE"]["after_terminal"]) == set(steps) - {"Z", "SCORE"},
        "scoring order",
    )
    seen = set()
    for sid, step in steps.items():
        deps = set(step["requires"]) | set(step.get("after_terminal", []))
        require(
            deps <= steps.keys() and set(step["uses_if_available"]) <= steps.keys(), sid
        )
        require(set(step["cases"]) <= old.keys(), sid)
        seen.update(step["cases"])
    require(seen == old.keys(), "unassigned legacy case")
    for sid in ("R0", "R2", "XR3"):
        require("A1" in steps[sid]["requires"], "isolation")
    done = set()
    while done != steps.keys():
        ready = {
            sid
            for sid, step in steps.items()
            if (set(step["requires"]) | set(step.get("after_terminal", []))) <= done
        } - done
        require(ready, "dependency cycle")
        done.update(ready)
    groups = matrix["groups"]
    require(list(groups) == ["XA", "XB", "XC", "XD"], "arm order")
    for i, g in enumerate(groups, start=1):
        expected = ["gateway", "cleanup", "owner_fence", "evidence_gate"][:i]
        require(groups[g] == expected, g)
    require(
        steps["XR1"]["groups"] + steps["XR2"]["groups"] == list(groups), "primary arms"
    )
    require(steps["XR3"]["groups"] == list(groups), "bridge arms")
    require(set(new) == {f"M{i:02d}" for i in range(1, 17)}, "XR case set")
    require(all(row["related"] in old for row in new.values()), "bad cross-reference")
    subset = steps["XR3"]["subset"]
    require(sorted(subset) == ["M06", "M07", "M11", "M12", "M15"], "bridge controls")
    for row in old.values():
        for j, variant in enumerate(row.get("variants", ["base"]), start=1):
            yield ("legacy", row["id"], j, variant)
    for scope, cases in (("managed_fixture", new), ("isolated_bridge", subset)):
        for case in cases:
            for arm in groups:
                yield (scope, case, arm, "DESIGN_ONLY")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--list", action="store_true", help="print design rows as JSON lines"
    )
    args = parser.parse_args()
    rows = list(
        validate(
            read("SYS0_R18_XR_QUEUE.json"),
            read("SYS0_R18_CASES.json"),
            read("SYS0_R18_XR_MATRIX.json"),
        )
    )
    counts = {
        key: sum(r[0] == key for r in rows)
        for key in ("legacy", "managed_fixture", "isolated_bridge")
    }
    require(list(counts.values()) == [71, 64, 20], "design size")
    if args.list:
        for row in rows:
            print(json.dumps(row, ensure_ascii=False))
    else:
        print(json.dumps({"kind": "design_only", "counts": counts, "native_cap": 0}))


if __name__ == "__main__":
    main()
