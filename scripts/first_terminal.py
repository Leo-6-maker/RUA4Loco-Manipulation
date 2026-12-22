"""Cold terminal cost contrast on the matched R4 observations."""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from first_build import ROOT, need, read, register, sha, write_json
from first_pre import R4, loadrows
from grasp_screen import A3, BENCH, CFG, TASK, URDF, WS, deg, envelope, execute, modified, parse
from grasp_select import cell, csvout, fk, installed, mj

COLD = R4 / "cold/20261222T055856.337252Z_93ca26c9"
EXE = R4 / "predict-build/20261222T055844.547085Z_e58e8ac6/node"


def terminal(original, factor):
    need(factor in (1, 2), "terminal")
    text = modified(original, 2)
    terms = re.split(r"(?ms)(^finalEndEffector\s*\{[^}]*?\bmuPosition\s+)([\d.]+)", text)
    need(len(terms) == 4 and terms[2] == "10.0", "final")
    terms[2] = str(factor * 10.0)
    return "".join(terms)


def collect():
    out = register("terminal")
    need(sha(EXE) == "7d7f59df416d7fa38badea1e9ea61658ee751e7465c2ed7bf3cfa3826569a386", "binary")
    need(
        sha(URDF) == read(A3 / "inputs.json")[str(URDF.relative_to(WS))]
        and sha(TASK) == CFG["task_sha"],
        "assets",
    )
    need(
        hashlib.sha256(
            subprocess.check_output(
                [
                    "git",
                    "show",
                    "f6e5d08a9d3c2f7c81a8fc8bddc6e4f524c2a121:scripts/native/grasp_predict.cpp",
                ]
            )
        ).hexdigest()
        == read(EXE.parent / "build.json")["source"],
        "solver",
    )
    for key in CFG["snapshots"]:
        for factor in (1, 2):
            execute(out, key, factor, EXE, transform=terminal)
            d = out / f"{key}_{factor}"
            need(sha(d / "input.txt") == sha(COLD / f"{key}_2/input.txt"), "paired")
            print(key, factor, parse(d, "STATUS")[0], flush=True)
    return out


def rotation(q):
    buf = np.zeros(9)
    mj.mju_quat2Mat(buf, np.roll(q, 1))
    return buf.reshape(3, 3)


def analyze(folder):
    out = register("compare")
    ee = installed()
    calc = fk(mj.MjModel.from_xml_path(str(BENCH / "scene.xml")))
    historical = loadrows(Path("reports/SYS0_R4/screen.csv"))
    need(len(historical) == 8, "historical count")
    for record in historical:
        v = cell(ee, COLD, record["snapshot"], int(record["factor"]), calc)
        for k in ("obs_mm", "final_mm", "final_deg", "self_m"):
            need(abs(v[k] - float(record[k])) < 1e-7, "historical screen")
    summary = []
    detail = []
    for key in CFG["snapshots"]:
        target = np.array(read(A3 / (key + ".json"))["target"])
        axes = rotation(target[3:])
        for n in (1, 2):
            v = cell(ee, folder, key, n, calc, transform=terminal, terminal=True)
            d = folder / f"{key}_{n}"
            grid = parse(d, "GRID")
            if n == 1:
                np.testing.assert_allclose(
                    grid, parse(COLD / f"{key}_2", "GRID"), atol=1e-8, rtol=0
                )
                baseline = v
            poses = np.array([calc(row[1:13]) for row in grid])
            angles = deg(poses[:, 3:], target[3:])
            delta = poses[:, :3] - target[:3]
            for k, (row, pose) in enumerate(zip(grid, poses, strict=True)):
                rot = rotation(pose[3:])
                axis = np.degrees(np.arccos(np.clip(rot[:, 1] @ axes[:, 1], -1, 1)))
                errs = {
                    name: np.linalg.norm(delta[k] * 1000 + (rot - axes) @ [0.0, y, 0.00005])
                    for name, y in zip(("pad", "left", "right"), (1.786, 2.31, 1.262), strict=True)
                }
                detail.append(
                    dict(
                        snapshot=key,
                        terminal=10 * n,
                        k=k,
                        t=row[0],
                        dx_mm=delta[k, 0] * 1000,
                        dy_mm=delta[k, 1] * 1000,
                        dz_mm=delta[k, 2] * 1000,
                        deg=angles[k],
                        axis=axis,
                        self_m=row[31],
                        **errs,
                    )
                )
            now = envelope(ee, poses[101], target, continuous=True)
            fail = v.pop("reasons")
            v.update(
                terminal_mu=10 * n,
                running_mu=20,
                now_deg=angles[101],
                second_mm=now["second_mm"],
                now_positive_max=now["continuous_mm"],
                now_axis=detail[-3]["axis"],
                peak_axis=max(x["axis"] for x in detail[-104:]),
            )
            if n == 1:
                reference = angles.copy()
            else:
                if max(angles - reference) > 1e-8 or v["peak_deg"] > baseline["peak_deg"] + 1e-8:
                    fail.append("attitude")
                if v["self_m"] < baseline["self_m"] - 1e-9:
                    fail.append("collision margin")
                if key == "stable":
                    if baseline["obs_mm"] - v["obs_mm"] < 0.1:
                        fail.append("current")
                    if baseline["final_mm"] - v["final_mm"] < 0.1:
                        fail.append("end")
                    if (
                        max(v["linked_max"], v["stock_max"], v["now_positive_max"]) > 10.000001
                        or v["linked_first_change"] > 1e-6
                    ):
                        fail.append("preview")
                    if v["drift_mm"] > 30:
                        fail.append("drift")
                elif any(
                    v[k] > baseline[k] + 0.1 for k in ("peak_mm", "obs_mm", "eval_mm", "ahead_mm")
                ):
                    fail.append("early")
            v["reasons"] = " / ".join(fail)
            summary.append(v)
            print(key, n, *[v[k] for k in ("obs_mm", "final_mm", "final_deg", "self_m", "reasons")])
    csvout(out / "terminal.csv", summary)
    csvout(out / "common.csv", detail)
    write_json(
        out / "decision.json",
        dict(
            inputs=folder.name,
            screen=sha(out / "terminal.csv"),
            admit=not any(v["reasons"] for v in summary if v["factor"] == 2),
        ),
    )


if __name__ == "__main__":
    analyze(ROOT / "terminal" / sys.argv[1] if len(sys.argv) > 1 else collect())
