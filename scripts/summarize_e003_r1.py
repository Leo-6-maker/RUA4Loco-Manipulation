"""Prepare a local R1 review summary. Only aggregate, non-trajectory fields leave outputs."""

import argparse
import json
from pathlib import Path

import numpy as np

from rua.evaluation.r1 import ROOT, counts, motion, restarts, trace
from rua.studio.native import SCENE, NativeModel, digest


def read(p):
    return json.loads(p.read_text())


def movement(v):
    return {
        k: v[k]
        for k in (
            "net_mm",
            "peak_mm",
            "path_mm",
            "net_xyz_mm",
            "arm_rad",
            "components_mm",
            "residual_mm",
        )
    }


def summary(r):
    h = r["hold"]
    b = r["v1"]["B_hold"]
    return dict(
        run=r["run"],
        condition=r.get("condition", r["trial"]),
        block=r.get("block", "legacy"),
        status=r.get("status"),
        task_success=None,
        technical_exits=r["v1"]["child_exits"],
        evidence=r.get("evidence"),
        physical=r.get("physical"),
        interventions=len(r["v1"]["interventions"]),
        startup=r["startup"],
        warnings_and_load=r["load"],
        B={
            k: b[k]
            for k in (
                "qualified",
                "rtf",
                "control_hz",
                "physics_hz",
                "rl_hz",
                "cpu_cores",
                "peak_rss_mib",
                "fk_vs_ros_p95_mm",
                "final_bias_mm",
                "tcp_drift_mm",
            )
        },
        B_clock=r["hold_clocks"],
        B_last_s=r["hold_bias"],
        full_rate=r["sim"],
        hold=dict(
            status=h["strict"],
            latency_ms=h["latency_ms"],
            after_ack=h["after_ack"],
            tail_counts=h["tail_counts"],
            stable_delay_ms=(h["first_stable_1s_start"] - h["confirmation"]) * 1000
            if h["first_stable_1s_start"]
            else None,
            last_applied_from_ack_ms={
                k: 1000 * (t - h["confirmation"]) if t else None
                for k, t in h["last_observed_application"].items()
            },
            **{k: movement(h[k]) for k in ("from_request", "from_ack", "last_s")},
        ),
        drift=movement(r["natural"]) if "natural" in r else None,
        cancel_phase_s=(r["cancel_phase"]["controller"] - r["cancel_phase"]["epoch"])
        if r.get("cancel_phase")
        else None,
        motion=[compact_motion(m) for m in r["motion"]],
    )


def compact_motion(m):
    return dict(
        **{
            k: m[k]
            for k in (
                "selected_id",
                "unique_targets",
                "matches",
                "complete",
                "rx_age_ms",
                "solver_age_ms",
                "first_mm",
                "first_ms",
                "first_elapsed_at_solver",
                "first_actual_mm",
                "first_actual_n",
                "first_wire_offset_mm",
                "prior_error_mm",
                "initial_over_peak",
                "previous_to_first_mm",
                "request_mm",
                "duration_s",
                "clocks",
                "coverage_available",
                "coverage_valid",
                "coverage_path",
                "n_total",
                "n_valid",
                "applied",
                "tracking",
                "activity",
            )
        },
        delay_ms={k: 1000 * (m[k] - m["send"]) for k in ("rx", "solver")},
        projection_mm={
            key: m[key]["projected_mm"]
            for key in ("from_send", "from_rx", "from_solver", "from_valid")
        },
        mount_xyz_mm=m["from_valid"]["mount_xyz_mm"],
        tcp_xyz_mm=m["from_valid"]["tcp_xyz_mm"],
        segments={k: v for k, v in m["eef"].items() if k != "available"},
    )


def command_gap(folder):
    """Last causal arm command vs simulation q in each final second. No command ID implied."""
    raw = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    events = [json.loads(line) for line in (folder / "ros.jsonl").read_text().splitlines()]
    phases = {v: t for t, k, v in events if k == "phase"}
    cmd = np.array([[t, *v] for t, k, v in events if k == "ac"])
    gaps = {}
    for key in ("B_hold", "R1_motion", "C_track", "G_base"):
        if key not in phases:
            continue
        end = min(t for t in phases.values() if t > phases[key])
        rows = raw[(raw[:, 0] >= max(end - 1, phases[key])) & (raw[:, 0] < end)]
        if end - phases[key] < 1 or len(rows) < 2 or not len(cmd):
            continue
        idx = np.searchsorted(cmd[:, 0], rows[:, 0], side="right") - 1
        if min(idx) < 0:
            continue
        gaps[key] = dict(
            mean_mrad=(1000 * (cmd[idx, 1:] - rows[:, 26:])).mean(axis=0).tolist(),
            max_age_ms=float(max(rows[:, 0] - cmd[idx, 0]) * 1000),
            n=len(rows),
        )
    return gaps


def interrupted(folder, model):
    _, sim, ev, frames = trace(folder, model)
    stop = next(t for t, k, v in ev if k == "key" and v == "2")
    tail = sim[sim[:, 0] >= stop]
    phase = {v: t for t, k, v in ev if k == "phase"}
    sends = [x for x in ev if x[1] == "send"]
    return dict(
        mode_feedback=[v for t, k, v in ev if k == "mode"],
        child_exits=[v for t, k, v in ev if k == "exit"],
        tail_observed_s=float(tail[-1, 0] - stop),
        after_request=counts(tail),
        applied_at_last_time=bool(np.any(tail[-1, 4:6] > tail[-2, 4:6])),
        before_timeout=[
            compact_motion(motion(sim, frames, ev, x, phase["E_cancel"])) for x in sends
        ],
        ack="UNVERIFIED",
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("offline", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("workspace", type=Path)
    args = p.parse_args()
    model = NativeModel(args.workspace / SCENE)
    audit = read(args.offline / "audit.json")
    before = read(args.offline / "before.json")
    if (
        not audit["unchanged"]
        or audit["failed"]
        or not all(digest(ROOT / p) == r["expected"] for p, r in before.items())
    ):
        raise ValueError("Historical evidence changed")
    old = []
    for f in sorted(args.offline.glob("20*.json")):
        r = read(f)
        row = summary(r)
        row["same_v1"] = r["same_v1"]
        row["preview"] = {
            name: {k: v[k] for k in ("first_mm", "ee_m", "base_m", "windows")}
            for name, v in r.get("preview", {}).items()
        }
        row["arm_cmd_minus_q"] = command_gap(ROOT / "outputs/E003" / r["run"])
        old.append(row)
    new = []
    groups = {}
    for f in sorted((ROOT / "outputs/E003-R1/runs").glob("*/manifest.json")):
        m = read(f)
        directory = f.parent
        hashes = read(directory / "hashes.json")
        if not all(digest(directory / p) == h for p, h in hashes.items()):
            raise ValueError("Changed run")
        r = read(directory / "metrics.json")
        row = (
            summary(r)
            if r.get("ready")
            else dict(run=r["run"], status=r["status"], condition=m["condition"], block=m["block"])
        )
        if not r.get("ready"):
            row["interruption"] = interrupted(directory, model)
        row.update(
            git=m["git_commit"],
            dirty=m["git_dirty"],
            raw_hashes=hashes,
            process=read(directory / "exit.json")["returncode"],
        )
        row["arm_cmd_minus_q"] = command_gap(directory)
        if r.get("motion"):
            first = r["motion"][0]
            _, _, _, frames = trace(directory, model)
            samples = [
                f for f in frames if f["skill"] == "R1_motion" and f["wall"] >= first["solver"]
            ]
            z0 = first["windows"][0]["first"][2]
            low = min(samples, key=lambda f: f["ee"][2])
            row["bound_z"] = dict(
                min_mm=1000 * (low["ee"][2] - z0),
                time_s=low["controller_time"] - first["epoch"],
                end_mm=1000 * (samples[-1]["ee"][2] - z0),
            )
        new.append(row)
        if r.get("ready") and m["block"].startswith("confirm"):
            groups.setdefault(m["condition"], []).append(r)
    data = dict(
        audit=args.offline.name,
        offline_revision=audit["git_commit"],
        verified_before_after=len(before),
        config=m["code"]["configs/experiments/E003-R1.json"],
        v1=m["protocol"]["limits_sha256"],
        model=m["model"],
        native_build=m["native_build"],
        inputs=m["inputs"],
        legacy=old,
        legacy_cold=read(args.offline / "cold.json")["pairs"],
        runs=new,
        within_condition={k: restarts(v) for k, v in groups.items()},
    )

    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items()}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return round(v, 7) if isinstance(v, float) else v

    with args.out.open("x", encoding="utf-8") as fh:
        json.dump(clean(data), fh, indent=2, allow_nan=False)
        fh.write("\n")


if __name__ == "__main__":
    main()
