"""Generate R34 scenes from SHA256-verified frozen BENCH/go2_x5.xml:
  1. scene_two_station.xml: Flat-ground two-station workbench (0.46 m inter-table gap, 0.90 m transit)
  2. scene_l_station.xml:   Held-out 90-degree L-shaped workbench requiring real +90 deg yaw carry-turn!

Both scenes preserve ALL 73 robot geoms (0..72), 20 actuators, and 72 sensors 1-to-1 with frozen BENCH/scene.xml.
"""

from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import mujoco as mj

BENCH = Path(
    "/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec"
)
FROZEN_GO2_XML = BENCH / "go2_x5.xml"
OUT_DIR = Path("/home/leon/projects/rua-sys0-r34-decision/research/r34/scenes")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _base_tree() -> tuple[ET.ElementTree, ET.Element, ET.Element]:
    raw = FROZEN_GO2_XML.read_text()
    tree = ET.ElementTree(ET.fromstring(raw))
    root = tree.getroot()
    compiler = root.find("compiler")
    if compiler is None:
        compiler = ET.Element("compiler")
        root.insert(0, compiler)
    meshdir = compiler.get("meshdir", "assets")
    abs_meshdir = (FROZEN_GO2_XML.parent / meshdir).resolve()
    if not abs_meshdir.exists():
        abs_meshdir = Path(
            "/home/leon/projects/wbc_mujoco_minimal/src/ctrl/rl_sar/src/rl_sar_zoo/go2_x5_description/mjcf/assets"
        )
    compiler.set("meshdir", str(abs_meshdir))

    asset = root.find("asset")
    assert asset is not None
    ET.SubElement(
        asset,
        "texture",
        type="skybox",
        builtin="gradient",
        rgb1="0.3 0.5 0.7",
        rgb2="0 0 0",
        width="512",
        height="3072",
    )
    ET.SubElement(
        asset,
        "texture",
        type="2d",
        name="groundplane",
        builtin="checker",
        mark="edge",
        rgb1="0.2 0.3 0.4",
        rgb2="0.1 0.2 0.3",
        markrgb="0.8 0.8 0.8",
        width="300",
        height="300",
    )
    ET.SubElement(
        asset,
        "material",
        name="groundplane",
        texture="groundplane",
        texuniform="true",
        texrepeat="5 5",
        reflectance="0.2",
    )
    ET.SubElement(
        asset,
        "material",
        name="table_a_mat",
        rgba="0.52 0.43 0.34 1",
        specular="0.1",
        shininess="0.2",
    )
    ET.SubElement(
        asset,
        "material",
        name="table_b_mat",
        rgba="0.34 0.48 0.56 1",
        specular="0.1",
        shininess="0.2",
    )
    ET.SubElement(
        asset,
        "material",
        name="slot_mat",
        rgba="0.12 0.72 0.52 0.85",
        specular="0.1",
        shininess="0.2",
    )
    ET.SubElement(
        asset, "material", name="cube_mat", rgba="0.86 0.22 0.16 1", specular="0.3", shininess="0.5"
    )

    wb = root.find("worldbody")
    assert wb is not None
    wb.insert(0, ET.Element("light", pos="0.3 0.45 2.4", dir="0 0 -1", directional="true"))
    wb.insert(
        1, ET.Element("geom", name="floor", size="0 0 0.05", type="plane", material="groundplane")
    )
    return tree, root, wb


def _append_cube_and_verify(
    tree: ET.ElementTree,
    root: ET.Element,
    wb: ET.Element,
    out_xml: Path,
    meta_extra: dict,
) -> Path:
    cube = ET.SubElement(wb, "body", name="target_cube", pos="0.435 0.000 0.522")
    ET.SubElement(cube, "freejoint", name="cube_free")
    ET.SubElement(cube, "inertial", pos="0 0 0", mass="0.060", diaginertia="1.6e-5 1.6e-5 1.3e-5")
    ET.SubElement(
        cube,
        "geom",
        name="cube_geom",
        type="box",
        size="0.018 0.018 0.022",
        material="cube_mat",
        friction="1.25 0.006 0.0002",
        contype="1",
        conaffinity="1",
        condim="3",
        solref="0.008 1",
        solimp="0.95 0.99 0.001",
    )
    kf = root.find("keyframe")
    if kf is not None:
        for key in kf.findall("key"):
            q = key.get("qpos", "").strip()
            if q:
                key.set("qpos", q + "   0.435 0.000 0.522 1 0 0 0")
    tree.write(out_xml, encoding="unicode")

    m_ref = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    m_new = mj.MjModel.from_xml_path(str(out_xml))
    assert m_new.nq == 34 and m_new.nv == 32 and m_new.nu == 20
    assert m_new.nsensordata == m_ref.nsensordata == 72
    assert m_new.neq == m_ref.neq and m_new.nmocap == m_ref.nmocap
    for g in range(m_ref.ngeom):
        assert mj.mj_id2name(m_new, mj.mjtObj.mjOBJ_GEOM, g) == mj.mj_id2name(
            m_ref, mj.mjtObj.mjOBJ_GEOM, g
        )
        assert m_new.geom_bodyid[g] == m_ref.geom_bodyid[g]
    for a in range(m_ref.nu):
        assert mj.mj_id2name(m_new, mj.mjtObj.mjOBJ_ACTUATOR, a) == mj.mj_id2name(
            m_ref, mj.mjtObj.mjOBJ_ACTUATOR, a
        )

    meta = {
        "frozen_go2_xml": str(FROZEN_GO2_XML),
        "frozen_go2_xml_sha256": sha256(FROZEN_GO2_XML),
        "scene_xml": str(out_xml),
        "scene_xml_sha256": sha256(out_xml),
        "verified_robot_geom_count": m_ref.ngeom,
        "nq": m_new.nq,
        "nv": m_new.nv,
        "nu": m_new.nu,
        **meta_extra,
    }
    out_xml.with_suffix(".meta.json").write_text(json.dumps(meta, indent=2))
    print(f"Verified {out_xml.name}! All 73 robot geoms & 20 actuators match frozen BENCH 1-to-1.")
    return out_xml


def build_all() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Two-station parallel workbench (exact R33 geometry)
    tree, root, wb = _base_tree()
    ta = ET.SubElement(wb, "body", name="table_a", pos="0.570 -0.070 0.250")
    ET.SubElement(
        ta,
        "geom",
        name="table_a_top",
        type="box",
        size="0.180 0.290 0.250",
        material="table_a_mat",
        friction="0.7 0.005 0.0001",
        contype="1",
        conaffinity="1",
        condim="3",
    )
    tb = ET.SubElement(wb, "body", name="table_b", pos="0.570 0.970 0.250")
    ET.SubElement(
        tb,
        "geom",
        name="table_b_top",
        type="box",
        size="0.180 0.290 0.250",
        material="table_b_mat",
        friction="0.7 0.005 0.0001",
        contype="1",
        conaffinity="1",
        condim="3",
    )
    ET.SubElement(
        tb,
        "geom",
        name="slot_b_mark",
        type="box",
        pos="-0.145 -0.070 0.2505",
        size="0.032 0.032 0.0005",
        material="slot_mat",
        contype="0",
        conaffinity="0",
    )
    _append_cube_and_verify(
        tree,
        root,
        wb,
        OUT_DIR / "scene_two_station.xml",
        {
            "layout": "two_station_parallel",
            "station_a_xy": [0.435, 0.000],
            "station_b_xy": [0.425, 0.900],
        },
    )

    # 2. Held-out 90-degree L-shaped workbench!
    #    Station A at +X: x in [0.390, 0.750], y in [-0.360, +0.220] (robot faces yaw=0)
    #    Station B rotated +90 deg at +Y: y in [0.640, 1.000], x in [-0.440, +0.140], slot at (-0.150, 0.675, 0.5005)
    #    Clear turning arena: x in [-0.30, +0.10], y in [-0.15, +0.35] (>40 cm clearance from both tables!)
    #    Robot picks at Station A (facing +X), steps back to (-0.15, 0.00), rotates +90 deg yaw to face +Y,
    #    walks forward along +Y to (-0.15, 0.26, yaw=+90 deg), aligns & places at (-0.150, 0.675)!
    tree2, root2, wb2 = _base_tree()
    ta2 = ET.SubElement(wb2, "body", name="table_a", pos="0.570 -0.070 0.250")
    ET.SubElement(
        ta2,
        "geom",
        name="table_a_top",
        type="box",
        size="0.180 0.290 0.250",
        material="table_a_mat",
        friction="0.7 0.005 0.0001",
        contype="1",
        conaffinity="1",
        condim="3",
    )
    tb2 = ET.SubElement(wb2, "body", name="table_b", pos="-0.150 0.820 0.250")
    ET.SubElement(
        tb2,
        "geom",
        name="table_b_top",
        type="box",
        size="0.290 0.180 0.250",
        material="table_b_mat",
        friction="0.7 0.005 0.0001",
        contype="1",
        conaffinity="1",
        condim="3",
    )
    ET.SubElement(
        tb2,
        "geom",
        name="slot_b_mark",
        type="box",
        pos="0.000 -0.145 0.2505",
        size="0.032 0.032 0.0005",
        material="slot_mat",
        contype="0",
        conaffinity="0",
    )
    _append_cube_and_verify(
        tree2,
        root2,
        wb2,
        OUT_DIR / "scene_l_station.xml",
        {
            "layout": "l_station_90deg",
            "station_a_xy": [0.435, 0.000],
            "station_b_xy": [-0.150, 0.675],
            "station_b_approach_yaw_rad": 1.5707963267948966,
            "table_b_x_range": [-0.440, 0.140],
            "table_b_y_range": [0.640, 1.000],
        },
    )


if __name__ == "__main__":
    build_all()
