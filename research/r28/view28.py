"""Build the offline, independently browsable measurement viewer."""

import json
import os
from pathlib import Path

import numpy as np
from paired import load, obj


def present(o):
    scores = obj(o / "scores.json")
    traces = {}
    for key, z in scores.items():
        if z["group"] == "lab" and key.startswith("X"):
            continue
        d = o / z["group"] / key
        a = load(d)[0]
        first = z["epochs"][0]
        steps = np.unique(
            np.r_[
                np.arange(first["entry"], len(a), 10),
                len(a) - 1,
                [e["hold"] - 1 for e in z["epochs"]],
            ]
        )
        tip = a[steps, 91:94] * 1000 - first["origin"]
        eidx = np.searchsorted([e["entry"] for e in z["epochs"]], steps, side="right") - 1
        g = np.zeros_like(tip)
        ticks = []

        def t(k, first=first):
            return round((k - first["entry"]) * 0.002, 4)

        for i, e in enumerate(z["epochs"]):
            g[eidx == i] = np.array(e["reset"]) - first["origin"]
            start = e.get("used", e.get("offer"))
            if start is not None:
                g[(eidx == i) & (steps >= start)] = np.array(e["target"]) - first["origin"]
                ticks.append([t(start), "I" + str(e["width"])])
            ticks.extend([[t(e["entry"]), "进入"], [t(e["b"]), "B"], [t(e["hold"]), "HOLD"]])
        for j, m in enumerate(z["moves"]):
            k = m["step"]
            ticks.append([t(k), "#" + str(j + 1)])
            u = np.linspace(0, 1, 51)
            vec = np.array(m.get("vector", [0, 0, m["dz"]]))
            g += np.outer(np.interp(steps - k, u * 1250, u**3 * (10 - 15 * u + 6 * u * u)), vec)
        traces[key] = dict(
            type=z["group"],
            t0=t(z["epochs"][-1]["hold"] - 1),
            events=sorted(ticks),
            data=np.round(np.c_[(steps - first["entry"]) * 0.002, tip, g, a[steps, 2]], 4).tolist(),
        )
    s = obj(o / "A1/score.json")
    v = np.loadtxt(o / "A1/physical.csv", delimiter=",", skiprows=1)
    v = v[np.isfinite(v[:, 6])]
    tips = v[:, 3:6] - np.array(obj(o / "factors.json")["A1"]["reset"][:3]) * 1000
    stop = s["chain"]["change"]
    traces["A1"] = dict(
        type="native",
        t0=s["precheck"] - v[0, 1],
        events=[
            [s["phases"]["B_hold"] - v[0, 1], "B"],
            [s["precheck"] - v[0, 1], "拒绝"],
            [stop - v[0, 1], "HOLD"],
        ],
        data=np.round(
            np.c_[v[:, 1] - v[0, 1], tips, np.zeros_like(tips), 2 + (v[:, 1] >= stop)], 5
        ).tolist(),
    )
    model = dict(
        traces=traces,
        scores={k: v for k, v in scores.items() if v["group"] == "line"},
        pairs=obj(o / "pairs.json"),
        a=s["B_gap_mm"],
    )
    content = (
        Path(__file__)
        .with_name("viewer.html")
        .read_text()
        .replace("__MODEL__", json.dumps(model, allow_nan=False, separators=(",", ":")))
    )
    (o / "Review.html").write_text(content)


if __name__ == "__main__":
    present(Path(os.environ["O"]))
