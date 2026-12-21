"""Verify the physical hand and the R3 projection. No control or simulation stepping."""

import sys
import traceback
from math import dist

import mujoco as mj
import numpy as np
import run_e003_r3 as r3
from check_e005 import lines, need, read, sha
from sys0_bench import ROOT, codec

from rua.evaluation.r1 import restarts
from rua.evaluation.record import run_dir, write_json


def hand(folder):
    data = np.memmap(folder / "hand.map", dtype="<f8", mode="r").reshape(-1, 224)
    n, fault = data[0, :2].view("<u8")
    need(0 < n <= 65536 and not fault, "hand count")
    return data[1 : int(n) + 1]


def review(folder, out):
    for k, h in read(folder / "hashes.json").items():
        need(sha(folder / k) == h, k)
    spec = read(folder / "manifest.json")
    meta = spec["sys0"]
    bench = ROOT / "bench" / meta["bench"]
    events = lines(folder / "ros.jsonl")
    phases = {v: t for t, k, v in events if k == "phase"}
    stage = meta["stage"]
    h = hand(folder)
    sim = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    need(
        len(h) == len(sim)
        and np.array_equal(h[:, 16:41], sim[:, 7:])
        and np.array_equal(h[:, 1], sim[:, 1]),
        "projection",
    )
    need(
        np.isfinite(h).all() and np.all(np.diff(h[:, 0]) > 0) and np.all(np.diff(h[:, 1]) >= 0),
        "clocks",
    )
    need(
        np.all(h[:, 14] == 27)
        and np.all(h[:, 87:89] == h[:, 6:7])
        and np.array_equal(h[:, 179:181], h[:, 8:10]),
        "sensor",
    )
    need(sha(bench / "go2_x5.xml") == meta["model"], "model")
    m = mj.MjModel.from_xml_path(str(bench / "scene.xml"))
    layout = read(bench / "layout.json")
    # Logged sites and sensors precede the final integration substep. Recompute FK at qpos.
    fk = mj.MjData(m)
    packets = []
    frames = []
    j = 0
    last_control = None
    pose_error = []
    for i, (x, s) in enumerate(zip(h, sim, strict=True)):
        while j < len(events) and events[j][0] <= s[0]:
            if events[j][1] == "ee":
                last_control = events[j][2][0]
            j += 1
        fk.qpos[:] = x[16:43]
        mj.mj_forward(m, fk)
        gap = np.linalg.norm(fk.site("left_inner").xpos - fk.site("right_inner").xpos)
        pose_error.append(abs(gap - x[7]))
        packets.append(
            dict(
                seq=i + 1,
                mono_ns=round(x[0] * 1e9),
                sim=x[1],
                control=last_control or 0.0,
                valid=int(last_control is not None),
                rx=[int(s[3]), 0, int(x[2])],
                applied=[int(s[4]), int(s[5]), int(x[4])],
                coast=int(s[6]),
                safety=0,
                qpos=x[16:43],
                qvel=x[43:69],
                ctrl=x[69:89],
                actuator_force=x[89:109],
                sensors=x[109:181],
                opening=[gap],
                mocap=[],
            )
        )
    blob = codec(out / "full.bin", m, layout, packets)
    write_json(out / "layout.json", layout)
    write_json(
        out / "codec.json",
        dict(
            rows=len(h),
            sha=blob,
            max_sensor_vs_fk_mm=1000 * max(pose_error),
            missing="base receipt, safety flags use raw logs",
        ),
    )
    if (folder / "frames.jsonl").exists():
        for frame in lines(folder / "frames.jsonl"):
            i = int(np.searchsorted(sim[:, 0], frame["wall"]))
            need(i < len(h) and sim[i, 0] == frame["wall"], "alignment")
            x = h[i]
            frame.update(
                q=x[16:43].tolist(),
                model=meta["model"],
                gap=x[7],
                command=x[5],
                hand_seq=int(x[4]),
                support=int(x[10]),
                name="SYS0 " + stage,
            )
            frames.append(frame)
        with (out / "frames.jsonl").open("x") as f:
            from rua.evaluation.record import encode

            f.writelines(encode(x) + "\n" for x in frames)
    if "R1_drift" not in phases or "E_cancel" not in phases or "B_hold" not in phases:
        raise ValueError("Incomplete preflight")
    active = h[(h[:, 0] >= phases["B_hold"]) & (h[:, 0] < phases["E_cancel"])]
    b = h[(h[:, 0] >= phases["B_hold"]) & (h[:, 0] < phases["R1_drift"])]
    load = read(folder / "loaded.json")
    expected = set(spec["inputs"].values()) | set(spec["trace_build"]["products"].values())
    loaded = load["fixed"]["sha"] == meta["binary"] and all(
        load[key]["sha"] in expected for key in ("go2_x5_ocs2_node", "mobile_manipulator_mpc_node")
    )
    cmds = [v for t, k, v in events if k == "hand_sent"]
    ends = [v for t, k, v in events if k == "hand_effect"]
    receipts = h[h[:, 3] != 0]
    need(
        len(ends) == len(cmds) == len(receipts) == (3 if stage == "fingers" else 0), "receipt count"
    )
    checks = []
    for i, (req, done, rx) in enumerate(zip(cmds, ends, receipts, strict=True), 1):
        tail = h[(h[:, 0] >= rx[0]) & (h[:, 0] <= done[0]) & (h[:, 1] >= done[1] - 0.15 - 1e-9)]
        whole = h[(h[:, 0] >= rx[0]) & (h[:, 0] <= done[0])]
        err = float(np.max(abs(tail[:, 7] - req["gap"])))
        settled = whole[
            (abs(whole[:, 7] - req["gap"]) > 0.002) | (abs(whole[:, 6] - req["travel"]) > 1e-9)
        ]
        stable = done[1] - (
            whole[len(settled) :, 1][0]
            if not len(settled)
            else whole[np.searchsorted(whole[:, 0], settled[-1, 0], side="right"), 1]
        )
        ok = (
            req["seq"] == rx[2] == rx[4] == i
            and rx[3] == 1
            and 0 <= rx[0] - req["issued"] <= 0.1
            and done[0] - req["issued"] <= 2.2
            and err <= 0.002
            and stable >= 0.15 - 1e-9
            and np.all(whole[:, 4] == i)
            and np.all(np.ptp(whole[:, 8:10], axis=0) > 0.030)
        )
        checks.append(
            dict(
                seq=i,
                pass_effect=bool(ok),
                ack_ms=(rx[0] - req["issued"]) * 1000,
                desired_mm=req["gap"] * 1000,
                actual_mm=done[7] * 1000,
                settled_s=stable,
                late_error_mm=1000 * err,
                rx_wall=rx[0],
                effect_sim=done[1],
                effect_wall=done[0],
            )
        )
    pre = next(v for t, k, v in events if k == "precheck")
    preview = next(v for t, k, v in events if k == "sys0_preview")
    need(len(pre["reference_window"][0]) == 1, "nonstationary policy")
    old = pre["reference_window"][1][0]
    jump = dist(old[:3], preview["first"][:3]) * 1000
    final = dist(old[:3], preview["end"][:3]) * 1000
    angle = 2 * np.degrees(np.arccos(min(1.0, abs(np.dot(old[3:7], preview["first"][3:7])))))
    static = dist(pre["actual"][:3], old[:3]) * 1000
    c = dict(
        previous=old,
        preview=preview,
        static_mm=static,
        first_jump_mm=jump,
        old_to_end_mm=final,
        jump_deg=angle,
        reference="stationary endpoint, not a moving policy",
        status="BLOCKED",
        angular_bound="UNKNOWN",
        published=False,
    )
    foot = active[:, 10] == 15
    symmetry = np.max(np.abs(active[:, 8] - active[:, 9]))
    no_contact = not active[:, 11].any()

    def drift(x):
        return float(np.max(np.linalg.norm(x - x[0], axis=1)) * 1000)

    subset = [f for f in frames if phases["B_hold"] <= f["wall"] < phases["E_cancel"]]
    stance = dict(
        supported=int(sum(foot)),
        total=len(active),
        b_supported=int(sum(b[:, 10] == 15)),
        b_total=len(b),
        foot_mm=[drift(active[:, 181 + 3 * i : 184 + 3 * i]) for i in range(4)],
        base_mm=drift(active[:, 16:19]),
        mount_mm=drift(np.array([x["mount"][:3] for x in subset])),
        tcp_mm=drift(np.array([x["ee"] for x in subset])),
    )
    report = dict(
        run=folder.name,
        stage=stage,
        rows=len(h),
        loaded=loaded,
        hand=checks,
        no_pad_contact=no_contact,
        max_asymmetry_mm=symmetry * 1000,
        support=stance,
        C=c,
        codec=blob,
        unloaded_pass=False,
    )
    write_json(out / "result.json", report)
    chain = r3.qualified(folder, "fixed")
    write_json(out / "chain.json", chain)
    need(
        loaded
        and no_contact
        and foot.all()
        and symmetry < 0.001
        and all(x["pass_effect"] for x in checks),
        "unloaded gates",
    )
    need(np.max(np.diff(active[:, 0])) < 0.1 and stance["tcp_mm"] <= 30, "clock or envelope")
    if stage == "fingers":
        pilots = sorted(folder.parent.glob("*/metrics.json"))
        need(len(pilots) == 2, "F")
        report["F"] = restarts([read(p) for p in pilots])
    report.update(unloaded_pass=True)
    write_json(out / "result.json", report)
    return report


if __name__ == "__main__":
    out = run_dir(ROOT, "review")
    print(out, flush=True)
    try:
        print(review(ROOT / "runs" / sys.argv[1], out))
    except Exception:
        (out / "failure.txt").write_text(traceback.format_exc())
        raise
