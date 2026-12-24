"""Counterfactual HOLD-at-tick estimates, offline only. No post-command inputs to forecast."""

import hashlib
import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np
import yaml
from equilibrium import evaluate
from geometry import load, read
from r7_common import BENCH


def estimate_tick(model, h, done, cut_ns, kp):
    if done["done"] > cut_ns or done.get("error") or done["head"] != done["index"]:
        raise ValueError("unchecked, late or invalid")
    v = h[done["head"]]
    if v[0] != done["source"] or not 0 <= cut_ns * 1e-9 - v[0] <= 0.1:
        raise ValueError("stale or mismatched")
    pred = evaluate(model, v[16:43], v[35:41], kp)
    return dict(
        cut_ns=cut_ns,
        done_ns=done["done"],
        source_s=v[0],
        frame=done["head"],
        forecast=pred["eq"].tolist(),
        flat=pred["base"].tolist(),
        descent_mm=pred["base"][2] - pred["eq"][2],
    )


def main(o, w):
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    config = w / "src/ctrl/rl_sar/policy/go2_x5/base.yaml"
    kp = np.array(yaml.safe_load(config.read_text())["go2_x5"]["fixed_kp"][12:18])
    rows = []
    for p in sorted(o.parent.glob("c*/??/physical.csv")):
        f = p.parent
        s = load(f / "score.json")
        d = f / "runs" / s["run"]
        start = round(s["phases"]["B_hold"] * 1e9)
        until = round(s["key"]["2"] * 1e9)
        stream = read(d / "cursor.jsonl")
        h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(s["last"] + 1, 224))
        predictions = []
        i = 0
        for cut in range(start, until, 100_000_000):
            while i + 1 < len(stream) and stream[i + 1]["done"] <= cut:
                i += 1
            predictions.append(estimate_tick(model, h, stream[i], cut, kp))
        # The cut grid starts at B entry. Stop timestamps truncate the series only.
        errors = None
        if s["steady"] and s["qualified"]:
            end = np.loadtxt(p, delimiter=",", skiprows=1)[-1, 3:6]
            errors = []
            for point in predictions:
                errors.append(
                    dict(
                        lead_ms=(until - point["cut_ns"]) / 1e6,
                        predicted_error_mm=np.linalg.norm(end - point["forecast"]),
                        flat_error_mm=np.linalg.norm(end - point["flat"]),
                    )
                )
            print(f.name, errors[0], errors[-1], max(a["predicted_error_mm"] for a in errors))
        dz = [row["descent_mm"] for row in predictions]
        rows.append(
            dict(
                tag=f.name,
                n=len(dz),
                lo=min(dz),
                hi=max(dz),
                predictions=predictions,
                errors=errors,
            )
        )
        print(f.name, len(dz), min(dz), max(dz))
    (o / "anticipation.json").write_text(
        json.dumps(
            dict(config=hashlib.sha256(config.read_bytes()).hexdigest(), kp=kp.tolist(), rows=rows),
            allow_nan=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main(Path(os.environ["O"]), Path(os.environ["W"]))
