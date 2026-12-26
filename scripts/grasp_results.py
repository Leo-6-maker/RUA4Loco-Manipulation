"""Seal paired R4 measurements and keep the display index separate from qualification."""

import mujoco as mj
import numpy as np
from check_e005 import need, read, sha
from grasp_screen import ROOT, fresh
from grasp_station import urdf
from handoff_archive import DISPLAY
from handoff_data import Trace, csvout
from handoff_layers import stream
from home_summary import rows
from run_grasp import R2, SLOT, STAGES, controls, rh, verify
from run_reach import sources

from rua.evaluation.record import write_json
from rua.studio.feed import busy

AUDIT = ROOT / "audit/20261222T060742.627789Z_4918676b"
FORCES = ROOT / "forces/20261222T061238.149463Z_9d3cf9e8"
OFFSET = ROOT / "retreat/20261222T061302.354320Z_17ba20d4"
HISTORY = ROOT / "cancel/20261222T061500.946571Z_c8fb44db"


def report(out):
    sources(out)
    with rh.own(rh.WS, rh.r3.r2.OUT):
        verify()
    need(not busy(), "lock")
    runs = rows(AUDIT / "runs.csv")
    pads = []
    samples = []
    archive = read(AUDIT / "archive.json")
    arc = DISPLAY / "archive" / archive["id"]
    need(sha(arc / "index.json") == archive["index"], "archive")
    for row, (base, p) in zip(runs, [(R2, p) for p, _ in controls()] + [(ROOT, SLOT)], strict=True):
        x = Trace(base, read(p / "record.json"))
        need(x.key == row["run"], "identity")
        item = read(arc / "index.json")[x.key]
        need(
            item["frames"] == sha(DISPLAY / "review" / item["file"] / "frames.jsonl")
            and item["events"] == sha(arc / (x.key + ".json")),
            "review",
        )
        stats = read(p / "checks.json")
        # 4918676b reported array index 2 (p99) under the wrong heading.
        row["policy_p99_us"] = stats["policy_us"][2]
        row["policy_p95_us"] = stats["policy_us"][1]
        row["verified_frame_count"] = item["count"]
        row["raw_ledger"] = sha(x.folder / "hashes.json")
        row["revision"] = read(x.folder / "manifest.json")["git_commit"]
        row["sent"] = 0
        snap = next(
            v
            for v in rows(AUDIT / "points.csv")
            if v["run"] == x.key[-8:] and v["label"] == "stable"
        )
        measured = stream(x, "steps", 184)[int(snap["step"]) - 1]
        d = mj.MjData(x.m)
        d.qpos[:] = measured[4:31]
        mj.mj_forward(x.m, d)
        left, r = (d.site(k + "_inner").xpos for k in ("left", "right"))
        t = d.site("x5_ee")
        desired = np.empty(9)
        mj.mju_quat2Mat(desired, np.roll(x.target[3:], 1))

        def gap(v, x=x, t=t, desired=desired):
            return (
                np.linalg.norm(
                    v - x.target[:3] - desired.reshape(3, 3) @ t.xmat.reshape(3, 3).T @ (v - t.xpos)
                )
                * 1000
            )

        a = d.body("x5_base_link").xmat.reshape(3, 3)
        y, pit, roll = (
            np.arctan2(a[1, 0], a[0, 0]),
            np.arcsin(-a[2, 0]),
            np.arctan2(a[2, 1], a[2, 2]),
        )
        samples.append(np.r_[d.body("x5_base_link").xpos, y, pit, roll, d.qpos[19:25]])
        pads.append(
            dict(
                run=x.key[-8:],
                seq=snap["seq"],
                tcp=gap(t.xpos),
                center=gap((left + r) / 2),
                left=gap(left),
                right=gap(r),
                opening=np.linalg.norm(left - r) * 1000,
                rotation=snap["MR_deg"],
            )
        )
    for item, q in zip(pads, urdf(out, samples), strict=True):
        item.update(self_margin_m=q[31], self_cost=q[36], state_cost=q[33])
    csvout(out / "pads.csv", pads)
    csvout(out / "runs.csv", runs)
    slots = []
    for k, n in zip(STAGES, [3, 1, 1, 1, 4, 1, 1], strict=True):
        for i in range(n):
            slots.append(dict(stage=k, slot=i + 1, status="BLOCKED", attempted=0, reason=STAGES[k]))
    csvout(out / "slots.csv", slots)
    write_json(
        out / "decision.json",
        dict(
            plan=read(SLOT / "registered.json"),
            pilot=read(SLOT / "record.json"),
            archive=archive,
            station=read(OFFSET / "station.json"),
            status=dict(
                AB="PASS pilot",
                A_F="FAIL 1/3",
                candidate_F="BLOCKED",
                C_preview="FAIL",
                active_E="BLOCKED",
                D_native="UNVERIFIED",
                D_detached="PASS",
                feedback_reach="BLOCKED",
                lift="BLOCKED",
                wait="BLOCKED",
                placement="BLOCKED",
                return_path="offline only",
            ),
            pilot_count=1,
            original_count=3,
            task_attempts=0,
            closed=True,
            default="R2 A",
            scope="isolated simulation",
            aborted_history=read(HISTORY / "abort.json"),
        ),
    )
    print(pads)


if __name__ == "__main__":
    report(fresh("results"))
