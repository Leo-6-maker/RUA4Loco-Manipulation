"""Short historical HOLD, no launch. Align lagging sensor k with qpos at k-1."""

import argparse
import csv
import hashlib
import json
import math
import struct
from pathlib import Path

REPORT = Path(__file__).resolve().parents[3] / "reports/r35b"
PUBLIC = REPORT / "b3"
EVIDENCE = "a24027293055eba1d9b615ee7661ff42fe260bc3c77f3d7bfbdc476a1439650c"
LIFT = "be8496717cded2d45fbcc68be7723effe1c29f1a3d50ef7ba781f1aabc062b6c"
HOLD = {"lift": 8245, "revoke_F1_sync": 11305, "revoke_F1_async": 11295}
STATE = struct.Struct("<64d")
CONTROL = struct.Struct("<24d")
F = struct.Struct("<f")
AXES = range(3)
GAINS = ((40, 3, 27), (70, 15, 27), (70, 15, 27), (25, 2, 7), (25, 2, 7), (25, 2, 7))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write(path, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def rotation(quat):
    """World from base, row major, unit quaternion wxyz."""
    w, x, y, z = quat
    require(abs(math.hypot(*quat) - 1) < 1e-10, "nonunit base")
    return (
        1 - 2 * (y * y + z * z),
        2 * (x * y - w * z),
        2 * (x * z + w * y),
        2 * (x * y + w * z),
        1 - 2 * (x * x + z * z),
        2 * (y * z - w * x),
        2 * (x * z - w * y),
        2 * (y * z + w * x),
        1 - 2 * (x * x + y * y),
    )


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b, strict=True))


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def local(r, v):
    return tuple(dot(r[i::3], v) for i in AXES)


def geometry(frame):
    """Base, base orientation, TCP, TCP orientation and cube, all at one instant."""
    base, rb, tcp, rt, cube = frame
    return local(rb, sub(tcp, base)), local(rt, sub(cube, tcp))


def components(initial, frame):
    """Translation, rotations applied to initial offsets, and current local deformation."""
    b0, rb0, t0, rt0, c0 = initial
    b, rb, t, rt, c = frame
    u0, v0 = geometry(initial)
    u, v = geometry(frame)
    parts = dict(
        base_z_mm=b[2] - b0[2],
        base_turn_z_mm=dot(sub(rb[6:9], rb0[6:9]), u0),
        arm_z_mm=dot(rb[6:9], sub(u, u0)),
        tool_turn_z_mm=dot(sub(rt[6:9], rt0[6:9]), v0),
        relative_z_mm=dot(rt[6:9], sub(v, v0)),
    )
    require(abs(sum(parts.values()) - (c[2] - c0[2])) < 1e-10, "unclosed geometry")
    return {k: 1000 * x for k, x in parts.items()} | dict(
        tcp_z_mm=1000 * (t[2] - t0[2]),
        cube_aligned_z_mm=1000 * (c[2] - c0[2]),
        tcp_local_change_mm=1000 * math.dist(v, v0),
        tool_rotation_deg=math.degrees(math.acos(max(-1.0, min(1.0, (dot(rt, rt0) - 1) / 2)))),
    )


def arm_error(state, targets):
    """Reconstruct the frozen float targets, gains and motor limits at drive ticks."""
    errors = []
    for j, (kp, kd, limit) in enumerate(GAINS):
        q, dq = (F.unpack(F.pack(targets[i]))[0] for i in (j, j + 6))
        pred = kp * (q - state[27 + j]) + kd * (dq - state[33 + j])
        errors.append(abs(max(-limit, min(limit, pred)) - state[39 + j]))
    return max(errors)


def trace(path):
    run = path.name
    h = HOLD[run]
    names = ("markers.csv", "events.csv", "states.bin", "ticks.bin")
    if run == "lift":
        require(sha(path / "lift.json") == LIFT, "unbound lift")
        pin = json.loads((path / "lift.json").read_text())["sha256"]
        anchor = LIFT
    else:
        require(sha(REPORT / "evidence.csv") == EVIDENCE, "G2 commitment")
        pin = next(r for r in read(REPORT / "evidence.csv") if r["run_id"] == run)
        anchor = pin["seal_sha256"]
        require(sha(path / "hashes.json") == anchor, "unbound revocation")
    require(all(sha(path / name) == pin[name] for name in names), "raw digest")
    marks = read(path / "markers.csv")
    require(
        [int(r["step"]) for r in marks if r["event"] == "HOLD"] == [h]
        and marks[-1]["event"] == "simulation_end"
        and not any("SAFETY" in r["event"] for r in marks),
        "unclean markers",
    )
    require(
        [(r["event"], int(r["step"])) for r in read(path / "events.csv") if int(r["step"]) >= h]
        == [("release", h)],
        "unexpected terminal writes",
    )
    with (path / "states.bin").open("rb") as f:
        f.seek((h - 2) * STATE.size)
        early = STATE.unpack(f.read(STATE.size))
        rows = list(STATE.iter_unpack(f.read()))
    require(
        len(rows) == 121
        and rows[0][2] == 2
        and all(
            r[0] == h + i - 1 and r[2] == 3 and all(map(math.isfinite, r))
            for i, r in enumerate(rows[1:], 1)
        ),
        "HOLD horizon",
    )
    ticks = {
        int(t[0]): t for t in CONTROL.iter_unpack((path / "ticks.bin").read_bytes()) if t[0] >= h
    }
    require(
        list(ticks) == [h + i * 5 // 2 for i in range(48)]
        and all(t[3] == 0 for t in ticks.values()),
        "unexpected solve",
    )
    latch = rows[1][27:33]
    targets = latch + (0.0,) * 6
    series = []
    offsets = {}
    for i, r in enumerate(rows[1:]):
        prev = rows[i]
        frame = (prev[8:11], rotation(prev[11:15]), r[15:18], r[18:27], prev[49:52])
        if not i:
            initial = frame
        tick = ticks.get(h + i)
        sensitivity = {}
        for lag, position in enumerate((r, prev, rows[i - 1] if i else early)):
            rel = local(r[18:27], sub(position[49:52], r[15:18]))
            baseline = offsets.setdefault(lag, rel)
            if lag != 1:
                sensitivity[f"lag{lag}_change_mm"] = 1000 * math.dist(rel, baseline)
        series.append(
            dict(
                run_id=run,
                step=h + i,
                hold_ms=2 * i,
                cube_raw_z_mm=1000 * (r[51] - rows[1][51]),
                **components(initial, frame),
                **sensitivity,
                max_joint_delta_rad=max(map(abs, sub(r[27:33], latch))),
                **{f"q{j + 1}_rad": r[27 + j] for j in range(6)},
                pads=int(r[59]),
                support=int(r[61]),
                feet=int(r[4]),
                pad_force_n=r[60],
                vertical_speed_raw_mm_s=1000 * r[58],
                latch_error_nm=arm_error(r, targets) if tick else None,
                solver_log_error_nm=arm_error(r, tick[12:24]) if tick else None,
            )
        )
    return dict(source_sha256=anchor, files={name: pin[name] for name in names}), series


def summary(rows):
    require(
        len(rows) == 120
        and all(
            int(r["hold_ms"]) == 2 * i and int(r["step"]) == HOLD[r["run_id"]] + i
            for i, r in enumerate(rows)
        ),
        "hold length",
    )

    def peak(name):
        return max(float(r[name]) for r in rows if r[name] not in ("", None))

    require(
        sum(r["latch_error_nm"] not in ("", None) for r in rows) == 48
        and peak("latch_error_nm") < 1e-8,
        "latch mismatch",
    )
    for r in rows:
        terms = ["base_z_mm", "base_turn_z_mm", "arm_z_mm", "tool_turn_z_mm", "relative_z_mm"]
        require(
            abs(sum(float(r[k]) for k in terms) - float(r["cube_aligned_z_mm"])) < 1e-7,
            "decomposition",
        )
        require(
            abs(sum(float(r[k]) for k in terms[:3]) - float(r["tcp_z_mm"])) < 1e-7,
            "TCP decomposition",
        )

    def angles(row):
        return [float(row[f"q{i + 1}_rad"]) for i in range(6)]

    return dict(
        latch_rad=angles(rows[0]),
        last_actual_rad=angles(rows[-1]),
        peak_joint_deviation_rad=peak("max_joint_delta_rad"),
        peak_relative_mm=peak("tcp_local_change_mm"),
        sensitivity_peak_mm={lag: peak(lag + "_change_mm") for lag in ("lag0", "lag2")},
        peak_latch_error_nm=peak("latch_error_nm"),
        peak_stale_solver_error_nm=peak("solver_log_error_nm"),
        unsupported_both_pads=sum(int(r["pads"]) == 3 and int(r["support"]) == 0 for r in rows),
        four_feet=sum(int(r["feet"]) == 15 for r in rows),
        first_step=int(rows[0]["step"]),
        last_step=int(rows[-1]["step"]),
        last={k: float(v) for k, v in rows[-1].items() if k.endswith(("_mm", "_mm_s", "_deg"))},
    )


def export(src, out):
    sources = {}
    all_rows = []
    results = {}
    for run in HOLD:
        sources[run], rows = trace(src / run)
        all_rows.extend(rows)
        results[run] = summary(rows)
    out.mkdir(parents=True, exist_ok=False)
    write(out / "hold.csv", all_rows)
    report = dict(
        version="B3-HOLD-v1",
        g2="3e1ef948f1b02eaeb658642f348551ee163fccc4",
        sources=sources,
        samples=120,
        interval_ms=2,
        observed_span_ms=238,
        drive_samples=48,
        hold_csv_sha256=sha(out / "hold.csv"),
        results=results,
    )
    (out / "hold.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


def verify(path):
    require(
        sha(path / "hold.json")
        == "51c6b28427b0474544533f5e3149773ab2443189b8f9c1a4621ee8cf93a713f9",
        "summary commitment",
    )
    report = json.loads((path / "hold.json").read_text())
    require(sha(path / "hold.csv") == report["hold_csv_sha256"], "trace digest")
    rows = read(path / "hold.csv")
    require(
        [r["run_id"] for r in rows] == [run for run in HOLD for _ in range(120)], "run population"
    )
    require(
        {run: summary([r for r in rows if r["run_id"] == run]) for run in HOLD}
        == report["results"],
        "hold summary",
    )
    return {"runs": len(HOLD), "states": len(rows), "drives": 144, "new_starts": 0}


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("--export", nargs=2, metavar=("SEALED_V2", "NEW_DIRECTORY"), type=Path)
    args = arg.parse_args()
    if args.export:
        export(*args.export)
    print(json.dumps(verify(args.export[1] if args.export else PUBLIC)))
