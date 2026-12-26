"""Task-level and observation-level denominators, including lag after a scored effect."""

import math
import os
from collections import defaultdict
from pathlib import Path

import numpy as np
from paired import encode, lines, load, norm, obj


def run(o):
    scores = obj(o / "scores.json")
    results = obj(o / "results.json")["cases"]
    classes = defaultdict(list)
    after = {}
    for row in lines(o / "starts.jsonl"):
        k = row["name"]
        d = o / row["folder"] / k
        s = obj(d / "scenario.json")
        group = row["group"]
        if group == "primary":
            group = (
                "silent"
                if s["silent"]
                else "baseline"
                if k.startswith("open")
                else "relative"
                if s.get("relative")
                else "wait" + str(s["at"][1] - 360)
            )
        elif group == "tool":
            group = s["agent"] if s["task"] not in ("out", "inflight", "release") else s["task"]
        elif group == "chains":
            group = k[:-1]
        elif group in ("replan", "long", "extend"):
            group = k[:-1]
        elif group == "contrast":
            group = "contrast_law" + k[-1]
        elif group == "delay":
            group = k
        classes[group].append(k)
        if k not in scores or not s.get("agent"):
            continue
        x = scores[k]
        z = results[k]
        if z["ok"]:
            end = x["paths"][-1]
            n = end["issued"] + 1800
            a = load(d)[0][: x["origin"] + obj(d / "reply.json")["last_tick"] * 5 + 1]
            a0 = x["origin"]
            goal = end["target"]
            error = norm(a[n:, 91:94] - goal) * 1000
            e = math.dist(z["net_mm"], [0, 0, s["goals_mm"][-1]])
            assert abs(e - error[-1]) < 1e-9
            after[k] = dict(
                verified_at=(n - a0) * 0.002,
                last_sample=(len(a) - 1 - a0) * 0.002,
                at_reply=e,
                post_verification_max_mm=max(error),
                maintained=bool(max(error) <= 0.5),
            )
    counts = {}
    for g, keys in classes.items():
        completed = [k for k in keys if k in scores]
        counts[g] = dict(
            assigned=len(keys),
            interrupted=len(keys) - len(completed),
            completed=len(completed),
            met=sum(results[k]["ok"] for k in keys),
            call_packets=sum(results[k]["wire_moves"] for k in keys),
            consumed=sum(len(scores[k]["paths"]) for k in completed),
            ids=keys,
        )
    print(
        "late",
        [
            (k, round(r["at_reply"], 5), round(r["post_verification_max_mm"], 5))
            for k, r in after.items()
            if not r["maintained"]
        ],
    )
    print("groups", [(g, r["met"], r["assigned"]) for g, r in counts.items()])
    print("simplified", sum(row["task_success"] for row in lines(o / "regression/e002.log")))
    for k in ("L_fixedg", "L_fixedh", "P1000a", "P1000b"):
        x = scores[k]
        a = load(o / x["folder"] / k)[0]
        cal = obj(o / "rig/cal.json")
        target = np.array(x["p0"]) + [0, 0, 0.002]
        offset = 1000 * (target - a[x["origin"] + 1360 * 5, 91:94])
        values = [
            norm(np.linalg.solve(cal["J"], offset - cal["drift"] - np.array(bias)))
            for bias in ([0, 0, 0], [0.31, 0.06, 0])
        ]
        print(k, "shadow command", list(map(float, values)))
    (o / "groups.json").write_text(encode(dict(groups=counts, after=after)))


if __name__ == "__main__":
    run(Path(os.environ["O"]))
