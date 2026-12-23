"""Read-only playback of native cold starts, preserving stationary wall time."""

import json
from bisect import bisect_right
from time import monotonic

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import QComboBox, QSlider, QVBoxLayout, QWidget

from rua.studio.native import digest
from rua.studio.panels import button, label, row
from rua.studio.viewport import Viewport


class StartupReview(QWidget):
    def __init__(self, folder, meta, native, details):
        super().__init__()
        path = folder / "frames.jsonl"
        if digest(path) != meta["frames"]:
            raise ValueError("recording changed")
        self.frames = [json.loads(line) for line in path.read_bytes().splitlines()]
        self.archive_arm = meta.get("source_kind") == "E003"
        nq = 25 if self.archive_arm else 27
        if native[1].nq != nq:
            raise ValueError("model dimension mismatch")
        self.timeline = [x["elapsed"] for x in self.frames]
        if (
            len(self.frames) != meta["count"]
            or any(y <= x for x, y in zip(self.timeline, self.timeline[1:], strict=False))
            or any(
                f["model"] != native[0]
                or f["cycle"] != i
                or len(f["q"]) != nq
                or f["run"] != meta["run"]
                for i, f in enumerate(self.frames, 1)
            )
        ):
            raise ValueError("bad frame mapping")
        labels = (
            {
                "实测 · FSM 已进入 GetUp": "接收 · GetUp 已激活日志",
                "实测 · 正式完成行接收": "接收 · 正式起立完成日志",
                "实测 · FSM 已进入 RL": "接收 · RL 已激活日志",
            }
            if meta.get("title", "").startswith("SYS0-R14")
            else {}
        )
        self.markers = sorted(
            ((labels.get(label, label), index) for label, index in meta["markers"].items()),
            key=lambda p: p[1],
        )
        heading = meta.get("title", "SYS0-R13   /   X1  ·  7bf8a6e5")
        self.setWindowTitle("RUA Studio  /  " + heading + " · 原生启动回放")
        self.setObjectName("window")
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 15, 18, 15)
        box.setSpacing(9)
        box.addLayout(
            row(
                label("RUA Studio", "brand"),
                label(heading, "title"),
                None,
                label("原生记录  ·  只读", "teal"),
                button(meta.get("button", "定步与退出对照"), details),
            )
        )
        box.addWidget(
            label(
                meta.get(
                    "summary",
                    "启动超时    周期 616 已读取按键 1，起立条件推算在周期 634 才满足。未进入 WBC。",
                ),
                "title",
            )
        )
        box.addWidget(
            label(
                "按采集墙钟播放，保留仿真时间为零时的停顿。青色轨迹为实测 TCP。可拖动旋转视角、滚轮缩放。",
                "muted",
            )
        )
        self.view = Viewport()
        self.view.native = native
        box.addWidget(self.view, 1)
        self.clocktext = label("", "value")
        self.position = label("", "teal")
        box.addLayout(row(self.clocktext, None, self.position))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, len(self.frames) - 1)
        box.addWidget(self.slider)
        self.select = QComboBox()
        self.select.addItem("定位事件…", -1)
        for key, i in self.markers:
            self.select.addItem(f"{i + 1}    {key}", i)
        self.speed = QComboBox()
        for value in (0.1, 0.25, 0.5, 1, 2):
            self.speed.addItem(f"{value} ×", value)
        self.speed.setCurrentIndex(3)
        self.clock = QTimer(self)
        self.clock.setInterval(32)
        self.play = button("播放", self.toggle, "primary")
        box.addLayout(
            row(
                self.play,
                button("回到开头", lambda: self.seek(0)),
                button("上一帧", lambda: self.seek(self.slider.value() - 1)),
                button("下一帧", lambda: self.seek(self.slider.value() + 1)),
                self.speed,
                None,
                self.select,
                button("复位视角", self.home),
            )
        )
        self.clock.timeout.connect(self.tick)
        self.slider.sliderPressed.connect(self.pause)
        self.slider.valueChanged.connect(self.paint_frame)
        self.select.activated.connect(self.jump)
        self.speed.activated.connect(self.pause)
        # Setting the slider to its initial zero does not emit valueChanged.
        self.seek(meta.get("initial", 615))
        if self.view.frame is None:
            self.paint_frame(self.slider.value())

    def home(self):
        self.view.home()
        self.paint_frame(self.slider.value())

    def jump(self, index):
        pos = self.select.itemData(index)
        if pos >= 0:
            self.seek(pos)

    def seek(self, index):
        self.pause()
        self.slider.setValue(index)

    def paint_frame(self, index):
        f = self.frames[index]
        self.view.show_frame(f)
        self.clocktext.setText(
            f"{index + 1} / {len(self.frames)}    墙钟 {f['elapsed']:.3f} s    仿真 {f['t']:.3f} s    基座 Z {1000 * f['base'][2]:.1f} mm"
        )
        if self.archive_arm:
            self.position.setText(f"历史 · {f['skill']}    TCP Z {f['ee'][2] * 1000:.2f} mm")
        else:
            self.position.setText(f"足接触位 {f['foot']:04b}    指间距 {f['gap_mm']:.3f} mm")
        self.select.setCurrentIndex(max(0, self.select.findData(index)))

    def tick(self):
        t = self.start + (monotonic() - self.at) * self.speed.currentData()
        self.slider.setValue(bisect_right(self.timeline, t) - 1)
        if t >= self.timeline[-1]:
            self.pause()

    def pause(self):
        self.clock.stop()
        self.play.setText("播放")

    def toggle(self):
        if self.clock.isActive():
            self.pause()
            return
        if self.slider.value() == self.slider.maximum():
            self.seek(0)
        self.start = self.timeline[self.slider.value()]
        self.at = monotonic()
        self.clock.start()
        self.play.setText("暂停")

    def closeEvent(self, event):
        self.pause()
        self.view.renderer.close()
        super().closeEvent(event)
