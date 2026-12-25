"""Offline interactive reader. Downsample only after independent scoring."""

import csv
import json
import os
from pathlib import Path

import numpy as np
from trials import o, obj, y


def main():
    base = Path(os.environ["V"]) / "SYS0-R31"
    groups = {}
    for study in obj(o / "results.json"):
        for r in obj(o / (study + ".scores")):
            prefix = r["id"].split("_")[0]
            d = groups.setdefault(study, {}).setdefault(prefix, {})
            if r["known"]:
                a = np.memmap(o / study / r["id"] / "states.bin", mode="r", dtype="<f8").reshape(
                    -1, 134
                )
                x = a[r["k"] :: 5, 91:94]
                r["track"] = np.round((x - x[0]) * 1000, 4).tolist()
                del r["decisions"], r["events"], r["paths"]
            d[r["arm"]] = r
    sw = []
    with (o / "Switches.csv").open() as f:
        for a in csv.DictReader(f):
            sw.append(
                [a[z + "0_" + k] for k in ["status", "sweep", "fail_index"] for z in ["N", "P"]]
            )
    with (o / "Divergence.csv").open() as f:
        forks = {v["id"]: v for v in csv.DictReader(f) if v["left"] == "K" and v["right"] == "R"}
    tau = []
    for s in (o / "cadence/steps.jsonl").read_text().splitlines():
        r = json.loads(s)
        if (
            r["case"] == "P0-15"
            and r["clock"].startswith("all")
            and r["k"] == 3207 + int(r["clock"][3:])
        ):
            tau.append(r["pre"][1])
    assert len(tau) == 5
    data = dict(
        groups=groups,
        sw=sw,
        forks=forks,
        tau=tau,
        ros=obj(o / "ros.json"),
        status=obj(o / "results.json")["primary"]["arms"],
    )
    content = (
        (y / "view31.html")
        .read_text()
        .replace(
            "DATA31",
            json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace(
                "</", "<\\/"
            ),
        )
    )
    for root in [o, base]:
        (root / "Review.html").write_text(content)
    print(len(content), tau)


if __name__ == "__main__":
    main()
