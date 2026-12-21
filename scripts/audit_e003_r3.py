"""A0 + offline B. All results in a new R3 folder, never in an old run."""

import argparse
import itertools
import json
import sys
from math import dist
from pathlib import Path

import numpy as np
from audit_e003_r2 import distance, pose
from summarize_e003_r2 import inspect_failure

from rua.evaluation.r1 import CFG, ROOT, angles, code, counts, trace
from rua.evaluation.r2 import table
from rua.evaluation.r3 import offset, timeline
from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, NativeModel, digest


def matrix(ref, meas, stamp):
    from go2_x5_planning.ee_trajectory import Pose, TaskTrajectory

    out = {"N": dict(request=None, online=None)}
    for name in ("RR", "MR", "RM", "MM"):
        p = (ref if name[0] == "R" else meas)[:3]
        q = (ref if name[1] == "R" else meas)[3:7]
        if np.dot(ref[3:7], q) < 0:
            q = [-x for x in q]
        req = dict(
            version=1,
            ee=dict(
                frame="world",
                waypoints=[dict(time=i / 20, position=p, quaternion_xyzw=q) for i in range(51)],
            ),
        )
        bound = TaskTrajectory.from_dict(req).bind(Pose.from_state(meas), None, stamp)
        windows = []
        for i in range(26):
            ts, ps, _ = bound.window(stamp + i / 10, 2.0, 0.05)
            windows.append((ts, [a.as_state() for a in ps]))
        first = windows[0][1][0]
        end = windows[-1][1][-1]
        vs = []
        acc = []
        steps = []
        rot = []
        inconsistent = []
        post_angle = []
        for times, points in windows:
            dt = np.diff(times)
            v = np.diff(np.array(points)[:, :3], axis=0) / dt[:, None]
            vs.extend(np.linalg.norm(v, axis=1))
            acc.extend(np.linalg.norm(np.diff(v, axis=0) / dt[1:, None], axis=1))
            steps.extend(np.linalg.norm(np.diff(np.array(points)[:, :3], axis=0), axis=1))
            rot.extend(angles(np.array(points)[1:, 3:7], np.array(points)[:-1, 3:7]))
            for a in points[1:]:
                delta = offset(p + q, a)
                inconsistent.append(delta["mm"])
                post_angle.append(delta["deg"])
        out[name] = dict(
            request=p + q,
            first=first,
            end=end,
            first_error=offset(first, p + q),
            at_switch=offset(ref, first),
            to_goal=offset(ref, p + q),
            first_step=offset(first, windows[0][1][1]),
            last_step=offset(windows[-1][1][-2], end),
            max_step_mm=1000 * max(steps),
            max_step_deg=max(rot),
            max_mm_s=1000 * max(vs),
            max_mm_s2=1000 * max(acc),
            post_first_error_mm=max(inconsistent),
            post_first_error_deg=max(post_angle),
            changed_unmanipulated_position=name[0] == "R" and offset(ref, first)["mm"] > 1e-5,
            changed_unmanipulated_orientation=name[1] == "R" and offset(ref, first)["deg"] > 1e-5,
            times=[windows[0][0][:2], windows[-1][0][-2:]],
            n_windows=len(windows),
            online=None,
            eligibility="BLOCKED: first point rebound, angular bounds unavailable",
        )
    return out


def audit(folder, model):
    m, s, ev, fs = trace(folder, model)
    out = dict(
        id=folder.name[-8:],
        condition=m["condition"],
        version=m["git_commit"],
        events=timeline(folder, ev),
        stages={},
        layers=dict.fromkeys(
            ("request", "planner", "solver", "MRT", "command", "applied", "physical")
        ),
    )
    ph = {v: t for t, k, v in ev if k == "phase"}
    key = next((t for t, k, v in ev if k == "key" and v == "2"), None)
    if key:
        tail = s[s[:, 0] >= key]
        out.update(after=counts(tail), last_s=tail[-1, 0] - key)
    out["log"] = [
        [t, k, v]
        for t, k, v in ev
        if k in ("phase", "key", "mode", "abort_cause", "exit", "error", "published", "child")
    ]
    if m["experiment_id"] == "E003-R1" or "abort" in ph or out["id"] == "b7256cda":
        out["failure"] = inspect_failure(folder)
    if "B_hold" not in ph:
        return out
    raw = table(folder, "sim2") if (folder / "sim2.bin").exists() else None
    q = raw[raw[:, 3] == 10] if raw is not None else None

    def save(name, f):
        a = pose(f, s)
        i = f["idx"]
        a.update(
            joints=f["q"][7:],
            error=offset(f["tcp"], f["reference"]) if f["reference"] else None,
            support=f["support"],
            idx=i,
        )
        if q is not None:
            a.update(contacts=int(q[i, 7]), arm_dq=q[i, 26:32].tolist())
        j = i - 1
        while j >= 0 and s[j, 1] == s[i, 1]:
            j -= 1
        if j >= 0:
            a["joint_dq_secant"] = ((s[i, 14:] - s[j, 14:]) / (s[i, 1] - s[j, 1])).tolist()
        out["stages"][name] = a

    for mode in ("HOME", "WBC"):
        t = next((t for t, k, v in ev if k == "mode" and v == mode), None)
        if t:
            save(mode, next(f for f in fs if f["wall"] >= t))
    b = [f for f in fs if f["skill"] == "B_hold"]
    if not b:
        return out
    save("B", b[0])
    for j, f in enumerate(b):
        if f["wall"] - ph["B_hold"] < 1:
            continue
        window = [a for a in b[: j + 1] if a["wall"] >= f["wall"] - 1]
        if all(
            a["mode"] == "WBC"
            and a["feedback_age_s"] < 0.1
            and dist(a["ee"], f["ee"]) <= CFG["max_hold_tcp_drift_m"]
            for a in window
        ):
            save("ready", f)
            break
    if b[-1]["wall"] - ph["B_hold"] >= 3.9:
        save("B_end", b[-1])
    if "abort" in ph:
        start = next(v[1][:3] for t, k, v in reversed(ev) if t < ph["B_hold"] and k == "ee")
        path = [
            (t, 1000 * dist(v[1][:3], start))
            for t, k, v in ev
            if ph["B_hold"] <= t < ph["abort"] and k == "ee"
        ]
        i = next((i for i, x in enumerate(path) if x[1] > 30), None)
        if i is not None:
            out["breach"] = dict(
                last_ok=path[i - 1] if i else None,
                first=path[i],
                peak=max(path, key=lambda x: x[1]),
                last=path[-1],
            )
        return out
    if not (folder / "layers.jsonl").exists():
        sent = next((t for t, k, v in ev if k == "send"), None)
        if sent:
            out["layers"]["request"] = sent
            out["layers"]["physical"] = next((f["wall"] for f in fs if f["wall"] >= sent), None)
            from rua.studio.archive import inspect_run

            marks = inspect_run(folder)["events"]
            for field in ("planner", "solver"):
                out["layers"][field] = marks.get(field)
        return out
    rows = [json.loads(line) for line in (folder / "layers.jsonl").read_text().splitlines()]
    t = next((t for t, k, _ in ev if k == "send"), ph.get("R1_drift"))
    if not t:
        return out
    pre = next(f for f in reversed(fs) if f["wall"] < t)
    save("pre", pre)
    met = json.loads((folder / "metrics.json").read_text())
    if not met["motion"]:
        return out
    motion = met["motion"][0]
    bounds = {(round(w["epoch"], 7), round(w["end"], 7)) for w in motion["windows"]}
    bridge = table(folder, "bridge")
    chosen = [v for v in bridge if v[1] >= t and (round(v[74], 7), round(v[75], 7)) in bounds]
    ids = {v[6] for v in chosen}
    a = next((r for r in rows if r["payload"] and r["selected"] in ids), None)
    cmd = [
        v
        for v in chosen
        if a and v[6] == a["selected"] and v[5] == a["eval"] and v[1] <= a["apply_s"]
    ]
    out["layers"] = dict(
        request=t,
        planner=motion.get("rx"),
        solver=motion.get("solver"),
        MRT=chosen[0][1] if chosen else None,
        command=cmd[0][1] if len(cmd) == 1 else None,
        applied=a["apply_s"] if a else None,
        physical=a["t"] if a else None,
    )
    if a:
        save("apply", fs[a["index"]])
        if len(cmd) == 1 and q is not None:
            ch = q[a["index"]]
            out["first_application"] = dict(
                opt_rad=cmd[0][14:20].tolist(),
                command_rad=cmd[0][56:62].tolist(),
                applied_rad=ch[8:14].tolist(),
                actual_rad=ch[20:26].tolist(),
                ctrl_nm=ch[32:38].tolist(),
                force_nm=ch[38:44].tolist(),
                serial=int(ch[5]),
            )
    if m["condition"] != "M0":
        return out
    last = next(x for x in reversed(rows) if x["index"] == pre["idx"] and x["payload"])
    r = [
        x
        for x in bridge
        if x[6] == last["selected"] and x[5] == last["eval"] and x[1] <= last["apply_s"]
    ]
    if len(r) != 1:
        out["reference"] = "ambiguous"
        return out
    v = r[0]
    ref = v[76:83].tolist()
    end = motion["prior_endpoint"]
    meas = pre["tcp"]
    out["zero"] = dict(
        measured_R=offset(meas, ref),
        measured_endpoint=offset(meas, end),
        R_endpoint=offset(ref, end),
        support=pre["support"],
        selected=v[6],
        eval=v[5],
        bounds=v[74:76].tolist(),
        lag_ms=(t - pre["wall"]) * 1000,
        simulated=matrix(ref, meas, pre["controller_time"]),
    )
    return out


def pairs(rows):
    out = {}
    for stage in ("HOME", "WBC", "B", "ready", "B_end", "pre", "apply"):
        items = {r["id"]: r["stages"][stage] for r in rows if stage in r["stages"]}
        pairs = {
            a + "-" + b: distance(items[a], items[b]) for a, b in itertools.combinations(items, 2)
        }
        out[stage] = dict(
            n=len(items),
            pairs=pairs,
            ok=sum(v["passed"] for v in pairs.values()),
            max_mm={
                k: max((v["xyz_mm"][k] for v in pairs.values()), default=None)
                for k in ("tcp", "mount", "base")
            },
        )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workspace", type=Path)
    ws = parser.parse_args().workspace.resolve()
    model = NativeModel(ws / SCENE)
    out = run_dir(ROOT / "outputs/E003-R3", "offline")
    print(out.name, flush=True)
    p = next(ws.glob("install/lib/python*/site-packages/go2_x5_planning/ee_trajectory.py"))
    sys.path.insert(0, str(p.parents[1]))
    sys.dont_write_bytecode = True
    write_json(
        out / "meta.json", dict(**revision(), code=code(), planner=digest(p), model=model.digest)
    )
    result = []
    for stage in ("R2", "S1", "R1"):
        for folder in sorted((ROOT / f"outputs/E003-{stage}/runs").iterdir()):
            m = json.loads((folder / "manifest.json").read_text())
            if (stage == "R2" and m["block"] == "confirm") or folder.name[-8:] in (
                "b7256cda",
                "79368d91",
                "3001b127",
                "a352e684",
            ):
                row = audit(folder, model)
                write_json(out / (row["id"] + ".json"), row)
                result.append(row)
        if stage == "R2":
            d = pairs(result)
            write_json(out / "cold.json", d)
            for k, v in d.items():
                print(k, v["n"], v["ok"], v["max_mm"])
    print("audited", len(result))
