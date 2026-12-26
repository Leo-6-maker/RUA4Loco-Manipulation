"""Detached contact tests, model mapping and reversible serialization. No whole-body run."""

import sys
import traceback
from pathlib import Path

import mujoco as mj
import numpy as np
from check_e005 import need, read, sha
from check_finger_fixture import FINGERS, SCENE_FILE, asset_hashes, build

from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.sample_v2 import decode_rows, encode_rows, layout

ROOT = Path("outputs/SYS0")
CONFIG = read(Path("configs/experiments/SYS0.json"))


def scene(out):
    (out / "go2_x5.xml").write_text(build(xml_only=True))
    (out / "scene.xml").write_bytes(SCENE_FILE.read_bytes())
    m = mj.MjModel.from_xml_path(str(out / "scene.xml"))
    original = mj.MjModel.from_xml_path(str(SCENE_FILE))
    need((m.nq, m.nv, m.nu, m.nsensordata) == (27, 26, 20, 72), "dimensions")
    need(m.jnt_type[0] == mj.mjtJoint.mjJNT_FREE, "base")
    for name in (
        "body_mass",
        "body_inertia",
        "actuator_trnid",
        "actuator_gainprm",
        "actuator_biasprm",
        "actuator_forcerange",
        "sensor_adr",
        "sensor_dim",
        "sensor_objid",
        "sensor_type",
        "jnt_qposadr",
        "jnt_dofadr",
        "jnt_axis",
        "jnt_range",
    ):
        old = getattr(original, name)
        need(np.array_equal(old, getattr(m, name)[: len(old)]), name)
    for i in range(original.nu):
        need(m.actuator(i).name == original.actuator(i).name, "drive")
    for i in range(original.nsensor):
        need(m.sensor(i).name == original.sensor(i).name, "receiver")
    for i in range(1, original.njnt):
        need(m.joint(i).name == original.joint(i).name, "joint")
    spec = layout(m, sha(out / "go2_x5.xml"), asset_hashes())
    write_json(out / "layout.json", spec)
    d = mj.MjData(m)
    orig = mj.MjData(original)
    mj.mj_forward(original, orig)
    mj.mj_forward(m, d)
    for k in ("x5_ee", "imu"):
        np.testing.assert_allclose(d.site(k).xpos, orig.site(k).xpos, atol=1e-12, rtol=0)
    # Offline test vectors are the model default and compiled keyframes only.
    samples = []
    for i in range(m.nkey + 1):
        if i:
            mj.mj_resetDataKeyframe(m, d, i - 1)
            mj.mj_forward(m, d)
        samples.append(packet(i, d))
    codec(out / "vectors.bin", m, spec, samples)
    fingers = []
    for i, k in enumerate(FINGERS):
        body = m.body("x5_link" + str(7 + i))
        mesh = m.mesh(body.name)
        fingers.append(
            dict(
                joint=k,
                axis=m.joint(k).axis.tolist(),
                travel=m.joint(k).range.tolist(),
                mass=float(body.mass[0]),
                inertia=body.inertia.tolist(),
                mesh_vertices=int(mesh.vertnum[0]),
            )
        )
    return dict(
        fingers=fingers,
        nq=m.nq,
        nsensordata=m.nsensordata,
        xml=spec["model"],
        vectors=len(samples),
        assets=spec["assets"],
    )


def packet(i, d):
    gap = float(np.linalg.norm(d.site("left_inner").xpos - d.site("right_inner").xpos))
    return dict(
        seq=i + 1,
        mono_ns=(i + 1) * 20000000,
        sim=d.time,
        control=d.time,
        valid=1,
        rx=[0, 0, i + 1],
        applied=[0, 0, i + 1],
        coast=0,
        safety=0,
        qpos=d.qpos.copy(),
        qvel=d.qvel.copy(),
        ctrl=d.ctrl.copy(),
        actuator_force=d.actuator_force.copy(),
        sensors=d.sensordata.copy(),
        opening=[gap],
        mocap=[],
    )


def codec(file, m, spec, samples):
    blob = encode_rows(spec, samples)
    file.write_bytes(blob)
    got = decode_rows(blob, spec)
    replay = mj.MjData(m)
    for a, b in zip(samples, got, strict=True):
        for key in spec["fields"]:
            need(np.array_equal(a[key], b[key]), key)
        replay.qpos[:] = b["qpos"]
        mj.mj_forward(m, replay)
        gap = np.linalg.norm(replay.site("left_inner").xpos - replay.site("right_inner").xpos)
        need(abs(gap - a["opening"][0]) < 1e-10, "gap")
    return sha(file)


def test_contact(folder, offset):
    folder.mkdir()
    loaded = offset is not None
    m, h = build(True, loaded, offset=offset or 0)
    d = mj.MjData(m)
    spec = layout(m, h, asset_hashes(), ["coupon_free"] if loaded else [])
    rows = []
    history = []
    start = 0.04 if loaded else 0.0
    limit = CONFIG["bench"]
    for stage, target in [("open", 0.04), ("close", 0.012 if loaded else 0.003), ("release", 0.04)]:
        for tick in range(65):
            u = start + (target - start) * min(1.0, (tick + 1) / 50)
            d.ctrl[:] = u
            peak = 0.0
            for _ in range(10):
                mj.mj_step(m, d)
                peak = max(peak, float(np.abs(d.qvel[:2]).max()))
            mj.mj_forward(m, d)
            p = packet(len(rows), d)
            rows.append(p)
            gap = p["opening"][0]
            contacts = {}
            for side in ("left", "right"):
                matches = [
                    -c.dist
                    for c in d.contact
                    if loaded
                    and set(c.geom) == {m.geom(side + "_surface").id, m.geom("coupon_geom").id}
                ]
                contacts[side] = max(matches, default=0.0)
            history.append(
                dict(
                    stage=stage,
                    t=d.time,
                    cmd=u,
                    opening=gap,
                    error=gap - 0.001048 - 2 * u,
                    penetration=contacts,
                    both=all(x > 0 for x in contacts.values()),
                    force=float(np.abs(d.actuator_force).max()),
                    speed=peak,
                    pos=d.body("coupon").xpos.tolist() if loaded else [],
                    mismatch=abs(float(d.qpos[0] - d.qpos[1])),
                )
            )
        start = target
    write_json(folder / "observations.json", history)
    data = codec(folder / "motion.bin", m, spec, rows)
    a, b, c = [x for x in history if x["stage"] in ("open", "close", "release")][64::65]
    closed = history[120:130]
    slip = max(np.linalg.norm(np.subtract(j["pos"], closed[0]["pos"])) for j in closed)

    def peak(field):
        return max(x[field] for x in history)

    both = sum(x["both"] for x in closed)
    residual = sum(any(x["penetration"].values()) for x in history[-10:])
    ok = (
        a["opening"] > 0.078
        and c["opening"] > 0.078
        and not residual
        and not any(a["penetration"].values())
        and peak("force") <= limit["max_force_N"]
        and peak("speed") < limit["max_speed_m_s"]
        and peak("mismatch") < limit["max_symmetry_m"]
        and all(np.all((x["qpos"][:2] >= 0) & (x["qpos"][:2] <= 0.044)) for x in rows)
        and slip <= limit["max_slip_m"]
        and (
            both == 10 and limit["min_loaded_mm"] < b["opening"] * 1000 < limit["max_loaded_mm"]
            if loaded
            else b["opening"] < 0.009
        )
    )
    return dict(
        offset=offset,
        passed=bool(ok),
        gap_mm=[1000 * x["opening"] for x in (a, b, c)],
        error_mm=[1000 * x["error"] for x in (a, b, c)],
        force=peak("force"),
        speed=peak("speed"),
        mismatch=peak("mismatch"),
        both=both,
        slip_mm=float(1000 * slip),
        release_residual=residual,
        depth_mm=1000 * max(max(x["penetration"].values()) for x in history),
        sha=data,
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "bench")
    print(out, flush=True)
    write_json(
        out / "registration.json",
        dict(
            **revision(),
            script=sha(Path(__file__)),
            config=CONFIG,
            mujoco=mj.__version__,
            argv=sys.argv,
        ),
    )
    try:
        model = scene(out)
        print(model)
        tests = []
        for i, offset in enumerate(CONFIG["bench"]["offset_m"]):
            for repeat in range(CONFIG["bench"]["repeats"]):
                tests.append(test_contact(out / f"{i}_{repeat}", offset))
                if not repeat:
                    print(tests[-1])
        write_json(out / "result.json", dict(model=model, tests=tests))
        need(all(r["passed"] for r in tests), "fixture")
    except Exception:
        (out / "failure.txt").write_text(traceback.format_exc())
        raise
