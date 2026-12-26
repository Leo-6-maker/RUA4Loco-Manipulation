"""Analyze one registered SYS0-R2 cohort. No acquisition or score changes."""

import csv
from pathlib import Path

import numpy as np
from handoff_data import csvout, deg, read, sha
from home_history import ROOT

from rua.evaluation.r1 import restarts
from rua.evaluation.record import run_dir, write_json

SPEC = read(Path("configs/experiments/SYS0_R2.json"))


def rows(p):
    with p.open() as stream:
        return list(csv.DictReader(stream))


def cohort():
    for slot in sorted((ROOT / "slots").iterdir()):
        reg = read(slot / "registered.json")
        if not (slot / "passed.json").exists():
            continue
        ok = read(slot / "passed.json")
        p = ROOT / "rescore" / ok["rescore"] if "rescore" in ok else slot
        assert sha(p / "result.json") == ok["metrics"] and read(slot / "exit.json")["clean"]
        doc = read(slot / "record.json")
        m = read(p / "result.json")
        assert m["run"] == doc["run"] and m["arm"] == reg["arm"]
        yield (
            slot,
            p,
            doc,
            dict(slot=int(slot.name[:2]), stage=reg["stage"], pair=(reg["index"] + 1) // 2, **m),
        )


def compare(a, b):
    def diff(k):
        return np.subtract(a[k], b[k])

    d = dict(
        arm_rad=max(abs(diff("arm"))),
        arm_speed_rad_s=max(abs(diff("arm_speed"))),
        j4_Nm=abs(diff("j4")),
        gap_mm=1000 * abs(diff("gap")),
    )
    for k in ("tcp", "imu", "body"):
        d[k + "_mm"] = 1000 * np.linalg.norm(diff(k)[:3])
        d[k + "_deg"] = deg(a[k][3:], b[k][3:])
    d["angle_deg"] = max(d[k + "_deg"] for k in ("tcp", "imu", "body"))
    d["ready"] = a["support"] == b["support"] == 15 and a["target"] == b["target"]
    d["comparable"] = bool(d["ready"] and all(d[k] <= tol for k, tol in SPEC["pair_home"].items()))
    return d


def summarize(out):
    group = list(cohort())
    data = [v[3] for v in group]
    csvout(out / "runs.csv", data)
    metrics = [k for k in data[0] if k not in ("slot", "stage", "pair", "arm", "run")]
    starts = {q["run"]: read(p / "home.json") for _, p, _, q in group}
    physical = {q["run"]: read(ROOT / "runs" / q["run"] / "metrics.json") for q in data}
    contrasts = []
    pre = []
    for a, b in [
        (a, b)
        for a in data
        for b in data
        if a["arm"] == "A"
        and b["arm"] == "B"
        and a["stage"] == b["stage"]
        and a["pair"] == b["pair"]
    ]:
        info = dict(stage=a["stage"], pair=a["pair"], A=a["run"][-8:], B=b["run"][-8:])
        match = compare(starts[a["run"]], starts[b["run"]])
        pre.append(dict(**info, **match))
        contrasts.append(
            dict(**info, comparable=match["comparable"], **{k: b[k] - a[k] for k in metrics})
        )
    csvout(out / "pairs.csv", contrasts)
    csvout(out / "pre.csv", pre)
    frows = []
    summaries = []
    for name in ("A", "B", "B-A"):
        trials = [m for m in data if m["arm"] == name and m["stage"] == "confirm"]
        if name != "B-A":
            for pair in restarts([physical[m["run"]] for m in trials]):
                frows.append(
                    dict(
                        arm=name,
                        a=pair["a"][-8:],
                        b=pair["b"][-8:],
                        status=pair["status"],
                        rad=pair["arm_rad"],
                        **pair["xyz_mm"],
                        **{k + "_deg": v for k, v in pair["angles_deg"].items()},
                    )
                )
        else:
            trials = [m for m in contrasts if m["stage"] == "confirm"]
        if not trials:
            continue
        for key in metrics:
            values = np.array([x[key] for x in trials])
            tol = (
                0.01
                if key
                in (
                    "loss",
                    "home",
                    "first",
                    "adopt_jump",
                    "adopt",
                    "before",
                    "effort",
                    "adopt_force",
                )
                or "J4" in key
                else 2
                if key.endswith("_ms")
                else 0.1
                if key
                in (
                    "drop",
                    "net",
                    "b_drift",
                    "rms",
                    "angle",
                    "nominal_z",
                    "actual_z",
                    "residual_z",
                    "x",
                    "y",
                    "z",
                    "first_jump",
                    "angle_jump",
                    "max_R",
                )
                or key.endswith(("_drop", "_rise", "_drift", "_angle", "_body", "_deg"))
                else 0
            )
            summaries.append(
                dict(
                    series=name,
                    metric=key,
                    n=len(values),
                    median=np.median(values),
                    minimum=min(values),
                    maximum=max(values),
                    band=tol,
                    negative=sum(values < -tol),
                    equal=sum(abs(values) <= tol),
                    positive=sum(values > tol),
                )
            )
    if frows:
        csvout(out / "F.csv", frows)
    if summaries:
        csvout(out / "summary.csv", summaries)
    full = len(data) == 8
    write_json(
        out / "status.json",
        dict(
            planned=8,
            launched=len(list((ROOT / "runs").iterdir())),
            completed=len(data),
            full=full,
            comparable=[m["pair"] for m in pre if m["stage"] == "confirm" and m["comparable"]],
            F={k: sum(1 for m in frows if m["arm"] == k and m["status"] == "PASS") for k in "AB"},
            C="BLOCKED",
            online_C=0,
            loaded_tasks=0,
            default_changed=False,
            promote=False,
        ),
    )
    for m in data:
        print(
            m["slot"],
            m["run"][-8:],
            m["arm"],
            *[
                round(m[k], 3)
                for k in (
                    "loss",
                    "gap_ms",
                    "drop",
                    "w500_drift",
                    "adopt_jump",
                    "rms",
                    "nominal_z",
                    "residual_z",
                )
            ],
        )
    print("comparable", [(r["A"], r["B"], round(r["tcp_mm"], 3), r["comparable"]) for r in pre])


if __name__ == "__main__":
    out = run_dir(ROOT, "summary")
    print(out)
    summarize(out)
