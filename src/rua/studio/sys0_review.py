"""Read-only Go2-X5 replay. Keep the default Studio model and worker untouched."""

import json
import re

import mujoco as mj
from PyQt5.QtWidgets import QPushButton

from rua.studio.desktop import Window
from rua.studio.native import digest, fingerprint
from rua.studio.panels import button


def display_model(root, archive, index_hash, scene, scene_hash, source_hash, *, bench_root=None):
    index = root / "archive" / archive / "index.json"
    if digest(index) != index_hash or fingerprint(scene) != source_hash:
        raise ValueError("Unrecognized recording or mesh set")
    ((bench, model_hash),) = {
        (item["bench"], item["hand_model"]) for item in json.loads(index.read_bytes()).values()
    }
    path = (bench_root or root / "bench") / bench
    xml = path / "go2_x5.xml"
    if digest(xml) != model_hash or digest(path / "scene.xml") != scene_hash:
        raise ValueError("Recording and display model differ")
    assets = {p.name: p.read_bytes() for p in (scene.parent / "assets").glob("*.obj")}
    assets[xml.name] = re.sub(rb'meshdir="[^"]+"', b'meshdir="."', xml.read_bytes())
    m = mj.MjModel.from_xml_string((path / "scene.xml").read_text(encoding="utf8"), assets)
    if (m.nq, m.nv, m.nu) != (27, 26, 20):
        raise ValueError("Unexpected finger layout")
    m.vis.global_.offwidth = 960
    m.vis.global_.offheight = 600
    return model_hash, m, mj.MjData(m)


class Sys0Review(Window):
    def __init__(self, worker, native):
        super().__init__(worker, None, idle_preview=False)
        self.setWindowTitle(f"RUA Studio  /  SYS0 空载预检  /  MuJoCo {mj.__version__}")
        self.view.native = native
        self.category.blockSignals(True)
        self.category.clear()
        self.category.addItem("SYS0 · 原生空载预检", "SYS0")
        self.category.blockSignals(False)
        self.select(1)
        self.nav[1].setEnabled(False)
        self.panels[1].box.insertWidget(1, button("夹爪特写", self.focus_hand))
        for w in (
            self.nav[0],
            self.nav[2],
            self.back,
            self.review.text,
            self.review.state,
            self.review.other,
        ):
            w.hide()
        for btn in self.review.findChildren(QPushButton):
            if btn.text() == "保存观察":
                btn.hide()

    def focus_hand(self):
        if not self.frames:
            return
        cam = self.view.camera
        cam.lookat[:] = self.frames[self.index]["ee"]
        cam.distance = 0.32
        cam.azimuth = 145
        cam.elevation = -44
        self.view.dirty = True

    def receive(self, topic, data):
        super().receive(topic, data)
        if topic == "review" and data[0] == self.key:
            self.review.jump()
            record = self.catalogue[self.key][2]
            label = record if " · " in record else "仅空载预检"
            self.meta.setText(f"{self.key[-8:]}   ·   {label}   ·   未执行抓取")

    def tick(self):
        super().tick()
        if self.frames:
            f = self.frames[self.index]
            self.link.setText("只读回放  /  已记录状态")
            gap = f"{1000 * f['gap']:.2f}" if f["t"] else "—"
            self.position.setText(
                f"SIM {f['t']:.3f} s    #{f['hand_seq']}    开度 {gap} mm    目标 {1.048 + 2000 * f['command']:.2f} mm"
            )
