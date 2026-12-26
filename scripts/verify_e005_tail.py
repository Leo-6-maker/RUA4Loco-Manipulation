"""Offline sensitivity analysis. Inspect first completion before any adaptive release alert."""

import sys
from collections import Counter
from math import dist
from pathlib import Path

import mujoco as mj
from check_e005 import ROOT, lines, need, sha

from rua.backends.mobile import MODEL
from rua.evaluation.record import revision, run_dir, write_json


def verify(d):
    m = mj.MjModel.from_xml_path(str(MODEL))
    state = mj.MjData(m)
    cube = m.geom("payload").id
    table = m.geom("bench").id
    jaws = {m.geom(key).id for key in ["jaw_l", "jaw_r"]}
    counts = Counter()
    alerts = []
    outcomes = {}

    def placed(frames, truth):
        flags = []
        for f, s in zip(frames[-25:], truth[-25:], strict=True):
            state.qpos[:] = f["q"]
            mj.mj_forward(m, state)
            pairs = [set(x) for x in state.contact.geom if cube in x]
            supported = any(table in pair for pair in pairs)
            released = not any(jaws.intersection(pair) for pair in pairs)
            need(supported == s["table"] and released != s["pad"], "contact mismatch")
            flags.append(
                released
                and supported
                and dist(state.qpos[9:12], (0.94, 0.14, 0.23)) < 0.015
                and dist(s["velocity"], [0.0, 0.0, 0.0]) < 0.01
            )
        counts["fk_samples"] += len(flags)
        return len(flags) == 25 and all(flags)

    for row in lines(d / "results.jsonl"):
        p = d / "runs" / row["run"]
        frames = lines(p / "frames.jsonl")[1:]
        samples = lines(p / "truth.jsonl")
        score = placed(frames, samples) and not row["safety_stop"]
        need(score == row["task_success"], row["run"])
        counts["episodes"] += 1
        if row["arm"] != "adaptive":
            continue
        first = next((e for e in lines(p / "events.jsonl") if e["kind"] == "release_alert"), None)
        if first:
            n = next(i + 1 for i, s in enumerate(samples) if s["t"] == first["timestamp"])
            before = placed(frames[:n], samples[:n])
            alerts.append(
                dict(
                    case=row["case"],
                    seed=row["seed"],
                    time=first["timestamp"],
                    before=before,
                    after=score,
                    extra_s=row["duration"] - first["timestamp"],
                )
            )
        else:
            before = score
        outcomes[row["case"], row["seed"]] = before
    return dict(
        **counts,
        alerts=alerts,
        adaptive_prefix_success=sum(outcomes.values()),
        seal=sha(d / "seal.json"),
        script=sha(Path(__file__)),
        **revision(),
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "sensitivity")
    print(out, flush=True)
    result = verify(ROOT / sys.argv[1])
    write_json(out / "scores.json", result)
    print({k: v for k, v in result.items() if k != "alerts"})
    print(Counter((v["case"], v["before"], v["after"]) for v in result["alerts"]))
