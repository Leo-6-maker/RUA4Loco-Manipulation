"""Generate one portable offline explorer using the measured traces and ledger."""

import json
from collections import defaultdict

import numpy as np
from branches import here, lab, o, obj
from study import readcsv


def main():
    trials = defaultdict(list)
    for row in readcsv(o / "Ledger.csv"):

        def num(k, row=row):
            return round(float(row[k]), 6) if row[k] else None

        v = np.fromfile(lab / row["batch"] / row["id"] / "states.bin").reshape(-1, 76)
        chart = []
        if len(v):
            # Use the sensor time base. Last two FK-only points are in the audit, not this plot.
            d = np.linalg.norm((v[:, 73:] - v[0, 73:]) * 1000, axis=1)
            peak = int(d.argmax())
            ids = sorted({*range(0, len(v), max(1, len(v) // 85)), peak, len(v) - 1})
            chart = [[2 * j, round(d[j], 3)] for j in ids]
        trials[row["key"]].append(
            [
                int(row["id"]),
                row["status"],
                num("tcp_mm"),
                num("net_mm"),
                num("J2"),
                num("delay_steps"),
                num("delay_status"),
                num("ms"),
                num("b_mm"),
                chart,
            ]
        )
    data = {}
    for r in obj(o / "witness.json"):
        key = r["key"] + "-" + r["kind"]
        w = obj(o / "examples" / f"{key}.json")
        data[key] = dict(
            **r,
            frames=[
                dict(t=x["tick"], s=x["segments"], g=x["gap_mm"], u=x["outside"])
                for x in w["trace"]
            ],
        )
    gate = obj(o / "gate.json")
    curves = {k: v["predicted_clips"] for k, v in gate["switch_intervals"].items()}
    payload = dict(
        trials=trials,
        tail=obj(o / "tail.json"),
        w=data,
        curves=curves,
        archive=gate["archives"],
        proof=gate["proof"],
        native=gate["natural"].get("qualified"),
    )
    (o / "Review.html").write_text(
        (here / "view.html")
        .read_text()
        .replace(
            "/*DATA*/",
            json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        )
    )


if __name__ == "__main__":
    main()
