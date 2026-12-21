"""Recompute native attribution and Windows overhead, without touching a run directory."""

import argparse
import itertools
import json
from pathlib import Path

import numpy as np
from audit_e003_r2 import check, distance, geometry, lag, pose

from rua.evaluation.r1 import ROOT, angles, percentiles, trace
from rua.evaluation.r2 import table
from rua.evaluation.record import run_dir, write_json
from rua.studio.native import SCENE, NativeModel, digest


def read(file):
    return json.loads(file.read_text())


def inspect_failure(folder):
    events = [json.loads(x) for x in (folder / "ros.jsonl").read_text().splitlines()]
    result = dict(
        termination=[v for _, k, v in events if k == "abort_cause"],
        exit=[v for _, k, v in events if k == "exit"],
        sent=sum(k == "send" for _, k, v in events),
        keys=[[t, v] for t, k, v in events if k == "key"],
        modes=[[t, v] for t, k, v in events if k == "mode"],
    )
    phases = {v: t for t, k, v in events if k == "phase"}
    if "B_hold" in phases:
        for name in ["ee", "odom"]:
            start = phases["B_hold"]
            end = min((t for t in phases.values() if t > start), default=events[-1][0])
            rows = [
                [t, *((v[1] if name == "ee" else v)[:3])]
                for t, k, v in events
                if k == name and t < end
            ]
            s = np.array(
                [
                    next(x for x in reversed(rows) if x[0] < start),
                    *[x for x in rows if x[0] >= start],
                ]
            )
            d = np.linalg.norm(s[:, 1:] - s[0, 1:], axis=1)
            result[name] = dict(
                n=len(s) - 1,
                z_span_mm=1000 * np.ptp(s[1:, 3]) if len(s) > 1 else None,
                peak_mm=1000 * max(d),
                after_s=s[np.argmax(d), 0] - start,
                end_mm=d[-1] * 1000,
            )
    path = folder / "sim2.bin"
    if path.exists():
        rows = np.memmap(path, dtype="<f8", mode="r").reshape(-1, 88)
        result["overflow"] = bool(rows[0, 0])
        ix = np.where(rows[:, 3] == 1)[0]
        if len(ix):
            result["last_callback"] = rows[ix[-1] - 3 : ix[-1] + 9, :8].tolist()
    return result


def diagnostic(folder, model, r):
    _, sim, events, fs = trace(folder, model)
    b = [f for f in fs if f["skill"] == "B_hold"]
    ac = np.array([[t, *v] for t, k, v in events if k == "ac"])
    raw = table(folder, "sim2")
    q = raw[raw[:, 3] == 10]
    cutoff = r["hold"]["confirmation"]
    h = q[(q[:, 1] >= cutoff) & (q[:, 1] < r["hold"]["from_ack"]["end"])]
    result = dict(
        initial=pose(b[-1], sim),
        geometry=geometry(model, [f for f in b if f["wall"] > b[-1]["wall"] - 1], ac),
    )
    for name, part in [
        ("WBC", q[[f["idx"] for f in b if f["wall"] > b[-1]["wall"] - 1]]),
        ("HOLD", h[h[:, 1] >= h[-1, 1] - 1]),
    ]:
        p = part[:, 50:56] * (part[:, 8:14] - part[:, 20:26])
        d = part[:, 56:62] * (part[:, 14:20] - part[:, 26:32])
        result[name] = dict(
            command_range_rad=np.ptp(part[:, 8:14], axis=0).tolist(),
            error_mrad=(1000 * (part[:, 8:14] - part[:, 20:26])).mean(axis=0).tolist(),
            kp=part[0, 50:56].tolist(),
            kd=part[0, 56:62].tolist(),
            pd=(p + d).mean(axis=0).tolist(),
            control=part[:, 32:38].mean(axis=0).tolist(),
            unexplained_ctrl=(part[:, 32:38] - p - d).mean(axis=0).tolist(),
            force=part[:, 38:44].mean(axis=0).tolist(),
            bias=part[:, 44:50].mean(axis=0).tolist(),
            constraint=part[:, 62:68].mean(axis=0).tolist(),
        )
    result["hold_full_target_range"] = np.ptp(h[:, 8:14], axis=0).tolist()
    if not r.get("motion"):
        return result
    a = r["motion"][0]
    bridge = table(folder, "bridge")
    active = [f for f in fs if f["wall"] >= a["solver"] and f["skill"] == "R1_motion"]
    windows = {(round(w["epoch"], 7), round(w["end"], 7)) for w in a["windows"]}
    sel = [v for v in bridge if v[1] >= a["send"] and (round(v[74], 7), round(v[75], 7)) in windows]
    result["angle_switch_deg"] = angles(a["prior_reference"][3:7], a["windows"][0]["first"][3:7])
    result["switch_mm"] = (
        1000 * np.subtract(a["windows"][0]["first"][:3], a["prior_reference"][:3])
    ).tolist()
    result["lag"] = lag(active, ac)
    result["early"] = geometry(model, [f for f in active if f["wall"] < a["solver"] + 0.25], ac)
    if not sel:
        return result
    ids = {v[6] for v in sel}
    layers = [json.loads(line) for line in (folder / "layers.jsonl").read_text().splitlines()]
    applied = [item for item in layers if item["selected"] in ids and item["payload"]]
    if not applied:
        return result
    row = applied[0]
    result["selected_n"] = len(sel)
    result["inside_window_n"] = int(sum(v[74] <= v[5] <= v[75] for v in sel))
    result["past_window_n"] = int(sum(v[5] > v[75] for v in sel))
    result["preview_match_max_rad"] = float(
        np.max(np.abs(np.array([v[38:44] - v[56:62] for v in sel])))
    )
    result["applied_n"] = len(applied)
    result["markers_ms"] = {
        k: 1000 * (t - a["send"])
        for k, t in dict(
            planner=a["rx"], solver=a["solver"], selected=sel[0][1], applied=row["apply_s"]
        ).items()
    }
    prev = next(item for item in reversed(layers) if item["t"] < row["t"])
    result["first_step_mm"] = {
        k: (1000 * np.subtract(row[k], prev[k])).tolist()
        for k in ["target", "opt", "command", "applied", "tcp"]
    }
    result["aligned_mm"] = {}
    for k, t in dict(
        send=a["send"], solver=a["solver"], selected=sel[0][1], applied=row["apply_s"]
    ).items():
        start = next(f for f in fs if f["wall"] >= t)
        result["aligned_mm"][k] = (1000 * np.subtract(active[-1]["ee"], start["ee"])).tolist()
    return result


def ui(file, run):
    if not file.exists():
        return {}
    s = read(file)
    result = {
        k: s.get(k)
        for k in ("ui_cpu", "ui_rss_mib", "power", "temperature_c", "ui_error", "closed")
    }
    paints = s["paint"]
    result.update(moves=len(s["movement"]), renders=len(paints), received=len(s["received"]))
    if paints:
        times = np.diff([p[0] for p in paints]) * 1000
        result.update(
            interval_ms=percentiles(times),
            freezes=int(sum(times > 250)),
            sources=sorted({p[1][-8:] for p in paints}),
        )
        seq = [p[2] for p in paints if p[1] == run and p[2] is not None]
        if seq:
            result.update(
                first=seq[0],
                last=seq[-1],
                unique=len(set(seq)),
                skips=max(seq) - min(seq) + 1 - len(set(seq)),
            )
    return result


def analyze(folder, model):
    m = read(folder / "manifest.json")
    r = read(folder / "metrics.json")
    files = read(folder / "hashes.json")
    for name, h in files.items():
        if digest(folder / name) != h:
            raise ValueError(str(folder / name))
    a = {
        k: m[k]
        for k in [
            "git_commit",
            "git_dirty",
            "model",
            "runner_mode",
            "block",
            "condition",
            "index",
            "group",
            "build_id",
        ]
    }
    a.update(
        run=folder.name,
        hashes=digest(folder / "hashes.json"),
        **{
            k: r.get(k)
            for k in [
                "status",
                "display",
                "chain",
                "technical",
                "ready",
                "evidence",
                "physical",
                "exits",
                "response",
                "hold",
                "layers",
                "cancel_phase",
            ]
        },
    )
    a["label"] = m["group"] or m["condition"]
    a["block_id"] = (m["index"] - 1) // 5 + 1
    a["ui"] = ui(folder.parents[1] / "windows" / (folder.name + ".json"), folder.name)
    if a["technical"] != "PASS":
        a["failure"] = inspect_failure(folder)
        if m["group"] and a["chain"] and a["chain"].get("class") == "input_not_consumed":
            from rua.evaluation.native import assess
            from rua.evaluation.r2 import bands

            raw = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
            ev = [json.loads(s) for s in (folder / "ros.jsonl").read_text().splitlines()]
            phase = {v: t for t, k, v in ev if k == "phase"}
            b = raw[(raw[:, 0] >= phase["B_hold"]) & (raw[:, 0] < phase["R1_drift"])]
            before = assess(folder, model)["B_hold"]
            a["B"] = {k: v for k, v in before.items() if k != "final"}
            a["layers"] = {
                "intervals_ms": bands(b, ev),
                "native_count": len(raw),
                "cycles": a["chain"]["cycles"],
            }
            a["failure"]["application_span"] = (
                raw[-1, 4:6] - raw[raw[:, 0] >= a["chain"]["publish"]][0, 4:6]
            ).tolist()
        return a
    a["B"] = {k: v for k, v in r["v1"]["B_hold"].items() if k != "final"}
    a["B"]["run_cpu"] = r["v1"]["cpu_cores"]
    a["B"]["run_peak_mib"] = r["v1"]["peak_rss_mib"]
    if r["motion"]:
        v = r["motion"][0]
        a["tracking"] = {
            k: v[k]
            for k in (
                "request_mm",
                "previous_to_first_mm",
                "first_mm",
                "duration_s",
                "coverage_valid",
                "coverage_path",
                "from_send",
                "from_valid",
                "clocks",
                "activity",
            )
        }
        a["tracking"].update(
            {
                k: {j: v["eef"][k][j] for j in ("rms_mm", "peak_mm", "end_mm", "bias_xyz_mm")}
                for k in ["available", "last_s"]
            }
        )
    if not a["group"] and a["layers"] and a["block"] == "confirm":
        a["detail"] = diagnostic(folder, model, r)
    return a


def contrasts(rows):
    comparisons = []
    for i in [1, 2, 3]:
        group = {
            r["label"]: r
            for r in rows
            if r["block"] == "confirm" and r["block_id"] == i and r["ready"]
        }
        result = {"block": i, "valid": list(group)}
        if "A" in group or "B" in group or "C" in group:
            for left, right in ["BA", "CB", "DC", "EC"]:
                if left not in group or right not in group:
                    continue

                def measures(x):
                    return dict(
                        rtf=x["B"]["rtf"],
                        rl=x["B"]["rl_hz"],
                        control=x["B"]["control_hz"],
                        cpu=x["B"]["cpu_cores"],
                        rss=x["B"]["peak_rss_mib"],
                        p99=x["layers"]["intervals_ms"]["control"]["p99"],
                        tcp=x["B"]["tcp_drift_mm"],
                        ack=x["chain"]["ms"]["ack"],
                    )

                a, b = measures(group[left]), measures(group[right])
                result[left + "-" + right] = {k: a[k] - b[k] for k in a}
        else:
            if all(k in group for k in ("M0", "Z+", "Z-")):
                for name in ("solver", "send", "selected", "applied"):
                    z, p, n = [
                        group[k]["detail"]["aligned_mm"][name][2] for k in ("M0", "Z+", "Z-")
                    ]
                    result[name] = dict(
                        d0=z,
                        pos=p,
                        neg=n,
                        pos0=p - z,
                        neg0=n - z,
                        gain=(p - n) / 20,
                        common=(p + n) / 2,
                        residual=(p + n) / 2 - z,
                    )
        comparisons.append(result)
    return comparisons


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ws", type=Path)
    p.add_argument("experiment", choices=["E003-R2", "E003-S1"])
    args = p.parse_args()
    checks = check()
    if not all(checks.values()):
        raise ValueError("Archive integrity")
    home = ROOT / "outputs" / args.experiment
    folder = run_dir(home, "analysis")
    print(folder, flush=True)
    model = NativeModel(args.ws / SCENE)
    rows = []
    for path in sorted((home / "runs").glob("*/manifest.json")):
        a = analyze(path.parent, model)
        print(a["run"][-8:], a["block"], a["label"], a["status"], flush=True)
        rows.append(a)
    pairs = []
    active = [a for a in rows if a.get("detail")]
    for x, y in itertools.combinations(active, 2):
        pairs.append(
            dict(x=x["run"], y=y["run"], **distance(x["detail"]["initial"], y["detail"]["initial"]))
        )
    summary = dict(checked=len(checks), rows=rows, contrasts=contrasts(rows), pairs=pairs)
    write_json(folder / "summary.json", summary)


if __name__ == "__main__":
    main()
