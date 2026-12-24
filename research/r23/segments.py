"""Score the second-increment experiment independently, including the online checkpoint."""

import json
import sys
from pathlib import Path

import mujoco as mj
import numpy as np
from build import sha
from outcomes import writecsv
from physical import components, eq, load, replay
from r7_common import BENCH


def assess(d, model, gain, redo):
    a, b = load(d)
    assert np.isfinite(a).all() and np.isfinite(b).all()
    meta = json.loads((d / "inputs.json").read_text())["args"]
    start = (2300 + meta["SHIFT"]) * 5 // 2
    s2 = start + 1750
    final = s2 + 1750
    assert len(a) == final + 50
    e = b[-2420:]
    eq(e[:, 2], np.arange(1, 2421))
    eq(e[::2, 23], e[1::2, 23])
    eq(e[::2, 23], a[e[::2, 0].astype(int), 1])
    s = a[e[:, 0].astype(int)]
    assert np.max(s[:, 1] - e[:, 23]) < 0.006001 and np.all(e[:, 26] > s[:, 1])
    assert (a[start - 2500 :, 4:6] == [15, 0]).all()
    torque = (e[:, 5:11] - s[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (e[:, 11:17] - s[:, 85:91]) * [
        3,
        15,
        15,
        2,
        2,
        2,
    ]
    eq(torque, s[:, 71:77])
    eq(torque, s[:, 118:124])
    proof = d / "physical.json"
    hashes = {
        k: sha(d / k)
        for k in ["states.bin", "ticks.bin", "targets.csv", "inputs.json", "markers.csv"]
    }
    if redo or not proof.exists():
        foot, origins, contacts = replay(model, a)
        np.savez_compressed(d / "bones.npz", xyz=origins)
        proof.write_text(json.dumps(dict(hashes=hashes, steps=len(a), contacts=contacts)))
    assert json.loads(proof.read_text())["hashes"] == hashes
    target = np.loadtxt(d / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    chain = meta["CHAIN"]
    dz = 10 if "_Up_" in d.name else -10 if "_Down_" in d.name else 0
    desired = np.array([0.0, 0.0, dz])
    n = 2 if chain > 1 else int(dz != 0)
    assert len(target) == 1 + n * 51
    assert np.all(target[:, 4:] == target[0, 4:])
    u = np.array([meta[k] for k in ("DX", "DY", "DZ")])
    if chain > 1:
        servo = a[e[1500:1701, 0].astype(int), 91:94]
        correction = desired / 2 - (servo - a[start, 91:94]) * 1000
        gate = np.linalg.norm(correction, axis=1).max()
        assert len(servo) == 201 and gate <= 0.5
        u2 = u + (gain @ correction[-1] if chain == 3 else 0)
    else:
        gate = None
        u2 = np.zeros(3)
    for ix, step in enumerate([u, u2][:n]):
        assert np.linalg.norm(step) <= 10
        q = target[1 + ix * 51 : 52 + ix * 51]
        eq(q[0, 1:], target[ix * 51, 1:])
        z = np.arange(51)[:, None] / 50
        np.testing.assert_allclose(
            q[:, 1:4], q[0, 1:4] + step / 1000 * z**3 * (10 - 15 * z + 6 * z**2), rtol=0, atol=1e-12
        )
        np.testing.assert_allclose(
            q[:, 0], a[start + ix * 1750, 1] + np.arange(51) * 0.05, atol=1e-10
        )
    for i in range(n + 1):
        lo = [0, 1000, 1700][i]
        hi = [1000, 1700, 2420][i] if i < n else 2420
        eq(e[lo:hi, 27:34], np.tile(target[51 * i, 1:], (hi - lo, 1)))
        assert np.all(e[lo:hi, 24] == (1 if i == 0 else 51))
    point = a[start + 1 : final + 2, 91:94]
    p = 1000 * (point - point[0])
    t = a[start : final + 1, 1]
    ref = np.stack([np.interp(t, target[:, 0], c) for c in target[:, 1:4].T], axis=1)
    miss = np.linalg.norm(p - desired, axis=1)
    err = np.linalg.norm(point - ref, axis=1) * 1000
    m = []
    for k in (start, final):
        r = np.empty(9)
        mj.mju_quat2Mat(r, a[k, 9:13])
        r = r.reshape(3, 3)
        m.append((a[k, 6:9] + r @ [0.05, 0, 0.1], r))
    parts = components(*m, point[0], point[-1])
    R = a[start + 1 : final + 2, 94:103].reshape(-1, 3, 3)
    angle = np.degrees(np.arccos(np.clip(((R * R[0]).sum(axis=(1, 2)) - 1) * 0.5, -1, 1)))
    np.savez_compressed(
        d / "track.npz",
        p=p,
        target=(ref - ref[0]) * 1000,
        requested=desired,
        abs_error=err,
        angle=angle,
    )
    return dict(
        name=d.name,
        steps=len(a),
        plans=len(np.unique(e[:, 23])),
        writes=n,
        goal=dz,
        first_gate=gate,
        second_norm=np.linalg.norm(u2),
        half_z=p[1750, 2],
        x=p[-1, 0],
        y=p[-1, 1],
        z=p[-1, 2],
        residual=miss[-1],
        hold_residual=max(miss[-501:]),
        hold_drift=np.linalg.norm(p[-501:] - p[-501], axis=1).max(),
        rms=np.sqrt(np.mean(err**2)),
        peak=max(err),
        initial=err[0],
        translation=parts[0, 2],
        rotation=parts[1, 2],
        arm=parts[2, 2],
        angle_max_deg=max(angle),
        cmd_peak=np.max(abs(e[1000:, 5:11])),
        wall_max_ms=e[:, 3].max() / 1e6,
    )


def process(root, redo):
    d = root / "pair"
    design = json.loads((d / "design.json").read_text())
    assert sha(d / "gain.txt") == design["gain"]
    gain = np.loadtxt(d / "gain.txt")
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    results = []
    for line in (d / "islands.jsonl").read_text().splitlines():
        info = json.loads(line)
        assert info["completed"] and info["post"] == {"released_after_check": 3, "processes": []}
        name = info["case"]
        r = assess(d / name, model, gain, redo)
        a, b = load(d / name)
        h, j = load(d / (name[:2] + "_H"))
        eq(a[:-3550], h[:-3550])
        if name.endswith("feedback"):
            c, f = load(d / name.replace("feedback", "fixed"))
            eq(a[:-1800], c[:-1800])
        r["drift_adjusted"] = r["z"] - 1000 * (h[-49, 93] - h[-3549, 93])
        r["applied_force_peak_delta"] = abs(a[-3550:, 118:124] - h[-3550:, 118:124]).max()
        r["command_peak_delta"] = abs(b[-1420:, 5:11] - j[-1420:, 5:11]).max()
        results.append(r)
        print(
            name,
            round(r["z"], 4),
            round(r["residual"], 4),
            round(r["hold_residual"], 4),
            flush=True,
        )
    writecsv(root / "segments.csv", results)


if __name__ == "__main__":
    process(Path(sys.argv[1]), "--redo" in sys.argv)
