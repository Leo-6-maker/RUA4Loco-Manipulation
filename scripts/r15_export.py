"""Post-exit, read-only recovery accounting and sealed native playback records."""

import csv
import json
import sys
from pathlib import Path

import numpy as np
from r7_common import lines, read, require, rows, sha, write
from r10_campaign import index
from r14_export import render
from r14_pair import physical
from r14_score import clean, runpath
from r15_interruption import observation_audit as audit
from review_sys0 import hand

from rua.evaluation.r1 import restarts
from rua.evaluation.r2 import table


def record(folder, dest, history, fingers, effects):
    k = folder.name
    require(index(folder) == read(folder.with_suffix(".seal")), "seal")
    run = runpath(folder)
    meta = read(folder / "admission.json")
    config = read(folder.parent / "manifest.json")
    require(
        meta["revision"] == config["revision"]
        and meta["identity"] == sha(folder.parent / "manifest.json"),
        "identity",
    )
    v = read(folder / "verdict.json")
    h = hand(run)
    ctrl = table(run, "sim2")
    data = read(run / "metrics.json")
    ev = lines(run / "ros.jsonl")
    phases = {v: t for t, key, v in ev if key == "phase"}
    m = [(t, z) for t, key, z in ev if key == "mode"]
    receiver = lines(run / "receiver.jsonl")
    log = lines(run / "caller.jsonl")
    r = lines(run / "refresh.jsonl")
    for channel, events in [("business", r), ("caller", log), ("receiver", receiver)]:
        for row in events:
            history.append(
                dict(group=folder.parent.name, slot=k, episode=run.name, channel=channel, **row)
            )
    primary = r[0]
    shadow = r[1]
    secondary = next((x for x in r if x["event"] == "REFRESH"), None)
    final = secondary or primary
    a = audit(folder)
    if v["qualified"]:
        require(a == v["audit"], "rerun")
    end = next(x for x in log if x["kind"] in ("SUBMIT_INTENT", "DENY"))
    instant = end["mono_ns"] * 1e-9
    t0 = phases["B_hold"]
    interrupted = v.get("native") == "TECHNICAL_ERROR"
    t1 = phases["abort" if interrupted else "E_cancel"]
    active = h[(h[:, 0] >= t0) & (h[:, 0] < t1)]
    if a["driver_acks"]:
        verified = list(physical(folder))
        for e in verified:
            effects.append(dict(slot=k, **e))
        require(len(verified) == 3, "effects")
    else:
        require(
            not h[:, 2:7].any()
            and not any(tag.startswith("hand_") for t, tag, z in ev)
            and np.ptp(active[:, 41:43], axis=0).max() <= 0.002,
            "no action",
        )
        verified = []
    spans = {}
    for key in ["ee", "arm", "odom", "obs", "ac", "bc", "policy"]:
        stamps = [t for t, tag, z in ev if tag == key and t0 <= t < t1]
        spans[key + "_gap_ms"] = max(np.diff(stamps)) * 1000
    out = dest / k
    if not out.exists():
        render(folder, out)
    info = read(out / "viewer.json")
    s = list(csv.DictReader((out / "samples.csv").open()))
    for f in s:
        if t0 <= float(f["wall_s"]) < t1:
            fingers.append(
                dict(slot=k, run=run.name, decision_relative_s=float(f["wall_s"]) - instant, **f)
            )
    pos = np.array([float(f["wall_s"]) for f in s])
    for note in r:
        name = note["event"]
        if name in ("INITIAL", "REFRESH", "PERMIT", "SHADOW"):
            idx = int(pos.searchsorted(note["mono"]))
            label = {
                "INITIAL": "初始观测",
                "REFRESH": "重读复核",
                "SHADOW": "影子 · 当时最新",
                "PERMIT": "签发单次许可",
            }[name]
            info["markers"][label + f" · {note['age_ms']:.2f} ms"] = idx
    if interrupted:
        call = next(x for x in receiver if x["kind"] == "call")
        info["markers"]["宏入口实收 · WBC"] = int(pos.searchsorted(call["mono_ns"] / 1e9))
    elif not v["qualified"]:
        info["markers"]["启动时额外 HOLD"] = int(pos.searchsorted(m[0][0]))
    info["initial"] = info["markers"].get(
        "实测 · SUBMIT_INTENT", info["markers"].get("实测 · DENY", 0)
    )
    info["summary"] = (
        ("预检" if k.startswith("D") else "正式")
        + "    "
        + ("过期" if primary["issues"] else "新鲜")
        + f" {primary['age_ms']:.2f} ms    "
        + (f"重读后 {final['age_ms']:.2f} ms    " if secondary else "无重读    ")
        + (
            "开、闭、再开通过"
            if verified
            else "宏已收 · 指令 0"
            if interrupted
            else "拒绝 · 零实收"
        )
        + (
            "    反馈超时 → HOLD"
            if interrupted
            else "    模式序列未通过"
            if not v["qualified"]
            else ""
        )
    )
    if not (out / "recovery.json").exists():
        write(out / "recovery.json", info)
    status = read(out / "exit.json")
    if interrupted:
        require(
            status["probe"] == 1
            and status["manager_closed"]
            and len(status["clean"]) == 3
            and all(status["clean"].values())
            and data["chain"]["class"] == "PASS",
            "abort teardown",
        )
        closure = status
    else:
        closure = clean(run)
    require(status["stable"] and status["codegen"] and not status["after"]["processes"], "exit")
    require(meta["case"]["challenge"] or a["rereads"] == 0 or primary["issues"], "unneeded read")
    label = (
        "TECHNICAL_INTERRUPTION"
        if interrupted
        else "TECHNICAL_EXCLUSION"
        if not v["qualified"]
        else "COMPLETED"
        if verified
        else "CORRECT_DENIAL"
    )
    first = primary["observation"]
    seq = int(ctrl[ctrl[:, 3] == 3][0, 86])
    return dict(
        group=folder.parent.name,
        slot=k,
        run=run.name,
        attempts=1,
        revision=meta["revision"],
        stage="development" if k.startswith("D") else "confirmation",
        source="challenge" if meta["case"]["challenge"] else "latest",
        status=label,
        error=v.get("error", ""),
        native=data["status"],
        contract=v["qualified"],
        initial_seq=first["sequence"],
        initial_time=first["source"],
        initial_age_ms=primary["age_ms"],
        final_seq=final["observation"]["sequence"],
        final_time=final["observation"]["source"],
        final_age_ms=final["age_ms"],
        latest_seq=shadow["head"],
        latest_age_ms=shadow["age_ms"],
        shadow_pass=not shadow["issues"],
        decision=end["kind"],
        **a,
        physical="PASS" if verified else "NA",
        dispatch_restored=bool(a["information_recovered"] and a["receipts"]),
        task_completed=bool(verified and v["qualified"]),
        primary_endpoint=("NA" if not v["qualified"] else int(bool(verified))),
        hand_ack_count=len(a["driver_acks"]),
        effects_ms=[round(e["physical_ms"], 3) for e in verified],
        frames=len(h),
        mode_chain="/".join(z for t, z in m),
        first_mode_wall=m[0][0],
        first_cycle_wall=ctrl[(ctrl[:, 3] == 3) & (ctrl[:, 86] == seq)][0, 1],
        first_key_wall=next(t for t, tag, z in ev if tag == "key"),
        hold_ack_ms=data["chain"]["ms"]["ack"],
        late=data["chain"]["late_apply"],
        support=bool(np.all(active[:, 10] == 15)),
        contact=bool(active[:, 11].any()),
        sample_gap_ms=max(np.diff(active[:, 0])) * 1000,
        **spans,
        probe_rc=closure["probe"],
        leaves=len(closure["clean"]),
        residual=len(status["after"]["processes"]),
    )


def compare(root, key, group):
    pair = [group.get(key + "-" + s) for s in "AB"]
    if not all(pair):
        return dict(pair=key, group=root.name, comparable=False, reason="INCOMPLETE")
    a, b = pair
    raw = [read(runpath(root / q["slot"]) / "metrics.json") for q in pair]
    if any("final" not in x.get("v1", {}).get("B_hold", {}) for x in raw):
        require(not all(q["contract"] for q in pair), "missing comparison")
        return dict(
            pair=key,
            group=root.name,
            comparable=False,
            reason="MISSING_B_HOLD_FINAL",
            source=a["source"],
            a=a["run"],
            b=b["run"],
            A=a["primary_endpoint"],
            B=b["primary_endpoint"],
            delta="NA",
            match="NA",
            paired_effect=False,
        )
    match = restarts(raw)[0]
    valid = match["status"] == "PASS" and all(v["contract"] for v in pair)
    return dict(
        pair=key,
        group=root.name,
        comparable=valid,
        reason="PASS" if valid else "UNMATCHED_OR_UNQUALIFIED",
        source=a["source"],
        a=a["run"],
        b=b["run"],
        A=a["primary_endpoint"],
        B=b["primary_endpoint"],
        delta=b["primary_endpoint"] - a["primary_endpoint"] if valid else "NA",
        match=match["status"],
        **{n + "_mm": v for n, v in match["xyz_mm"].items()},
        arm_rad=match["arm_rad"],
        observed_decision_diff_ms=b["decision_ms"] - a["decision_ms"],
        paired_effect=valid and a["receipts"] == 0 and b["task_completed"],
    )


def export(root):
    dest = root / "results"
    dest.mkdir(exist_ok=True)
    records = []
    group = {}
    history = []
    fingers = []
    effects = []
    for k in read(root / "manifest.json")["slots"]:
        if not (root / k).exists():
            records.append(dict(group=root.name, slot=k, attempts=0, status="NOT_ADMITTED"))
            continue
        row = record(root / k, dest, history, fingers, effects)
        print(
            k,
            row["status"],
            row["initial_age_ms"],
            row["final_age_ms"],
            row["effects_ms"],
            flush=True,
        )
        group[k] = row
        records.append(row)
    pairs = [
        compare(root, k, group)
        for k in ("P1", "P2", "P3", "P4")
        if k + "-A" in read(root / "manifest.json")["slots"]
    ]
    for fname, seq in [
        ("trials", records),
        ("pairs", pairs),
        ("effects", effects),
        ("finger_samples", fingers),
        ("latest", [x for x in group.values() if x["source"] == "latest"]),
        ("challenges", [x for x in group.values() if x["source"] == "challenge"]),
    ]:
        if seq:
            rows(root / (fname + ".csv"), seq)
    with (root / "refresh_events.jsonl").open("x") as file:
        for row in sorted(
            history, key=lambda r: (r["episode"], r.get("mono", r.get("mono_ns", 0) * 1e-9))
        ):
            file.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


if __name__ == "__main__":
    export(Path(sys.argv[1]))
