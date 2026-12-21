"""Compact per-run evidence tables. Raw streams and process logs stay local."""

import argparse
import csv
import json
from pathlib import Path

from rua.studio.native import digest


def row(r, home):
    folder = home / "runs" / r["run"]
    win = home / "windows" / (r["run"] + ".json")
    out = dict(
        id=r["run"][-8:],
        run=r["run"],
        sha=r["git_commit"],
        phase=r["block"],
        slot=r["index"],
        condition=r["label"],
        mode=r["runner_mode"],
        build=r["build_id"],
        technical=r["technical"],
        evidence=r["evidence"],
        control=r["physical"],
        task="UNVERIFIED",
        result=r["status"],
        reason=" | ".join(r.get("failure", {}).get("termination", [])),
        manifest=digest(folder / "manifest.json"),
        hashes=r["hashes"],
        ui_log=digest(win) if win.exists() else None,
    )
    chain = r.get("chain") or {}
    out["chain"] = chain.get("class")
    out.update({"ms_" + k: v for k, v in chain.get("ms", {}).items()})
    out.update(r["display"])
    if r.get("ui"):
        u = r["ui"]
        out.update(
            {
                k: u.get(k)
                for k in [
                    "ui_cpu",
                    "ui_rss_mib",
                    "moves",
                    "renders",
                    "received",
                    "freezes",
                    "unique",
                    "skips",
                    "first",
                    "last",
                    "power",
                ]
            }
        )
        out.update({"paint_ms_" + k: v for k, v in u.get("interval_ms", {}).items()})
        out["last_seq"] = json.loads(win.read_text()).get("terminal", {}).get("frame_seq")
    if r.get("B"):
        for key, value in zip(
            ["rl_returns", "arm_received", "arm_applied", "base_applied", "coast"],
            r["B"]["counts"],
            strict=True,
        ):
            out["B_" + key] = value
    if not r["hold"]:
        if r.get("B"):
            out.update(
                {
                    k: r["B"][k]
                    for k in [
                        "rtf",
                        "physics_hz",
                        "control_hz",
                        "rl_hz",
                        "policy_hz",
                        "cpu_cores",
                        "peak_rss_mib",
                        "tcp_drift_mm",
                    ]
                }
            )
            out["prefix_only"] = True
            out["control_samples"] = r["layers"]["native_count"]
            out["missing_native"] = r["layers"]["cycles"] - out["control_samples"]
            for key, stats in r["layers"]["intervals_ms"].items():
                out.update({key + "_ms_" + k: v for k, v in stats.items()})
        return out
    h = r["hold"]
    out.update(
        {
            k: r["B"][k]
            for k in [
                "rtf",
                "physics_hz",
                "control_hz",
                "rl_hz",
                "policy_hz",
                "cpu_cores",
                "peak_rss_mib",
                "tcp_drift_mm",
                "run_cpu",
                "run_peak_mib",
            ]
        }
    )
    out.update(
        hold_ms=h["latency_ms"],
        joint_rad=h["from_ack"]["arm_rad"],
        tail_rad=h["last_s"]["arm_rad"],
        new_arm=h["after_ack"]["arm_applied"],
        new_base=h["after_ack"]["base_applied"],
    )
    for k in ["peak_mm", "net_mm", "path_mm", "residual_mm"]:
        out["hold_" + k] = h["from_ack"][k]
    for i, label in enumerate(["mount", "rotation", "arm"]):
        for j, axis in enumerate("xyz"):
            out["hold_" + label + "_" + axis + "_mm"] = h["from_ack"]["components_mm"][i][j]
    for i, axis in enumerate("xyz"):
        out["d" + axis + "_mm"] = r["response"]["dxyz_mm"][i]
    out.update({k: v for k, v in r["response"].items() if k != "dxyz_mm"})
    if r["layers"]:
        lrs = r["layers"]
        for k in [
            "rows",
            "possible",
            "solver_matches",
            "control_samples",
            "missing_native",
            "clamps",
            "ctrl_at_limit",
        ]:
            out[k] = lrs[k]
        for key, stats in lrs["intervals_ms"].items():
            out.update({key + "_ms_" + k: v for k, v in stats.items()})
    if r.get("tracking"):
        m = r["tracking"]
        out.update(
            {
                k: m[k]
                for k in [
                    "request_mm",
                    "duration_s",
                    "previous_to_first_mm",
                    "coverage_path",
                    "coverage_valid",
                ]
            }
        )
        for key in ["available", "last_s"]:
            for k in ["rms_mm", "peak_mm", "end_mm"]:
                out[key + "_" + k] = m[key][k]
        for k in ["from_send", "from_valid"]:
            out[k + "_projection_mm"] = m[k]["projected_mm"]
        d = r.get("detail", {})
        for k in [
            "selected_n",
            "past_window_n",
            "inside_window_n",
            "applied_n",
            "preview_match_max_rad",
            "angle_switch_deg",
        ]:
            out[k] = d.get(k)
        out.update({"send_to_" + k + "_ms": v for k, v in d.get("markers_ms", {}).items()})
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("summary", type=Path)
    p.add_argument("out", type=Path)
    a = p.parse_args()
    home = a.summary.resolve().parents[2]
    records = json.loads(a.summary.read_text())["rows"]
    rows = [row(r, home) for r in records]
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with a.out.open("x", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow({k: round(v, 7) if isinstance(v, float) else v for k, v in r.items()})


if __name__ == "__main__":
    main()
