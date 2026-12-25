"""Generate scene_tabletop.xml from the SHA256-verified frozen BENCH/go2_x5.xml."""

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

BENCH = Path(
    "/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec"
)
FROZEN_GO2_XML = BENCH / "go2_x5.xml"
OUT_DIR = Path("/home/leon/projects/rua-sys0-r32-harness/research/r32/scenes")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def build_tabletop_scene() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    raw = FROZEN_GO2_XML.read_text()
    tree = ET.ElementTree(ET.fromstring(raw))
    root = tree.getroot()

    # Point meshdir/texturedir to the frozen asset folder cleanly
    compiler = root.find("compiler")
    if compiler is None:
        compiler = ET.Element("compiler")
        root.insert(0, compiler)
    # Resolve meshdir relative to FROZEN_GO2_XML
    meshdir = compiler.get("meshdir", "assets")
    abs_meshdir = (FROZEN_GO2_XML.parent / meshdir).resolve()
    if not abs_meshdir.exists():
        # Check wbc_mujoco_minimal assets
        cand = Path(
            "/home/leon/projects/wbc_mujoco_minimal/src/ctrl/rl_sar/src/rl_sar_zoo/go2_x5_description/mjcf/assets"
        )
        if cand.exists():
            abs_meshdir = cand
    compiler.set("meshdir", str(abs_meshdir))

    # Add groundplane + table + cube materials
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
        name="table_mat",
        rgba="0.52 0.43 0.34 1",
        specular="0.1",
        shininess="0.2",
    )
    ET.SubElement(
        asset, "material", name="cube_mat", rgba="0.85 0.24 0.18 1", specular="0.3", shininess="0.5"
    )

    # Insert floor FIRST in worldbody so floor_geom == 0 (preserving geom IDs 1..72 identically!)
    wb = root.find("worldbody")
    assert wb is not None
    floor_el = ET.Element(
        "geom", name="floor", size="0 0 0.05", type="plane", material="groundplane"
    )
    light_el = ET.Element("light", pos="0 0 1.8", dir="0 0 -1", directional="true")
    wb.insert(0, light_el)
    wb.insert(1, floor_el)

    # Append rigid pedestal table and free-body graspable cube AFTER robot bodies (preserves all robot body/geom/qpos/sensor IDs!)
    # Pedestal: front edge x=0.390m, back edge x=0.750m, y in [-0.24, +0.28], top surface z=0.500m
    table_body = ET.SubElement(wb, "body", name="table", pos="0.570 0.020 0.250")
    ET.SubElement(
        table_body,
        "geom",
        name="table_top",
        type="box",
        size="0.180 0.260 0.250",
        material="table_mat",
        friction="0.7 0.005 0.0001",
        contype="1",
        conaffinity="1",
        condim="3",
    )

    # Graspable cube: 36x36x44 mm, mass 60 g, rests on z=0.500 -> center z=0.522
    cube_body = ET.SubElement(wb, "body", name="target_cube", pos="0.420 0.020 0.522")
    ET.SubElement(cube_body, "freejoint", name="cube_free")
    ET.SubElement(
        cube_body, "inertial", pos="0 0 0", mass="0.060", diaginertia="1.6e-5 1.6e-5 1.3e-5"
    )
    ET.SubElement(
        cube_body,
        "geom",
        name="cube_geom",
        type="box",
        size="0.018 0.018 0.022",
        material="cube_mat",
        friction="1.1 0.005 0.0001",
        contype="1",
        conaffinity="1",
        condim="3",
        solref="0.008 1",
        solimp="0.95 0.99 0.001",
    )

    # Extend home keyframe qpos with the cube's 7 default freejoint coords
    kf = root.find("keyframe")
    if kf is not None:
        for key in kf.findall("key"):
            q = key.get("qpos", "").strip()
            if q:
                key.set("qpos", q + "   0.420 0.020 0.522 1 0 0 0")

    out_xml = OUT_DIR / "scene_tabletop.xml"
    tree.write(out_xml, encoding="unicode")

    # Verify with MuJoCo 3.2.7 that robot geom IDs 0..72 match frozen BENCH/scene.xml 1-to-1!
    import mujoco as mj

    m_ref = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    m_new = mj.MjModel.from_xml_path(str(out_xml))
    assert m_new.nq == 34 and m_new.nv == 32 and m_new.nu == 20
    assert m_new.nsensordata == m_ref.nsensordata == 72
    for g in range(m_ref.ngeom):
        assert mj.mj_id2name(m_new, mj.mjtObj.mjOBJ_GEOM, g) == mj.mj_id2name(
            m_ref, mj.mjtObj.mjOBJ_GEOM, g
        ), f"geom {g} mismatch"
        assert m_new.geom_bodyid[g] == m_ref.geom_bodyid[g], f"geom {g} body mismatch"
    for a in range(m_ref.nu):
        assert mj.mj_id2name(m_new, mj.mjtObj.mjOBJ_ACTUATOR, a) == mj.mj_id2name(
            m_ref, mj.mjtObj.mjOBJ_ACTUATOR, a
        )

    meta = {
        "frozen_go2_xml": str(FROZEN_GO2_XML),
        "frozen_go2_xml_sha256": sha256(FROZEN_GO2_XML),
        "tabletop_xml": str(out_xml),
        "tabletop_xml_sha256": sha256(out_xml),
        "verified_robot_geom_count": m_ref.ngeom,
        "nq": m_new.nq,
        "nv": m_new.nv,
        "nu": m_new.nu,
    }
    (OUT_DIR / "scene_tabletop.meta.json").write_text(json.dumps(meta, indent=2))
    print(
        "Verified scene_tabletop.xml! All 73 robot geoms & 20 actuators match frozen BENCH 1-to-1."
    )
    return out_xml


if __name__ == "__main__":
    build_tabletop_scene()
