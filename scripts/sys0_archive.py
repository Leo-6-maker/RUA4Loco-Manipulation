"""Seal the complete hand-aware Studio replay and independent native summary."""

import csv
import sys

import numpy as np
from check_e005 import lines, need, read, sha
from review_sys0 import hand
from sys0_bench import ROOT

from rua.evaluation.record import run_dir, write_json
from rua.harness.sys0 import evidence
from rua.studio.archive import inspect_run


def pack(out, review):
    directory = ROOT / "review" / review
    info = read(directory / "result.json")
    key = info["run"]
    folder = ROOT / "runs" / key
    model = read(folder / "manifest.json")["sys0"]
    for name, value in read(folder / "hashes.json").items():
        need(sha(folder / name) == value, name)
    need(sha(directory / "full.bin") == info["codec"], "v2")
    doc = inspect_run(folder)
    h = hand(folder)
    raw = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    frames = lines(directory / "frames.jsonl")
    for f in frames:
        i = np.searchsorted(raw[:, 0], f["wall"])
        need(
            f["model"] == model["model"] and f["q"] == h[i, 16:43].tolist() and f["gap"] == h[i, 7],
            "replay",
        )
    stages = ["张开", "闭合", "再次张开"]
    times = {}
    events = lines(folder / "ros.jsonl")
    for t, k, v in events:
        if k == "phase":
            times[v] = t
        if k == "hand_sent":
            name = stages[v["seq"] - 1]
            doc["events"][name + " · 请求"] = t
        if k == "hand_effect":
            doc["events"][name + " · 到位"] = v[0]
    doc["events"]["start"] = times["R1_drift"]
    doc["reason"] = "仅空载预检。未授权负载或机械臂轨迹。"
    stats = read(folder / "metrics.json")
    hold = stats["hold"]
    checks = stats["v1"]["B_hold"]
    final = checks.pop("final")
    enabled = {info["stage"]: info["unloaded_pass"]}
    skills = {
        "stand": evidence(
            True,
            bool(checks["counts"][2]),
            checks["qualified"],
            info["support"]["b_supported"] == info["support"]["b_total"],
            info["unloaded_pass"],
        )
    }
    for x, label in zip(info["hand"], ["open", "close", "reopen"], strict=False):
        skills[label] = evidence(
            True, bool(x["seq"]), True, x["pass_effect"], x["settled_s"] >= 0.15
        )
    skills["loaded_grasp"] = evidence(False, None, None, None, None)
    trace = h[(h[:, 0] >= times["B_hold"]) & (h[:, 0] < times["E_cancel"])]
    validation = np.abs(0.001048 + trace[:, 41] + trace[:, 42] - trace[:, 7])
    flags = dict(
        supported=info["support"],
        loaded=info["loaded"],
        intrusions=stats["v1"]["interventions"],
        hand_fk_error_mm=float(1000 * max(validation)),
        grip_speed_m_s=float(abs(trace[:, 67:69]).max()),
        grip_force_N=float(abs(trace[:, 107:109]).max()),
        hold_peak_mm=hold["from_ack"]["peak_mm"],
        hold_arm_last_rad=hold["last_s"]["arm_rad"],
        ack_ms=hold["latency_ms"],
        old_stopped=hold["strict"],
        phase_wall=times,
        arm_at_B=final["arm"],
        usable=enabled,
    )
    phases = ["B_hold", "R1_drift", "E_cancel", "E_hold", "end"]
    labels = [
        (t, k, v)
        for t, k, v in events
        if k in ("hand_sent", "hand_effect", "hand_seen") or (k == "phase" and v in phases)
    ]
    event_table = []
    for t, k, v in labels:
        if k in ("hand_seen", "hand_effect"):
            i = int(np.searchsorted(h[:, 0], v[0]))
            need(h[i, 0] == v[0] and h[i, 4] == v[4], "unmatched readback")
        else:
            i = max(0, int(np.searchsorted(h[:, 0], t, side="right")) - 1)
        event_table.append(
            dict(
                event=v if k == "phase" else k,
                wall=t,
                sampled_wall=h[i, 0],
                request_seq=v["seq"] if k == "hand_sent" else None,
                requested_mm=1000 * v["gap"] if k == "hand_sent" else None,
                sim=h[i, 1],
                seq=int(h[i, 4]),
                opening_mm=1000 * h[i, 7],
                target_mm=1000 * (0.001048 + 2 * h[i, 5]),
            )
        )
    summary = dict(
        run=key,
        review=review,
        model=model["model"],
        frozen=sha(folder / "hashes.json"),
        frames=len(frames),
        B=checks,
        events=event_table,
        actual=flags,
        skills=skills,
        hand=info["hand"],
        C={k: v for k, v in info["C"].items() if k not in ("previous", "preview")},
        F=info.get("F"),
    )
    write_json(out / (key + ".json"), doc)
    return summary, dict(
        file=review,
        stage=info["stage"],
        hand_model=model["model"],
        bench=model["bench"],
        valid=info["unloaded_pass"],
        frames=sha(directory / "frames.jsonl"),
        events=sha(out / (key + ".json")),
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "archive")
    print(out, flush=True)
    sessions = []
    index = {}
    for item in sys.argv[1:]:
        summary, entry = pack(out, item)
        sessions.append(summary)
        index[summary["run"]] = entry
    with (out / "events.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["run", *sessions[0]["events"][0]], lineterminator="\n")
        w.writeheader()
        for s in sessions:
            for e in s["events"]:
                w.writerow(dict(run=s["run"], **e))
    write_json(out / "summary.json", sessions)
    write_json(out / "index.json", index)
    print(sha(out / "index.json"))
