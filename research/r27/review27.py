"""Build a self-contained trace explorer. Rendering decimation is never used for scoring."""

import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
from forecast import scene
from paired import load, obj


def generate(o):
    model = scene()
    d = mj.MjData(model)
    scores = obj(o / "scores.json")
    pairs = obj(o / "pairs.json")
    results = obj(o / "results.json")
    data = {
        "pairs": pairs,
        "series": {},
        "chains": {},
        "wait": [],
        "cases": results["cases"],
        "profiles": {},
        "after": obj(o / "groups.json")["after"],
    }
    for k, x in scores.items():
        p = x["paths"]
        data["profiles"][k] = dict(peaks=[q.get("peak") for q in p], ok=results["cases"][k]["ok"])
        if k.startswith("K"):
            data["chains"][k] = {"peak": [q.get("peak") for q in p], "closure": x["closure"]}
        if k.removesuffix("S") not in pairs and k not in (
            "M_shorte",
            "Sleep_direct",
            "Sleep_xr",
            "K10c",
            "K10f",
            "D_change",
            "Late_same",
            "D_inflight",
            "D_release",
            "R_a",
            "C_a1",
            "C_a2",
            "M_viaf",
            "M_directf",
            "P1000a",
            "P0050b",
            "D_adaptive",
            "XR_change",
        ):
            continue
        a = load(o / x["folder"] / k)[0]
        j = x["origin"]
        t2 = x["scenario"]["at"][1] * 5
        end = j + t2 + 1800 if k.removesuffix("S") in pairs else len(a) - 1
        frame = []
        for n in sorted(set(range(j, end + 1, 10)) | {end}):
            # The logged site is the last mj_step position-stage result.
            d.qpos[:] = a[n - 1, 6:33]
            mj.mj_fwdPosition(model, d)
            tcp = d.site("x5_ee").xpos
            assert np.allclose(tcp, a[n, 91:94], atol=1e-12, rtol=0)
            frame.append([(n - j) * 0.002, *tcp, *d.body("x5_base_link").xpos])
        series = np.array(frame)
        series[:, 1:] = (series[:, 1:] - series[0, 1:]) * 1000
        data["series"][k] = dict(
            samples=series.round(5).tolist(),
            origin=np.round(x["p0"], 7).tolist(),
            events=x["events"],
            t2=t2 * 0.002,
            targets=[
                [
                    (q["issued"] - j) * 0.002,
                    *np.round((np.array(q["target"]) - x["p0"]) * 1000, 5).tolist(),
                ]
                for q in p
            ],
        )
    for w in (0, 10, 50, 100, 200, 500, 1000):
        rows = [scores[f"P{w:04d}" + c] for c in "ab"]
        data["wait"].append(
            [
                w / 100,
                sum(r["passed"] for r in rows),
                max(v["gap_mm"] for v in rows),
                max(v["gap_a_mm"] for v in rows),
                max(v["wall_gap_ms"] for v in rows),
            ]
        )
    html = (
        Path(__file__)
        .with_name("review.html")
        .read_text()
        .replace("DATA_JSON", json.dumps(data, allow_nan=False, separators=(",", ":")))
    )
    (o / "Review.html").write_text(html)
    print(len(data["series"]), len(html))


if __name__ == "__main__":
    generate(Path(os.environ["O"]))
