"""Check paired cold predictions before the single stationary pilot."""

import sys

import mujoco as mj
import numpy as np
from check_e005 import need
from grasp_screen import A3, BENCH, CFG, ROOT, TASK, envelope, fresh, modified, parse
from handoff_data import csvout, deg, read, sha
from reach_audit import fk
from reach_backend import installed
from reach_nodes import margins

from rua.evaluation.record import write_json


def cell(ee, folder, label, factor, calc, *, transform=modified, terminal=False):
    d = folder / f"{label}_{factor}"
    reg = read(d / "registered.json")
    raw = read(d / "exit.json")
    need(
        raw["exit"] == 0
        and raw["raw"] == sha(d / "raw.log")
        and reg["candidate"] == sha(d / "task.info")
        and (d / "task.info").read_text() == transform(TASK.read_text(), factor),
        "raw",
    )
    base = folder / f"{label}_1"
    need(
        sha(d / "input.txt") == sha(base / "input.txt") == reg["input"]
        and reg["executable"] == read(base / "registered.json")["executable"],
        "pair",
    )
    fixed = parse(d, "FIXED")[0]
    first = parse(base, "FIXED")[0]
    var = 37 if terminal else 32
    running, final = (2, factor) if terminal else (factor, 1)
    np.testing.assert_array_equal(np.delete(fixed, var), np.delete(first, var))
    pos = 0.5 * 10 * np.dot(fixed[25:28], fixed[25:28])
    rot = 0.5 * 5 * np.dot(fixed[28:31], fixed[28:31])
    need(
        pos > 0
        and rot > 0
        and abs(fixed[32] - pos * running - rot) < 1e-10
        and abs(fixed[37] - pos * final - rot) < 1e-10,
        "effective cost",
    )
    data = read(A3 / (label + ".json"))
    r = np.array(data["target"])
    grid = parse(d, "GRID")
    knots = parse(d, "KNOT")
    stat = parse(d, "STATUS")[0]
    rows = np.vstack([grid, knots])
    need(stat[1] == 1 and tuple(stat[5:7]) == (0.1, 0.001) and len(grid) == 104, "solver")
    np.testing.assert_allclose(grid[:, 0], parse(base, "GRID")[:, 0], rtol=0, atol=1e-12)
    np.testing.assert_allclose(grid[0, 1:13], data["selected"][56:68], rtol=0, atol=1e-8)
    tcp = np.array([calc(x[1:13]) for x in rows])
    xyz = (tcp[:, :3] - r[:3]) * 1000
    np.testing.assert_allclose(rows[:, 25:28] * 1000, xyz, atol=1e-6)
    angle = deg(tcp[:, 3:], r[3:])
    mag = np.linalg.norm(xyz, axis=1)
    margin = np.array([list(margins(v[1:13], v[13:25]).values()) for v in rows])
    j3 = rows[:, 9]
    # Only J3 may start below the bound, no additional worsening is admissible.
    after = rows[:, 0] >= data["selected"][5] + 0.15 - 1e-9
    check = rows[:, 1:13].copy()
    if label == "revision":
        check[~after, 8] = np.maximum(0, check[~after, 8])
    other = min(margins(x, y[13:25])["arm_margin"] for x, y in zip(check, rows, strict=True))
    fail = []
    if stat[3] > stat[5] or stat[4] > stat[6]:
        fail.append("convergence")
    if min(np.min(margin[:, 1:]), other, min(rows[:, 31])) < 0 or min(j3) < min(0, j3[0]) - 1e-9:
        fail.append("constraint")
    end = tcp[100]
    original = envelope(ee, end, r)
    linked = envelope(ee, end, r, continuous=True)

    # Closed fingers at observed nominal symmetry. Inner faces relative to matching target geometry.
    def rotation(q):
        buf = np.zeros(9)
        mj.mju_quat2Mat(buf, np.roll(q, 1))
        return buf.reshape(3, 3)

    def offset(y):
        return np.linalg.norm(
            xyz[100] + (rotation(end[3:]) - rotation(r[3:])) @ np.array([0.0, y, 0.00005])
        )

    return dict(
        snapshot=label,
        factor=factor,
        sha=reg["candidate"],
        fixed_position=pos * running,
        fixed_orientation=rot,
        terminal=fixed[37],
        cost=stat[2],
        cost_change=stat[3],
        ms=stat[0] * 1000,
        stop="CONVERGED" if "convergence" not in fail else "ITERATION_CAP",
        knots=len(knots),
        peak_mm=max(mag),
        final_mm=mag[100],
        x=xyz[100, 0],
        y=xyz[100, 1],
        z=xyz[100, 2],
        peak_deg=max(angle),
        final_deg=angle[100],
        center_mm=offset(1.786),
        left_mm=offset(2.310),
        right_mm=offset(1.262),
        drift_mm=1000 * max(np.linalg.norm(tcp[:, :3] - tcp[0, :3], axis=1)),
        mount_move_mm=1000 * max(np.linalg.norm(rows[:, 1:4] - rows[0, 1:4], axis=1)),
        mount_rot_deg=max(deg(np.array([zyx(q) for q in rows[:, 4:7]]), zyx(rows[0, 4:7]))),
        max_input=max(abs(rows[:, 13:25]).max(axis=0)),
        max_base_speed=max(abs(rows[:, 13:16]).max(axis=0)),
        input_margin=min(margin[:, 3]),
        arm_margin=min(margin[:, 0]),
        arm_after150=min(margin[after, 0]),
        height_margin=min(margin[:, 1]),
        tilt_margin=min(margin[:, 2]),
        self_m=min(rows[:, 31]),
        step10_ms_mm=1000 * np.max(np.linalg.norm(np.diff(tcp[:101, :3], axis=0), axis=1)),
        obs_mm=mag[101],
        eval_mm=mag[102],
        ahead_mm=mag[103],
        stock_first_change=original["rewrite_mm"],
        stock_max=original["bound_mm"],
        linked_first_change=linked["rewrite_mm"],
        linked_max=linked["continuous_mm"],
        linked_end=linked["end_mm"],
        reasons=fail,
    )


def zyx(q):
    from handoff_layers import quaternion
    from sys0_mount import rotation

    return quaternion(rotation(*q))


def select(folder, out):
    ee = installed()
    calc = fk(mj.MjModel.from_xml_path(str(BENCH / "scene.xml")))
    rows = []
    limit = CFG["screen"]
    for label in CFG["snapshots"]:
        for factor in CFG["multipliers"]:
            v = cell(ee, folder, label, factor, calc)
            if factor == 1:
                ref = v
            why = v["reasons"]
            if any(
                v[k] > ref[k] + limit["max_angle_increase_deg"] for k in ("peak_deg", "final_deg")
            ):
                why.append("angle")
            if label == "stable":
                if v["drift_mm"] > 1000 * limit["hold_drift_m"]:
                    why.append("drift")
                if factor > 1 and v["final_mm"] >= ref["final_mm"]:
                    why.append("not improved")
                if (
                    max(v["linked_max"], v["stock_max"]) > limit["end_m"] * 1000 + 1e-6
                    or v["linked_first_change"] > 1e-6
                ):
                    why.append("C path")
            elif v["peak_mm"] > ref["peak_mm"] + 0.1:
                why.append("early")
            v["reasons"] = " / ".join(why)
            print(label, factor, v["final_mm"], v["reasons"])
            rows.append(v)
    csvout(out / "screen.csv", rows)
    choice = next(
        (
            j
            for j in CFG["multipliers"]
            if j > 1 and not any(v["reasons"] for v in rows if v["factor"] == j)
        ),
        None,
    )
    write_json(
        out / "choice.json",
        dict(
            factor=choice,
            scope="unloaded H0 only",
            cold=folder.name,
            config=sha(folder / f"stable_{choice}/task.info") if choice else None,
            evidence=sha(out / "screen.csv"),
        ),
    )


if __name__ == "__main__":
    select(ROOT / "cold" / sys.argv[1], fresh("select"))
