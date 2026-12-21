"""Local-only in-memory MJCF integration and detached finger bench. No native control bus."""

import copy
import hashlib
import json
import re
import traceback
from pathlib import Path
from xml.etree import ElementTree as ET

import mujoco as mj
import numpy as np
from check_e005 import ROOT, need, sha

from rua.evaluation.record import revision, run_dir, write_json
from rua.studio.native import SCENE, fingerprint
from rua.studio.sample_v2 import decode_rows, encode_rows, layout

WS = Path("../wbc_mujoco_minimal")
SCENE_FILE = WS / SCENE
ROBOT = SCENE_FILE.with_name("go2_x5.xml")
URDF = WS / "install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
FINGERS = ("gripper_joint", "joint8")


def asset_hashes():
    return dict(scene=fingerprint(SCENE_FILE), robot=sha(ROBOT), urdf=sha(URDF))


def xyz(text):
    return np.fromstring(text, sep=" ")


def vector(v):
    return " ".join(str(float(x)) for x in v)


def build(detached=False, object_on_bench=False, *, offset=0.0, xml_only=False):
    tree = ET.fromstring(re.sub(r"<!--.*?-->", "", ROBOT.read_text(), flags=re.S))
    design = ET.parse(URDF).getroot()
    tree.find("compiler").set("meshdir", str((ROBOT.parent / "assets").resolve()))
    # Preserve original inertial elements. Pads are project-authored proxy surfaces.
    parent = tree.find(".//body[@name='x5_link6']")
    fingers = []
    if detached:
        root = ET.fromstring(
            '<mujoco><compiler angle="radian" autolimits="true"/><option timestep=".002" integrator="implicitfast" cone="elliptic"/><worldbody/><actuator/><sensor/></mujoco>'
        )
    else:
        root = tree
        root.find(".//freejoint").set("name", "base_free")
        for key in root.findall("./keyframe/key"):
            for field in ("ctrl", "qpos"):
                key.set(field, key.get(field) + " 0 0")
    ref = 0.04 if detached and object_on_bench else 0.0
    for i, (name, side) in enumerate(zip(FINGERS, ("left", "right"), strict=True)):
        spec = design.find(f"./joint[@name='{name}']")
        move = xyz(spec.find("axis").get("xyz"))
        finger = parent.find(f"./body[@name='x5_link{7 + i}']")
        center = xyz(spec.find("origin").get("xyz"))
        need(np.allclose(center, xyz(finger.get("pos")), atol=1e-8, rtol=0), "mount")
        need(spec.find("limit").get("upper") == "0.044", "unrecognized travel")
        if detached:
            finger = copy.deepcopy(finger)
            for geom in finger.findall("geom"):
                finger.remove(geom)
            root.find("worldbody").append(finger)
            finger.set("pos", vector(center + ref * move))
        ET.SubElement(
            finger,
            "joint",
            name=name,
            type="slide",
            axis=vector(move),
            range="0 0.044",
            ref=str(ref),
            damping="2",
            armature="0.001",
            frictionloss="0",
        )
        local = xyz(design.find(f"./joint[@name='{side}_pad_joint']/origin").get("xyz"))
        ET.SubElement(
            finger,
            "geom",
            name=side + "_surface",
            type="box",
            size=".011 .002 .010",
            pos=vector(local + 0.002 * move),
            friction="0.8 0.005 0.0001",
            contype="1",
            conaffinity="1",
            condim="3",
        )
        ET.SubElement(finger, "site", name=side + "_inner", pos=vector(local), size=".001")
        ET.SubElement(
            root.find("actuator"),
            "position",
            name=side + "_drive",
            joint=name,
            kp="800",
            kv="15",
            ctrlrange="0 .044",
            forcerange="-8 8",
        )
        ET.SubElement(root.find("sensor"), "jointpos", name=side + "_encoder", joint=name)
        fingers.append(finger)
    eq = ET.SubElement(root, "equality")
    ET.SubElement(eq, "joint", joint1=FINGERS[1], joint2=FINGERS[0], polycoef="0 1 0 0 0")
    if object_on_bench:
        need(detached, "no load in native model")
        center = np.mean(
            [xyz(f.get("pos")) + xyz(f.find("site").get("pos")) for f in fingers], axis=0
        )
        world = root.find("worldbody")
        ET.SubElement(
            world, "geom", type="plane", pos=vector(center - [0, 0, 0.0201]), size=".3 .3 .01"
        )
        box = ET.SubElement(world, "body", name="coupon", pos=vector(center + [0, offset, 0]))
        ET.SubElement(box, "freejoint", name="coupon_free")
        ET.SubElement(
            box, "geom", name="coupon_geom", type="box", size=".020 .020 .020", mass=".05"
        )
    xml = ET.tostring(root, encoding="unicode")
    if xml_only:
        return xml
    return mj.MjModel.from_xml_string(xml), hashlib.sha256(xml.encode()).hexdigest()


def bench(folder, assets, loaded):
    m, h = build(True, loaded)
    d = mj.MjData(m)
    tag = "coupon" if loaded else "empty"
    spec = layout(m, h, assets, ["coupon_free"] if loaded else [])
    write_json(folder / (tag + ".json"), spec)
    rows = []
    contacts = []
    pads = [m.geom(f"{s}_surface").id for s in ("left", "right")]
    # Explicit 20 ms command packets and 2 ms integrations. Sequence is local to the fixture.
    targets = [0.040, 0.012, 0.040] if loaded else [0.040, 0.003, 0.040]
    start = 0.040 if loaded else 0.0
    samples = []
    peak = 0.0
    for target in targets:
        for tick in range(65):
            cmd = start + (target - start) * min(1.0, (tick + 1) / 50)
            seq = len(rows) + 1
            d.ctrl[:] = cmd
            for _ in range(10):
                mj.mj_step(m, d)
                peak = max(peak, float(abs(d.qvel[:2]).max()))
            mj.mj_forward(m, d)
            gap = float(d.site("left_inner").xpos[1] - d.site("right_inner").xpos[1])
            touch = [
                any({p, m.geom("coupon_geom").id} == set(pair) for pair in d.contact.geom)
                if loaded
                else False
                for p in pads
            ]
            if not loaded:
                need(d.ncon == 0, "unexpected free contact")
            contacts.append(dict(seq=seq, t=d.time, contact=touch, gap=gap, command=cmd))
            rows.append(
                dict(
                    seq=seq,
                    mono_ns=seq * 20000000,
                    sim=d.time,
                    control=d.time,
                    valid=1,
                    rx=[0, 0, seq],
                    applied=[0, 0, seq],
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
            )
        samples.append(
            dict(
                gap_mm=gap * 1000,
                contacts=touch,
                both_last_10=sum(all(c["contact"]) for c in contacts[-10:]),
            )
        )
        start = target
    blob = encode_rows(spec, rows)
    (folder / (tag + ".bin")).write_bytes(blob)
    write_json(folder / (tag + "_contacts.json"), contacts)
    restored = decode_rows(blob, spec)
    for a, b in zip(rows, restored, strict=True):
        for key in ("qpos", "qvel", "ctrl", "actuator_force", "sensors", "opening"):
            need(np.array_equal(a[key], b[key]), key)
    return dict(
        stages=samples,
        rows=len(rows),
        sha=hashlib.sha256(blob).hexdigest(),
        peak_speed=peak,
        peak_force=max(float(abs(r["actuator_force"]).max()) for r in rows),
        max_mismatch=max(float(abs(r["qpos"][0] - r["qpos"][1])) for r in rows),
        min_q=min(float(min(r["qpos"][:2])) for r in rows),
        max_q=max(float(max(r["qpos"][:2])) for r in rows),
        nq=m.nq,
        nv=m.nv,
        nu=m.nu,
    )


def main(folder):
    assets = asset_hashes()
    orig = mj.MjModel.from_xml_path(str(SCENE_FILE))
    m, h = build()
    need((m.nq, m.nv, m.nu) == (27, 26, 20), "dimensions")
    need(
        np.array_equal(m.body_mass, orig.body_mass) and np.all(m.body_inertia[1:] > 0),
        "inertia/mass",
    )
    need(np.array_equal(m.actuator_trnid[:18], orig.actuator_trnid), "native transmissions")
    need(
        all(
            m.joint(i).name == orig.joint(i).name and m.jnt_qposadr[i] == orig.jnt_qposadr[i]
            for i in range(1, orig.njnt)
        ),
        "native order",
    )
    write_json(folder / "layout.json", layout(m, h, assets))
    result = dict(
        **revision(),
        mujoco=mj.__version__,
        script=sha(Path(__file__)),
        assets=assets,
        model=h,
        dimensions=[m.nq, m.nv, m.nu],
        empty=bench(folder, assets, False),
        coupon=bench(folder, assets, True),
    )
    write_json(folder / "results.json", result)
    print(json.dumps(result))
    need(asset_hashes() == assets, "assets changed")
    for tag in ("empty", "coupon"):
        v = result[tag]
        a, b, c = v["stages"]
        need(
            a["gap_mm"] > 78 and c["gap_mm"] > 78 and v["min_q"] >= 0 and v["max_q"] <= 0.044,
            "travel",
        )
        need(not any(a["contacts"] + c["contacts"]) and v["max_mismatch"] < 0.001, "symmetry")
        need(v["peak_force"] <= 8 and v["peak_speed"] < 0.1, "fixture envelope")
        need(
            b["gap_mm"] < 9
            if tag == "empty"
            else b["both_last_10"] == 10 and 36 < b["gap_mm"] < 42,
            "contact",
        )


if __name__ == "__main__":
    folder = run_dir(ROOT, "fingers")
    print(folder, flush=True)
    try:
        main(folder)
    except Exception:
        (folder / "error.txt").write_text(traceback.format_exc())
        raise
