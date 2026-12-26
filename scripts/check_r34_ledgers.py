"""Recount the published R34 Stage 2 CSVs. No simulator, credentials or project imports."""

import csv
import hashlib
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "research" / "r34"
PROTOCOL = "9128714293fe43af5b775eb1a4839abeec0489f54ad6b42c30e424dc33fdb6b5"
# Each tuple contains delivery, correct refusal, false success, stop and violation counts.
EXPECTED = {
    "oracle": {
        "B0": (16, 8, 0, 0, 0),
        "H0": (13, 16, 0, 2, 0),
        "B1": (48, 8, 0, 0, 0),
        "H1": (48, 16, 0, 0, 0),
    },
    "deployable": {"B1": (31, 6, 0, 3, 0), "H1": (25, 11, 0, 7, 1)},
}


def flag(row, field):
    if row[field] not in ("True", "False"):
        raise ValueError(f"{row['id']}: invalid {field}")
    return row[field] == "True"


def recount(mode):
    prefix, seeds = ("C34", 8) if mode == "oracle" else ("D34", 6)
    arms = EXPECTED[mode]
    trials = defaultdict(dict)
    families = {}
    file = ROOT / "results" / f"confirm34_{mode}_ledger.csv"
    with file.open(encoding="utf-8-sig", newline="") as source:
        for row in csv.DictReader(source):
            family, arm, seed = row["family"], row["arm"], int(row["seed_idx"])
            code = family.split("_", 1)[0]
            key = (code, seed)
            case = f"{prefix}_{family}_s{seed}"
            if (
                row["obs_mode"] != mode
                or arm not in arms
                or arm in trials[key]
                or families.setdefault(code, family) != family
                or row["scenario_key"] != case
                or row["id"] != f"{case}_{arm}"
                or flag(row, "expect_refusal") != (code in {"F7", "F8"})
            ):
                raise ValueError(f"invalid, duplicate or mismatched case: {row['id']}")
            trials[key][arm] = row
    expected = {(f"F{i}", s) for i in range(1, 9) for s in range(seeds)}
    if trials.keys() != expected or any(rows.keys() != arms.keys() for rows in trials.values()):
        raise ValueError(f"{mode}: missing or unexpected scenario/arm")
    print(f"{mode}: {len(trials)} scenarios, {len(trials) * len(arms)} rows")
    for arm, target in arms.items():
        rows = [case[arm] for case in trials.values()]
        result = (
            sum(flag(r, "physical_success") for r in rows if not flag(r, "expect_refusal")),
            sum(flag(r, "refusal_correct") for r in rows if flag(r, "expect_refusal")),
            *(
                sum(flag(r, name) for r in rows)
                for name in ("false_success", "safety_stop", "indep_phys_violation")
            ),
        )
        if result != target:
            raise ValueError(f"{mode}/{arm}: {result} differs from published {target}")
        d, r, fs, stop, violation = result
        print(
            f"  {arm}  delivery {d}/{6 * seeds}  refusal {r}/{2 * seeds}  "
            f"task_ok {d + r}/{8 * seeds}  false success {fs}  stop {stop}  violation {violation}"
        )
    for code, name in sorted(families.items()):
        field = "refusal_correct" if code in {"F7", "F8"} else "physical_success"
        diff = [
            int(flag(trials[code, s]["H1"], field)) - int(flag(trials[code, s]["B1"], field))
            for s in range(seeds)
        ]
        if any(diff):
            print(f"  {name}: H1 only {diff.count(1)}, B1 only {diff.count(-1)}")


def main():
    digest = hashlib.sha256(
        (ROOT / "PROTOCOL34.md").read_bytes().replace(b"\r\n", b"\n")
    ).hexdigest()
    if digest != PROTOCOL:
        raise ValueError("Unexpected protocol digest after LF normalization")
    for mode in EXPECTED:
        recount(mode)
    print("Stage 2 counts match. This checks recorded labels only, not raw physics.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, csv.Error, TypeError) as exc:
        sys.exit(f"R34 ledger check failed: {exc}")
