"""Recount the published R34 simulation records. No simulator, credentials or project imports."""

import csv
import hashlib
import json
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
    "lstation": {"B1": (10, 5, 0, 0, 0), "H1": (10, 10, 0, 0, 0)},
    "deployable": {"B1": (31, 6, 0, 3, 0), "H1": (25, 11, 0, 7, 1)},
}


def flag(row, field):
    if row[field] not in ("True", "False"):
        raise ValueError(f"{row['id']}: invalid {field}")
    return row[field] == "True"


def recount(mode):
    prefix, seeds, count, obs, refused = {
        "oracle": ("C34", 8, 8, "oracle", {"F7", "F8"}),
        "deployable": ("D34", 6, 8, "deployable", {"F7", "F8"}),
        "lstation": ("L34", 5, 4, "oracle", {"L3", "L4"}),
    }[mode]
    letter = "L" if mode == "lstation" else "F"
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
                row["obs_mode"] != obs
                or row["layout"]
                != ("l_station_90deg" if mode == "lstation" else "two_station_parallel")
                or row["decision"] != arm[0]
                or row["skill"] != "G" + arm[1]
                or arm not in arms
                or arm in trials[key]
                or families.setdefault(code, family) != family
                or row["scenario_key"] != case
                or row["id"] != f"{case}_{arm}"
                or flag(row, "expect_refusal") != (code in refused)
            ):
                raise ValueError(f"invalid, duplicate or mismatched case: {row['id']}")
            trials[key][arm] = row
    expected = {(f"{letter}{i}", s) for i in range(1, count + 1) for s in range(seeds)}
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
            f"  {arm}  delivery {d}/{(count - len(refused)) * seeds}  refusal {r}/{2 * seeds}  "
            f"task_ok {d + r}/{count * seeds}  false success {fs}  stop {stop}  violation {violation}"
        )
    for code, name in sorted(families.items()):
        field = "refusal_correct" if code in refused else "physical_success"
        diff = [
            int(flag(trials[code, s]["H1"], field)) - int(flag(trials[code, s]["B1"], field))
            for s in range(seeds)
        ]
        if any(diff):
            print(f"  {name}: H1 only {diff.count(1)}, B1 only {diff.count(-1)}")


def check_xr():
    raw = json.loads((ROOT / "results" / "xr_paired34_summary.json").read_text(encoding="utf-8"))
    if (
        raw["protocol_sha256"] != PROTOCOL
        or raw["n_episodes"] != 12
        or raw["xr_pin"]["xr_commit"] != "6865484ca739228f814a6a1485e0d66db23846c5"
    ):
        raise ValueError("XR protocol, release or count changed")
    runs = {r["id"]: r for r in raw["runs"]}
    families = ("F1_nominal", "F2_borderline_offset_nudge", "F8_midgap_floor_drop")
    expected = {f"sync_{f}_{t}" for f in families for t in ("direct", "xr")}
    expected.update(f"async_F1_nominal_{t}_{ms}ms" for t in ("direct", "xr") for ms in (0, 40))
    expected.update(("revoke_sync_F1_xr", "revoke_async_F1_xr"))
    if len(raw["runs"]) != 12 or runs.keys() != expected:
        raise ValueError("XR run inventory mismatch")
    for name, r in runs.items():
        revoke = name.startswith("revoke_")
        refuse = revoke or name.startswith("sync_F8_")
        if (
            r["transport"] != ("xr" if "_xr" in name else "direct")
            or r["async_realtime"] is not ("async_" in name)
            or r["inject_delay_ms"] != (40 if name.endswith("_40ms") else 0)
            or r["safety_ok"] is not True
            or r["false_success"] is not False
            or r["physical_success"] is not (not refuse)
            or r["refusal_correct"] is not refuse
            or (refuse and r["hold_entered"] is not True)
        ):
            raise ValueError(f"XR outcome mismatch: {name}")
        if revoke:
            evidence = r["revoke_evidence"]
            if (
                evidence["denied_err_code"] != "PERMISSION_DENIED"
                or evidence["cancel_rpc_err"]
                or evidence["hold_rpc_err"]
                or evidence["hold_tick"] < evidence["tick"]
            ):
                raise ValueError(f"XR revocation mismatch: {name}")
    for family in families:
        d, x = (runs[f"sync_{family}_{t}"]["states_phys_sha256"] for t in ("direct", "xr"))
        if not d or len(d) != 64 or d != x:
            raise ValueError(f"XR physical digest mismatch: {family}")
    print(
        "Direct/XR: 3 matched sync physical digests, 4 async deliveries, 2 XR revocations (12 runs)"
    )


def main():
    digest = hashlib.sha256(
        (ROOT / "PROTOCOL34.md").read_bytes().replace(b"\r\n", b"\n")
    ).hexdigest()
    if digest != PROTOCOL:
        raise ValueError("Unexpected protocol digest after LF normalization")
    for mode in EXPECTED:
        recount(mode)
    check_xr()
    print("404 records match the published checks. Raw physics was not replayed.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, csv.Error, TypeError) as exc:
        sys.exit(f"R34 ledger check failed: {exc}")
