"""Offline only. Check the single E003 +Z path against actual stationary R and M."""

import math
import sys
from pathlib import Path

from check_e005 import lines, need, read, sha
from sys0_bench import ROOT

from rua.evaluation.r1_request import request
from rua.evaluation.record import revision, run_dir, write_json

WS = Path("../wbc_mujoco_minimal")
PLANNER = WS / "install/lib/python3.12/site-packages"
sys.path.insert(0, str(PLANNER))


def evaluate(folder, out):
    from go2_x5_planning import ee_trajectory as ee

    spec = read(folder / "manifest.json")
    filename = Path(ee.__file__).resolve()
    need(sha(filename) == spec["inputs"][str(filename.relative_to(WS.resolve()))], "planner")
    events = lines(folder / "ros.jsonl")
    need(not any(k == "send" for t, k, v in events), "motion already published")
    pre = next(v for t, k, v in events if k == "precheck")
    measured = pre["actual"]
    target = pre["reference_window"][1][0]
    epoch = pre["controller"]
    layers = lines(folder / "layers.jsonl")
    need(all(v["payload"] and v["target"] == target[:3] for v in layers), "unstable or unmatched")
    result = dict(run=folder.name, layers=len(layers), planner=sha(filename))
    doc = request("C2")
    points = doc["ee"]["waypoints"]
    for p in points:
        p["position"] = [a + b for a, b in zip(target[:3], p["position"], strict=True)]
        p["quaternion_xyzw"] = target[3:7]
    doc["ee"]["frame"] = "world"
    for tag in ("installed", "keep_first"):
        obj = ee.TaskTrajectory.from_dict(doc).bind(ee.Pose.from_state(measured), None, epoch)
        if tag == "keep_first":
            obj.ee.start_pose = ee.Pose.from_state(target)
        windows = []
        for i in range(26):
            times, poses, _ = obj.window(epoch + 0.1 * i, 2.0, 0.05)
            windows.append([times, [v.as_state() for v in poses]])
        write_json(out / (folder.name + "_" + tag + ".json"), windows)
        all_pos = [v[:3] for _, a in windows for v in a]
        first, second = all_pos[:2]
        result[tag] = dict(
            previous_to_first_mm=1000 * math.dist(target[:3], first),
            first_step_mm=1000 * math.dist(first, second),
            measured_peak_mm=1000 * max(math.dist(measured[:3], p) for p in all_pos),
            from_R_mm=1000 * max(math.dist(target[:3], p) for p in all_pos),
            samples=len(all_pos),
        )
    need(result["keep_first"]["previous_to_first_mm"] < 1e-7, "continuity")
    result["eligible"] = False
    result["reason"] = (
        "Measured-origin path or unqualified orientation. No controller change or execution."
    )
    return result


if __name__ == "__main__":
    out = run_dir(ROOT, "path")
    print(out)
    write_json(out / "registration.json", dict(**revision(), source=sha(Path(__file__))))
    result = [evaluate(d, out) for d in sorted((ROOT / "runs").iterdir())]
    write_json(out / "result.json", result)
    print(result)
