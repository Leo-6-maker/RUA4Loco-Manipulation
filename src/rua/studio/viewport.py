"""Native OpenGL MuJoCo visualization of a copy of an observed pose."""

import hashlib
import os
import time
from collections import deque
from pathlib import Path

import mujoco as mj
import numpy as np
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen
from PyQt5.QtWidgets import QWidget

from rua.studio.native import NativeModel


class Viewport(QWidget):
    def __init__(self):
        super().__init__()
        xml = Path(__file__).resolve().parents[3] / "assets/mujoco/mobile.xml"
        raw = xml.read_bytes()
        self.digest = hashlib.sha256(raw).hexdigest()
        self.model = mj.MjModel.from_xml_string(raw.decode())
        self.data = mj.MjData(self.model)
        self.camera = mj.MjvCamera()
        self.renderer = mj.Renderer(self.model, height=600, width=960)
        self.renderer.scene.flags[mj.mjtRndFlag.mjRND_REFLECTION] = False
        self.simple = (self.digest, self.model, self.data)
        self.native = None
        self.native_active = False
        self.failure = ""
        self.profile = None
        self.history = deque(maxlen=120)
        self.image = None
        self.frame = None
        self.setMinimumSize(430, 310)
        self.home()

    def home(self):
        mj.mjv_defaultFreeCamera(self.model, self.camera)
        self.camera.lookat[:] = [0.05, 0, 0.33] if self.native_active else [0.62, 0, 0.24]
        self.camera.distance = 1.48
        self.camera.azimuth = 111
        self.camera.elevation = -28
        self.dirty = True

    def mousePressEvent(self, event):
        self.last = event.pos()

    def mouseMoveEvent(self, event):
        if not event.buttons() or not hasattr(self, "last"):
            return
        delta = event.pos() - self.last
        self.last = event.pos()
        mode = (
            mj.mjtMouse.mjMOUSE_MOVE_V
            if event.buttons() & Qt.RightButton
            else mj.mjtMouse.mjMOUSE_ROTATE_V
        )
        mj.mjv_moveCamera(
            self.model,
            mode,
            delta.x() / self.height(),
            delta.y() / self.height(),
            self.renderer.scene,
            self.camera,
        )
        self.dirty = True

    def wheelEvent(self, event):
        self.camera.distance = max(
            0.25, min(4, self.camera.distance * 0.88 ** (event.angleDelta().y() / 120))
        )
        self.dirty = True

    def switch_model(self, native):
        if native == self.native_active:
            return
        if native and self.native is None:
            if self.failure:
                return
            try:
                m = NativeModel(Path(os.environ["RUA_GO2_SCENE"]))
                m.model.vis.global_.offwidth = 960
                m.model.vis.global_.offheight = 600
                self.native = (m.digest, m.model, m.data)
            except (KeyError, ValueError, OSError, RuntimeError, AssertionError) as exc:
                self.failure = "无法加载原生场景，请核对 RUA_GO2_SCENE 和模型版本"
                self.setToolTip(str(exc))
                return
        self.renderer.close()
        self.digest, self.model, self.data = self.native if native else self.simple
        self.renderer = mj.Renderer(self.model, height=600, width=960)
        self.renderer.scene.flags[mj.mjtRndFlag.mjRND_REFLECTION] = False
        # One reversible display-only change. Leave the source MJCF and data alone.
        if native and os.environ.get("RUA_STUDIO_SHADOWS") != "1":
            self.renderer.scene.flags[mj.mjtRndFlag.mjRND_SHADOW] = False
        self.native_active = native
        self.history.clear()
        self.home()

    def trails(self, frame):
        if self.history:
            prev = self.history[-1]
            if prev["run"] != frame["run"] or not 0 <= frame["t"] - prev["t"] < 0.18:
                self.history.clear()
        if not self.history or self.history[-1]["t"] != frame["t"]:
            self.history.append(frame)
        scene = self.renderer.scene
        for key, color in (("ee", [0.05, 0.96, 0.79, 1]), ("desired", [1.0, 0.52, 0.02, 1])):
            if frame.get(key) is None:
                continue
            for item in self.history:
                point = item.get(key)
                if point is None or scene.ngeom >= scene.maxgeom:
                    continue
                r = 0.005 if item is self.history[-1] else 0.0015
                mj.mjv_initGeom(
                    scene.geoms[scene.ngeom],
                    mj.mjtGeom.mjGEOM_SPHERE,
                    np.full(3, r),
                    np.array(point),
                    np.eye(3).ravel(),
                    np.array(color, dtype=np.float32),
                )
                scene.ngeom += 1

    def show_frame(self, frame):
        if self.frame is frame and not self.dirty:
            return
        self.dirty = False
        self.frame = frame
        self.image = None
        if frame and frame["source"] != "mock":
            self.switch_model(frame["source"] == "native")
        if frame and frame.get("model") == self.digest:
            start = time.perf_counter()
            self.data.qpos[:] = frame["q"]
            mj.mj_forward(self.model, self.data)
            forward = time.perf_counter()
            self.renderer.update_scene(self.data, camera=self.camera)
            if self.native_active:
                if not np.allclose(self.data.site("x5_ee").xpos, frame["ee"], atol=1e-6):
                    self.failure = "TCP 不匹配，拒绝显示该帧"
                    self.update()
                    return
                self.trails(frame)
            scene = time.perf_counter()
            rgb = self.renderer.render()
            rendered = time.perf_counter()
            h, w, _ = rgb.shape
            self.image = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
            if self.profile is not None:
                self.profile.append(
                    [
                        frame["t"],
                        (forward - start) * 1000,
                        (scene - forward) * 1000,
                        (rendered - scene) * 1000,
                        (time.perf_counter() - rendered) * 1000,
                    ]
                )
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#243340"))
        f = self.frame
        if not f:
            p.setPen(QColor("white"))
            p.drawText(self.rect(), Qt.AlignCenter, "等待仿真数据 …")
            return
        if self.image is not None:
            scale = min(self.width() / 960, self.height() / 600)
            w, h = 960 * scale, 600 * scale
            p.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), self.image)
        elif f["source"] == "mock":
            self.draw_mock(p, f)
        else:
            p.setPen(QColor("white"))
            p.drawText(
                self.rect(),
                Qt.AlignCenter,
                self.failure or "模型版本不同，请重新打开工作台并核对记录版本",
            )
            return
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(12, 28, 42, 208))
        p.drawRoundedRect(QRectF(16, 16, 240, 36), 8, 8)
        p.setFont(QFont("Consolas", 11, QFont.Bold))
        p.setPen(QColor("#57dfd1"))
        p.drawText(29, 39, f"{f['t']:05.2f}s")
        p.setPen(QColor("#effbff"))
        p.drawText(103, 39, f["skill"])
        if f["source"] != "mock":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(12, 28, 42, 195))
            p.drawRoundedRect(QRectF(16, self.height() - 47, 307, 31), 6, 6)
            p.setPen(QColor("#effbff"))
            p.setFont(QFont("Consolas", 10))
            p.drawText(
                28,
                self.height() - 26,
                "TCP   {:+.3f}   {:+.3f}   {:+.3f}  m".format(*tuple(f["ee"])),
            )

    def draw_mock(self, p, f):
        w, h = self.width(), self.height()

        def xy(v):
            return QPointF(w * (0.12 + v[0] * 0.74), h * (0.73 - v[2] * 1.12))

        p.setPen(QPen(QColor("#51606c"), 2))
        p.drawLine(30, int(0.73 * h), w - 30, int(0.73 * h))
        p.setPen(QPen(QColor("#a2bbc4"), 7))
        p.drawLine(xy(f["base"]), xy(f["ee"]))
        for name, label, color in [
            ("base", "BASE", "#6abaeb"),
            ("ee", "TCP", "#46e2c4"),
            ("cube", "CUBE", "#ff776d"),
        ]:
            point = xy(f[name])
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(point, 13, 13)
            p.setPen(QColor("white"))
            p.drawText(point + QPointF(-17, 34 if name == "cube" else -23), label)
        p.drawText(24, h - 28, "E001   /   Mock     ·     X–Z 离散观测示意图     ·     无物理轨迹")
