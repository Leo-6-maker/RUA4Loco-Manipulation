"""Independent FK replay for the evidence chain. Only reads recorded signals."""

import math
from pathlib import Path

import mujoco as mj
import numpy as np
from r7_common import WS, lines, require, rows, sha, write
from r16_baseline import ROOT

from rua.evaluation.r1 import eligible, read_trial
from rua.harness.continuous import angle, cancellation, physical
from rua.studio.native import SCENE, NativeModel


def local_position(f):
    m = f["mount"]
    mat = np.empty(9)
    mj.mju_quat2Mat(mat, np.array([m[6], *m[3:6]]))
    return mat.reshape((3, 3)).T @ (np.array(f["tcp"][:3]) - m[:3])


def summarize(folder):
    report, frames = read_trial(folder, NativeModel(WS / SCENE))
    ev = lines(folder / "ros.jsonl")
    hold = report["hold"]
    ack = hold["confirmation"]
    last = hold["last_observed_application"]["arm_applied"]
    curves = []
    effects = []
    for r in report["motion"]:
        end = next(t for t, k, v in ev if t > r["send"] and k == "phase")
        samples = [f for f in frames if r["solver"] <= f["wall"] < end and eligible(f)]
        require(len(samples) == r["n_valid"] > 1, "active coverage")
        first, final = samples[0], samples[-1]
        seconds = final["wall"] - first["wall"]
        prior = [f for f in frames if f["skill"] == "B_hold"]
        prior = [f for f in prior if f["wall"] >= prior[-1]["wall"] - seconds]
        sign = math.copysign(1, r["request_mm"])
        z = (final["tcp"][2] - first["tcp"][2]) * sign
        e = r["eef"]["available"]
        name = "C" if sign > 0 else "E"
        for f in samples:
            curves.append(
                dict(
                    path=name,
                    wall_s=f["wall"],
                    controller_s=f["controller_time"],
                    sim_s=f["t"],
                    tcp_z=f["tcp"][2],
                    desired_z=f["desired_pose"][2],
                    mount_z=f["mount"][2],
                    in_mount_z=local_position(f)[2],
                    absolute_m=math.dist(f["tcp"][:3], f["desired_pose"][:3]),
                    response_rad=angle(first["tcp"][3:], f["tcp"][3:]),
                    world_signed_m=sign * (f["tcp"][2] - first["tcp"][2]),
                )
            )
        require(abs(z * 1000 - r["from_valid"]["projected_mm"]) < 1e-8, "FK")

        # Bracket mode transitions with actual controller stamps. Never add
        # a wall-time interval to a controller epoch.
        def bracket(ts):
            return [
                next(f["controller_time"] for f in reversed(frames) if f["wall"] <= ts),
                next(f["controller_time"] for f in frames if f["wall"] >= ts),
            ]

        active_stop = bool(
            sign < 0
            and r["activity"]
            and r["complete"]
            and last is not None
            and hold["strict"] == "PASS"
            and last <= ack
            and hold["request"] < ack
            and r["duration_s"] < 2.5
            and cancellation(
                r["epoch"],
                r["epoch"] + 2.5,
                bracket(hold["request"])[0],
                bracket(ack)[1],
                bracket(last)[0],
                hold["last_s"]["arm_rad"],
            )
        )
        effects.append(
            dict(
                scope="HISTORICAL_ONLY",
                run=folder.name,
                phase=name,
                start=first["wall"],
                stop=final["wall"],
                active_samples=len(samples),
                windows=r["unique_targets"],
                matches=r["matches"],
                admitted_r16=False,
                raw_status=r["status"],
                signed_mm=z * 1000,
                mount_z_mm=1000 * (final["mount"][2] - first["mount"][2]),
                local_z_mm=1000 * (local_position(final)[2] - local_position(first)[2]),
                orientation_rad=angle(first["tcp"][3:], final["tcp"][3:]),
                terminal_error_mm=1000 * math.dist(final["tcp"][:3], final["desired_pose"][:3]),
                hold_signed_mm=1000 * sign * (prior[-1]["tcp"][2] - prior[0]["tcp"][2]),
                matched_hold_s=prior[-1]["wall"] - prior[0]["wall"],
                duration_s=seconds,
                rms_mm=e["rms_mm"],
                peak_mm=e["peak_mm"],
                independent_C=physical(
                    z,
                    e["rms_mm"] / 1000,
                    e["peak_mm"] / 1000,
                    sign > 0
                    and r["complete"]
                    and r["coverage_valid"] == 1
                    and r["duration_s"] >= 3.5
                    and r["activity"],
                )
                if sign > 0
                else "NA",
                stop_clock_bracket=bracket(hold["request"]) if sign < 0 else "NA",
                hold_clock_bracket=bracket(ack) if sign < 0 else "NA",
                historical_mode_stop=active_stop if sign < 0 else "NA",
                selected_policy="UNKNOWN",
            )
        )
    return effects, curves, hold, report["motion"]


if __name__ == "__main__":
    path = next(Path("../rua-loco-mani/outputs/E003").glob("*f1c29700"))
    data, series, hold, moves = summarize(path)
    rows(ROOT / "effects_history.csv", data)
    rows(ROOT / "trajectory_history.csv", series)
    write(
        ROOT / "history.json",
        dict(
            files={k: sha(path / k) for k in ("manifest.json", "sim.bin", "ros.jsonl", "wbc.log")},
            hold=hold,
            motion=moves,
            scope="E003 only",
        ),
    )
    print(data)
