"""Re-integrate from the locked scene and actual applied ctrl, without resets or state injection."""

import csv
import json
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from build import sha
from outcomes import writecsv
from r7_common import BENCH
from skill import GOALS


def load(d):
    return (
        np.fromfile(d / "states.bin", dtype="<f8").reshape(-1, 134),
        np.fromfile(d / "ticks.bin", dtype="<f8").reshape(-1, 46),
    )


def eq(x, y):
    if not np.array_equal(x, y):
        raise ValueError("physical replay mismatch")


def replay(model, a):
    d = mj.MjData(model)
    mj.mj_forward(model, d)
    foot = []
    ee = d.site("x5_ee")
    mount = d.body("x5_base_link")
    origins = []
    for i, row in enumerate(a):
        eq(row[6:33], d.qpos)
        eq(row[33:59], d.qvel)
        eq(row[91:94], ee.xpos)
        d.ctrl[:] = row[59:79]
        mj.mj_step(model, d)
        eq(row[106:126], d.actuator_force)
        eq(row[126:], d.qpos[19:])
        if i + 1 < len(a):
            eq(a[i + 1, 91:94], ee.xpos)
        if i % 10 == 0:
            origins.append(np.vstack((d.xpos, ee.xpos)))
        if (i - len(a)) in (-1800, -50):
            foot.append((mount.xpos.copy(), mount.xmat.reshape(3, 3).copy()))
    return foot, np.array(origins), d.contact.geom.tolist()


def components(start, end, x, y):
    a, r = start
    b, s = end
    parts = np.array([b - a, (s - r) @ r.T @ (x - a), s @ (s.T @ (y - b) - r.T @ (x - a))])
    np.testing.assert_allclose(parts.sum(axis=0), y - x, atol=1e-12)
    return parts * 1000


def score(d, model, failed, redo):
    files = [
        d / f for f in ("states.bin", "ticks.bin", "targets.csv", "markers.csv", "inputs.json")
    ]
    hashes = {f.name: sha(f) for f in files}
    meta = json.loads(files[-1].read_text())["args"]
    a, b = load(d)
    assert np.isfinite(a).all() and np.isfinite(b).all()
    assert np.all(a[:, 0] == np.arange(len(a))) and np.all(b[:, 0] == b[:, 1] * 5 // 2)
    ticks = b[b[:, 2] > 0]
    r = a[ticks[:, 0].astype(int)]
    pd = (ticks[:, 5:11] - r[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (
        ticks[:, 11:17] - r[:, 85:91]
    ) * [3, 15, 15, 2, 2, 2]
    eq(r[:, 71:77], pd)
    eq(r[:, 118:124], pd)
    replay_file = d / "physical.json"
    if redo or not replay_file.exists():
        foot, origins, contacts = replay(model, a)
        if not failed:
            np.savez_compressed(d / "bones.npz", xyz=origins)
        replay_file.write_text(
            json.dumps(
                dict(hashes=hashes, steps=len(a), contacts=contacts, foot=foot),
                default=lambda x: x.tolist(),
            )
        )
    rec = json.loads(replay_file.read_text())
    assert rec["hashes"] == hashes
    marks = {r["event"]: int(r["step"]) for r in csv.DictReader(files[3].read_text().splitlines())}
    if failed:
        return dict(
            name=d.name,
            steps=len(a),
            elapsed_ms=2 * (len(a) - marks.get("OCS2_to_WBC", marks.get("reset_WBC"))),
            reason=(d / "island.log").read_text().strip().splitlines()[-1],
            contacts=rec["contacts"],
            command_norm=np.max(np.linalg.norm(ticks[:, 17:20], axis=1)),
            mm=0,
        )
    assert len(a) == marks["simulation_end"] and len(ticks) == 1720
    assert np.all(a[a[:, 2] == 2, 4:6] == [15, 0])
    s = marks.get("bind_once", marks.get("no_request"))
    assert len(a) - s == 1800
    target = np.loadtxt(d / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    goal = target[-1, 1:4]
    input_mm = (goal - target[0, 1:4]) * 1000
    programmed = np.array([meta.get(k, 0.0) for k in ("DX", "DY", "DZ")])
    programmed[meta["AX"]] += meta["MM"]
    np.testing.assert_allclose(input_mm, programmed, atol=1e-9)
    assert np.all(ticks[:, 26] > ticks[:, 23])
    eq(ticks[::2, 23], r[::2, 1])
    eq(ticks[::2, 23], ticks[1::2, 23])
    assert np.all(ticks[:-720, 24] == 1) and np.all(
        ticks[-720:, 24] == len(target) - (len(target) > 1)
    )
    np.testing.assert_allclose(
        ticks[-720:, 27:34], np.tile(target[-1, 1:], (720, 1)), rtol=0, atol=1e-12
    )
    assert (target[:, 4:] == target[0, 4:]).all()
    if len(target) > 1:
        u = np.arange(51)[:, None] / 50
        np.testing.assert_allclose(
            target[1:, 1:4],
            target[0, 1:4] + programmed / 1000 * u**3 * (10 + u * (-15 + 6 * u)),
            atol=1e-12,
        )
        np.testing.assert_allclose(target[1:, 0], a[s, 1] + np.arange(51) * 0.05, atol=1e-12)
    # Lagged MuJoCo site at i+1 corresponds to qpos just before physics step i.
    ts = a[s : s + 1751, 1]
    point = a[s + 1 : s + 1752, 91:94]
    pos = (point - point[0]) * 1000
    ref = np.stack([np.interp(ts, target[:, 0], col) for col in target[:, 1:4].T], axis=1)
    error = np.linalg.norm(point - ref, axis=1) * 1000
    requested = np.array(GOALS[d.name.split("_")[1]]) if d.name.startswith("t") else input_mm
    norm = np.linalg.norm(requested)
    unit = requested / norm if norm else np.zeros(3)
    along = pos @ unit
    side = np.linalg.norm(pos - along[:, None] * unit, axis=1)
    miss = np.linalg.norm(pos - requested, axis=1)
    R = a[s + 1 : s + 1752, 94:103].reshape(-1, 3, 3)
    angular = np.degrees(np.arccos(np.clip(((R * R[0]).sum(axis=(1, 2)) - 1) * 0.5, -1, 1)))
    drift = np.linalg.norm(pos[1250:] - pos[1250], axis=1)
    parts = components(*[tuple(map(np.array, v)) for v in rec["foot"]], point[0], point[-1])
    tvar = r[:, 1] - ticks[:, 23]
    assert np.min(tvar) >= 0 and np.max(tvar) < 0.006001
    res = dict(
        name=d.name,
        steps=len(a),
        phase=meta["PH"],
        shift=meta["SHIFT"],
        plans=len(np.unique(ticks[:, 23])),
        solve_max_ms=max(ticks[:, 3]) / 1e6,
        max_policy_age_ms=tvar.max() * 1000,
        x=pos[-1, 0],
        y=pos[-1, 1],
        z=pos[-1, 2],
        signed=along[-1],
        side=side[-1],
        early_min=min(along[:126]),
        signed2500=along[1250],
        hold_max=max(drift),
        angle_max_deg=max(angular),
        initial=error[0],
        final=error[-1],
        rms=np.sqrt(np.mean(error**2)),
        peak=max(error),
        residual=miss[-1],
        hold_residual=max(miss[1250:]),
        z_translation=parts[0, 2],
        z_rotation=parts[1, 2],
        z_arm=parts[2, 2],
        z_min_250=min(pos[:126, 2]),
        z_max_250=max(pos[:126, 2]),
    )
    for label, v in zip(("u", "goal"), (input_mm, requested), strict=True):
        res.update({label + k: vv for k, vv in zip("xyz", v, strict=True)})
    np.savez_compressed(
        d / "track.npz",
        p=pos,
        requested=requested,
        abs_error=error,
        target=(ref - ref[0]) * 1000,
        angle=angular,
    )
    return res


def process(root, redo=False):
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    outcomes = []
    failures = []
    for where in [root, root / "ext"]:
        for line in (where / "islands.jsonl").read_text().splitlines():
            rec = json.loads(line)
            assert rec["post"] == {"released_after_check": 3, "processes": []}
            d = where / rec["case"]
            if not rec["completed"]:
                failures.append(score(d, model, True, redo))
            else:
                outcomes.append(score(d, model, False, redo))
            print(d.name, flush=True)
    writecsv(root / "A.csv", outcomes)
    if failures:
        writecsv(root / "stops.csv", failures)
    match = []
    for r in outcomes:
        name = r["name"]
        if name == "arm0" or name.endswith("_direct"):
            continue
        if name.startswith("t"):
            base = name.replace("inverse", "direct")
        elif name == "repeatZ":
            base = "g0Zp"
        else:
            base = name[:2] + ("H" if name.endswith("M") else "M")
        where = root / "ext" if name.startswith("t") else root
        a, b = load(where / name)
        c, f = load(where / base)
        eq(a[:-1800], c[:-1800])
        eq(a[-1800, 6:59], c[-1800, 6:59])
        delta = (a[-49, 91:94] - c[-49, 91:94]) * 1000
        match.append(
            dict(
                case=name,
                baseline=base,
                delta_x=delta[0],
                delta_y=delta[1],
                delta_z=delta[2],
                q_cmd_peak=np.max(abs(b[-720:, 5:11] - f[-720:, 5:11])),
                ctrl_peak=np.max(abs(a[-1800:, 71:77] - c[-1800:, 71:77])),
                force_peak=np.max(abs(a[-1800:, 118:124] - c[-1800:, 118:124])),
                arm_q_peak=np.max(abs(a[-1800:, 25:31] - c[-1800:, 25:31])),
            )
        )
    writecsv(root / "contrasts.csv", match)


if __name__ == "__main__":
    process(Path(sys.argv[1]), "--redo" in sys.argv)
