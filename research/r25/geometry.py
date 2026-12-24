"""R25 offline replay. Only samples with previously received policy are eligible.
Rigid-body translation/rotation and local arm terms form an exact accounting identity.
"""

import csv
import json
import os
from pathlib import Path

import mujoco as mj
import numpy as np


def load(p):
    return json.loads(p.read_text())


def read(p):
    return [json.loads(s) for s in p.read_text().splitlines()]


def orient(h):
    r = np.empty(9)
    mj.mju_quat2Mat(r, np.array(h[19:23]))
    return r.reshape(3, 3)


def split(x, y, b, c, r, s, goal):
    unit = (y - goal) / np.linalg.norm(y - goal)
    rotated = s @ r.T @ (x - b)
    terms = np.array([x - goal, c - b, rotated - (x - b), y - c - rotated])
    assert np.allclose(terms.sum(axis=0), y - goal, rtol=0, atol=1e-8)
    return dict(vectors=terms.tolist(), projection=(terms @ unit).tolist(), axis=unit.tolist())


def timing(d):
    rows = read(d / "supervision.jsonl")
    a = [x for x in rows if x["event"] == "COMMIT" and x["key"] == "ac"]
    w = read(d / "dual.jsonl")
    z = max(w, key=lambda x: x["ac"][2])
    seq = z["seq"]["ac"]
    c = next(x for x in a if x["seq"] == seq)
    # DDS stamps in realtime. Convert take to realtime using the recorded bracket midpoint.
    take = c["take"] + c["wall"] - (c["lo"] + c["hi"]) // 2
    u = [c["header"], c["dds"], c["received"], take, c["ns"] - c["take"] + take]
    seg = list(np.diff(u) / 1e6)
    center = z["ac"][3] / 1e6
    seg.append(center - sum(seg))
    nxt = next((x for x in a if x["seq"] > seq), None)
    return dict(
        seq=seq,
        peak_ms=z["ac"][2] / 1e6,
        age_ms=center,
        seg_ms=seg,
        width_ns=c["hi"] - c["lo"],
        accepted=z["accepted"],
        next_seq=nxt and nxt["seq"],
        next_take_after_commit_ms=nxt and (nxt["take"] - c["ns"]) / 1e6,
    )


def audit(slot, inputs):
    s = load(slot / "score.json")
    tag = slot.name
    d = slot / "runs" / s["run"]
    events = read(d / "ros.jsonl")
    managed = load(d / "managed.json")["events"] if (d / "managed.json").is_file() else []
    sends = [x[0] / 1e9 for x in managed if x[2:4] == ["_send", "call"]]
    assert not any("goal" in x[2] or "trajectory" in x[2] for x in managed)
    common = dict(
        tag=tag,
        revision=load(d / "manifest.json")["r13"]["revision"],
        run=s["run"],
        manager_calls=len(sends) if managed else None,
        observed_targets=sum(k == "target" for _, k, v in events),
        qualified=s["qualified"],
        keys=" ".join(s.get("keys", list(s.get("key", {})))),
        task_writes=s["task_writes"],
        fault=s["fault"],
    )
    assert not s["task_writes"] and load(slot.parent / (tag + "_after.json")) == dict(
        processes=[], released_after_check=3
    )
    if "key" not in s:
        return common
    v = np.loadtxt(slot / "physical.csv", delimiter=",", skiprows=1)
    t = v[:, 1]
    xyz = v[:, 3:6]
    gap = v[:, 6]
    start = s["key"]["4"]
    release = s["key"]["2"]
    m = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(s["last"] + 1, 224))[s["first"] :]
    assert np.array_equal(m[:, 0], t)
    # Only receive-side changes are logged for the desired window.
    p = [(tt, q) for tt, k, q in events if k == "policy_window" and start <= tt < release]
    assert len(p) == 1
    first, win = p[0]
    goal = win[1][0]
    g = np.array(goal[:3]) * 1000
    active = (t >= s["ready"]) & (t < release)
    early = active & (gap <= 10)
    b = (t >= s["phases"]["B_hold"]) & (t < s["precheck"])
    assert early.any() and np.isfinite(gap[active]).all() and (t[active] >= first).all()
    end = np.flatnonzero(b)[-1]
    initial = np.flatnonzero(t >= first)[0]

    def part(i, j):
        return split(
            xyz[i], xyz[j], m[i, 16:19] * 1000, m[j, 16:19] * 1000, orient(m[i]), orient(m[j]), g
        )

    assert not any(s["ready"] <= u < release for u in sends)
    assert not any(k == "target" and s["ready"] <= tt < release for tt, k, vv in events)
    assert not s["base_applied"] and s["cursor_ok"] and s["chain_ok"]
    assert not (early & b).any()
    # Planner inputs use only a preceding receive timestamp for each stream.
    ee = [(tt, vv[1]) for tt, k, vv in events if k == "ee" and first <= tt < release]
    tel = np.array([u[0] for u in ee])
    obs = [(tt, vv[0]) for tt, k, vv in events if k == "obs" and tt < release]
    idx = np.searchsorted(tel, t[b], side="right") - 1
    assert (idx >= 0).all()
    err = np.linalg.norm(np.array([ee[j][1][:3] for j in idx]) * 1000 - xyz[b], axis=1)
    select = {
        "ready": s["ready"],
        "B0": s["phases"]["B_hold"],
        "B50": t[np.flatnonzero(b)[len(t[b]) // 2]],
        "lastB": s["precheck"],
    }
    if s["qualified"]:
        select.update(drift1=s["phases"]["R1_drift"] + 1, drift3=s["phases"]["R1_drift"] + 3)
    for label, at in select.items():
        seen = [r for r in ee if r[0] <= at]
        if not seen:
            continue
        rx, pose = seen[-1]
        prev, epoch = next(x for x in reversed(obs) if x[0] <= at)
        inputs.append(
            dict(
                tag=tag,
                label=label,
                pose=pose,
                old=goal,
                epoch=epoch,
                ee_age_ms=(at - rx) * 1000,
                obs_age_ms=(at - prev) * 1000,
            )
        )
    hold = t >= s["chain"]["ack"]
    tail = {}
    if s["steady"]:
        j = np.flatnonzero(hold)[0]
        q = np.flatnonzero(t >= s["phases"]["end"] - 1)[0]
        tail = dict(
            ack_to_last_mm=(xyz[-1] - xyz[j]).tolist(),
            distance_mm=np.linalg.norm(xyz[-1] - xyz[j]),
            peak_mm=max(np.linalg.norm(xyz[hold] - xyz[j], axis=1)),
            last_second_peak_mm=max(np.linalg.norm(xyz[q:] - xyz[q], axis=1)),
            delta_rad=max(abs(m[-1, 35:41] - m[j, 35:41])),
            last_second_drift_rad=s["arm_drift_rad"],
            height_change_mm=1000 * (m[-1, 18] - m[j, 18]),
            vectors=part(j, len(t) - 1)["vectors"][1:],
        )
    return dict(
        **common,
        **{
            k: s[k]
            for k in [
                "frames",
                "B",
                "oldest_ms",
                "B_tcp_mm",
                "B_ee_mm",
                "B_seconds",
                "B_frames",
                "B_gap_mm",
                "B_under10",
                "ready_gap_min_mm",
                "guard",
                "clock_ok",
                "chain_ok",
                "hold_samples",
                "steady",
                "arm_applied",
                "base_applied",
                "pad_mm",
                "clean",
            ]
        },
        gap_axis_mm=(xyz[end] - g).tolist(),
        target_mm=g.tolist(),
        to_Bend=part(initial, end),
        to_Bstart=part(initial, np.flatnonzero(b)[0]),
        after_key=part(0, end),
        seen_age_ms=max((t[b] - tel[idx]) * 1000),
        fk_ee_mm=[np.median(err), max(err)],
        ready_ms=1000 * (s["ready"] - start),
        Bstart_ms=1000 * (s["phases"]["B_hold"] - start),
        ready_under=int(early.sum()),
        last_under_ms=1000 * (max(t[early]) - start),
        active_frames=int(active.sum()),
        B_active_min_mm=min(gap[active & (t >= s["phases"]["B_hold"])]),
        ack_ms=s["chain"]["ms"]["ack"],
        change_ms=s["chain"]["ms"]["change"],
        late=s["chain"]["late_apply"],
        tail=tail,
        age=timing(d),
        ack_observed_s=max(0, s["hold_seconds"]),
    )


def main(root, out, q):
    inputs = []
    rows = [audit(p.parent, inputs) for p in sorted(root.glob("c*/??/score.json"))]
    assert [x["tag"] for x in rows] == ["N1", "S1", "T1", "U1", "V1", "V2", "W1"]
    coeff = {
        key: read(q / ("P0_" + key + "_worker") / "client.jsonl")[0]["u"] for key in ("up", "down")
    }

    def canonical(x):
        return json.dumps(x, allow_nan=False, indent=2, default=lambda y: y.item())

    (out / "geometry.json").write_text(canonical(rows))
    (out / "binding.json").write_text(canonical(dict(inputs=inputs, coeff=coeff)))
    with (out / "Ledger.csv").open("w", encoding="utf-8-sig") as stream:
        keys = "tag revision run keys qualified fault task_writes manager_calls observed_targets frames oldest_ms B B_seconds B_frames B_tcp_mm B_ee_mm ready_under last_under_ms Bstart_ms B_gap_mm B_under10 arm_applied base_applied guard clock_ok chain_ok change_ms ack_ms late hold_samples ack_observed_s steady".split()
        w = csv.DictWriter(stream, fieldnames=keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        if "age" in r:
            print(
                r["tag"],
                r["ready_under"],
                round(r["last_under_ms"]),
                np.round(r["to_Bend"]["projection"], 2),
                np.round(r["age"]["seg_ms"], 2),
            )
            if r["tail"]:
                print(r["tail"])


if __name__ == "__main__":
    o = Path(os.environ["O"])
    main(o.parent, o, Path(os.environ["Q"]))
