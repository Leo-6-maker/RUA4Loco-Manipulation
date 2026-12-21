"""Reusable widgets for the local Windows viewer."""

from functools import partial

from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rua.studio.theme import FAULT_NAMES, SKILL_NAMES, STATES, SWITCHES, TASK_NAMES


def label(text="", style=""):
    w = QLabel(text)
    w.setObjectName(style)
    return w


def button(title, fn, style=""):
    b = QPushButton(title)
    b.setObjectName(style)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda _checked: fn())
    return b


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for item in items:
        if item is None:
            layout.addStretch()
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return layout


def combo(items):
    w = QComboBox()
    for key, title in items.items():
        w.addItem(title, key)
    return w


def number(low, high, value):
    spin = QDoubleSpinBox()
    spin.setDecimals(3)
    spin.setRange(low, high)
    spin.setSingleStep(0.01)
    spin.setValue(value)
    spin.setSuffix(" m")
    return spin


class Card(QFrame):
    def __init__(self, padding=14):
        super().__init__()
        self.setObjectName("card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(padding, padding, padding, padding)
        self.box.setSpacing(9)


class Trace(QWidget):
    def __init__(self):
        super().__init__()
        self.series = []
        self.index = 0
        self.setFixedHeight(64)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("#f2f6f9"))
        if not self.series:
            return
        peak = max([10] + [v for t, v in self.series if v is not None])
        span = max(0.001, self.series[-1][0])
        points = QPolygonF()
        p.setPen(QPen(QColor("#0e9488"), 2))
        for t, v in self.series:
            if v is None:
                if not points.isEmpty():
                    p.drawPolyline(points)
                points = QPolygonF()
            else:
                points.append(QPointF(3 + (self.width() - 6) * t / span, 58 - 52 * v / peak))
        if not points.isEmpty():
            p.drawPolyline(points)
        x = int(
            3 + (self.width() - 6) * self.series[min(self.index, len(self.series) - 1)][0] / span
        )
        p.setPen(QPen(QColor("#ea922b"), 2))
        p.drawLine(x, 0, x, 64)


class Inspector(Card):
    def __init__(self):
        super().__init__()
        self.state = label("连接中", "teal")
        self.box.addLayout(row(label("仿真状态", "title"), None, self.state))
        self.task = label("", "muted")
        self.box.addWidget(self.task)
        self.telemetry = label("", "code")
        self.telemetry.setWordWrap(True)
        self.box.addWidget(self.telemetry)
        grid = QGridLayout()
        self.values = {}
        for i, name in enumerate(("末端至方块", "方块高度", "夹爪开度", "双指接触")):
            grid.addWidget(label(name, "muted"), (i // 2) * 2, i % 2)
            self.values[name] = label("—", "value")
            grid.addWidget(self.values[name], (i // 2) * 2 + 1, i % 2)
        self.box.addLayout(grid)
        self.outcome = label("", "teal")
        self.box.addWidget(self.outcome)
        self.details = label("", "muted")
        self.box.addWidget(self.details)
        self.box.addWidget(label("执行记录     /     仿真秒", "muted"))
        self.events = label("", "code")
        self.events.setWordWrap(True)
        self.events.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.box.addWidget(self.events)

    def update_state(self, f, paused):
        if not f:
            self.hide()
            return
        self.show()
        native = f["source"] == "native"
        self.telemetry.setVisible(native)
        for j in range(3, self.box.count()):
            child = self.box.itemAt(j)
            if child.widget():
                child.widget().setVisible(not native)
            if child.layout():
                for k in range(child.layout().count()):
                    child.layout().itemAt(k).widget().setVisible(not native)
        if native:
            self.state.setText(f["mode"])
            self.task.setText("Go2-X5    /    " + f["skill"] + "    /    world")
            lines = []
            for key in ("base", "mount", "tcp", "reference"):
                v = f.get(key)
                if v is None:
                    continue
                lines.extend(
                    [
                        key.upper() + "    XYZ (m)    q (xyzw)",
                        "  ".join(f"{x:+.4f}" for x in v[:3]),
                        "  ".join(f"{x:+.3f}" for x in v[3:7]),
                        "",
                    ]
                )
            if f["err"] is not None:
                lines.append(f"TCP error    {f['err']:.2f} mm")
            if f.get("controller_time") is not None:
                lines.append(f"MPC clock    {f['controller_time']:.3f} s")
            self.telemetry.setText("\n".join(lines))
            return
        self.state.setText("已暂停" if paused else STATES[f["state"]])
        name = "初始场景" if f["name"] == "ready" else f["name"]
        self.task.setText(
            "   ·   ".join(
                (
                    TASK_NAMES.get(name, SKILL_NAMES.get(name, name)),
                    FAULT_NAMES.get(f.get("fault"), f.get("fault") or "Mock"),
                    "Seed " + str(f.get("seed", "—")),
                )
            )
        )
        z = f["q"][11] if "q" in f else f["cube"][2]
        values = (
            f"{f['err']:.3f} mm" if f["err"] < 1 else f"{f['err']:.1f} mm",
            f"{z * 1000:.1f} mm",
            f"{f['width'] * 1000:.1f} mm",
            f"{f['contacts']} / 2" if "contacts" in f else "—",
        )
        for field, value in zip(self.values.values(), values, strict=True):
            field.setText(value)
        m = f.get("metrics") or {}
        brief = "双指持物" if f["held"] else "未持物"
        success = m.get("task_success")
        if success is not None:
            brief += "    ·    物理目标达成" if success else "    ·    物理目标未达成"
        if m.get("false_success"):
            brief += "   ·   误报"
        self.outcome.setText(brief)
        self.details.setText(
            f"局部恢复  {f.get('retries', '—')}      重规划  {f.get('replans', '—')}"
        )
        lines = []
        for t, skill, result in f["events"][-7:]:
            color = "#088277" if result in ("completed", "verified") else "#b4442d"
            lines.append(f"{t:5.2f}  {skill:15s} <span style='color:{color}'>{result}</span>")
        self.events.setText(
            "<pre style='margin:0; font:9pt Consolas'>" + "<br>".join(lines) + "</pre>"
            if lines
            else "—"
        )


class Manual(Card):
    def __init__(self, send):
        super().__init__()
        self.send = send
        self.busy = self.paused = False
        self.launch = []
        self.status = label("就绪", "teal")
        self.box.addLayout(row(label("简化小车  ·  独立测试", "title"), None, self.status))
        self.task = combo(TASK_NAMES)
        go = button("运行任务", lambda: self.start(self.task.currentData()), "primary")
        self.launch.append(go)
        self.box.addLayout(row(self.task, go))
        self.pause = button("暂停", self.toggle)
        self.step = button("单步 20 ms", lambda: self.send("step"))
        self.stop = button("停止", lambda: self.send("stop"), "stop")
        self.box.addLayout(row(self.pause, self.step, self.stop))
        self.box.addWidget(label("单技能   ·   继承当前状态，依次点击", "muted"))
        grid = QGridLayout()
        for i, (key, name) in enumerate(SKILL_NAMES.items()):
            btn = button(name, partial(self.start, key))
            btn.setToolTip(key)
            self.launch.append(btn)
            grid.addWidget(btn, i // 4, i % 4)
        self.box.addLayout(grid)
        self.base = number(0, 0.62, 0.58)
        self.box.addLayout(row(label("移动底盘目标 X", "muted"), None, self.base))
        self.box.addWidget(label("场景设置    /    修改后点「应用并复位」", "muted"))
        self.x = number(0.84, 1.025, 0.948)
        self.y = number(-0.22, 0.025, -0.123)
        self.box.addLayout(row(label("X"), self.x, label("Y"), self.y))
        self.fault = combo(FAULT_NAMES)
        self.seed = QSpinBox()
        self.seed.setRange(0, 999999)
        self.seed.setValue(42)
        self.box.addLayout(row(self.fault, label("Seed", "muted"), self.seed))
        self.random = QCheckBox("按种子生成位置")
        self.random.setChecked(True)
        for control in (self.x, self.y):
            self.random.toggled.connect(control.setDisabled)
            control.setEnabled(False)
        self.reset = button("应用并复位", self.apply)
        self.box.addLayout(row(self.random, self.reset))
        checks = QGridLayout()
        self.checks = {}
        for i, (key, name) in enumerate(SWITCHES.items()):
            w = QCheckBox(name)
            w.setChecked(True)
            checks.addWidget(w, i // 2, i % 2)
            self.checks[key] = w
        self.box.addLayout(checks)
        self.box.addWidget(label("原生停止条件与执行预算始终启用", "muted"))
        self.set_busy(False)

    def apply(self):
        self.send(
            "reset",
            fault=self.fault.currentData(),
            seed=self.seed.value(),
            target=None if self.random.isChecked() else [self.x.value(), self.y.value()],
            options={key: check.isChecked() for key, check in self.checks.items()},
        )
        self.set_busy(False)
        self.status.setText("已复位")

    def start(self, key):
        self.set_busy(True)
        self.send("run", name=key, x=self.base.value())

    def set_busy(self, value):
        self.busy = value
        for btn in self.launch:
            btn.setDisabled(value)
        for btn in (self.pause, self.step, self.stop):
            btn.setEnabled(value)
        self.set_paused(False)

    def toggle(self):
        self.send("resume" if self.paused else "pause")

    def set_paused(self, value):
        self.paused = value
        self.pause.setText("继续" if value else "暂停")
        self.status.setText("已暂停" if value else "执行中" if self.busy else "就绪")


class ReplayBar(Card):
    def __init__(self, seek, play):
        super().__init__(10)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.valueChanged.connect(seek)
        self.time = label("0.00 s", "code")
        self.play = button("播放", play, "primary")
        self.speed = combo({0.25: "0.25×", 0.5: "0.5×", 1: "1×", 2: "2×", 4: "4×"})
        self.speed.setCurrentIndex(2)
        self.box.addLayout(
            row(
                self.play,
                button("上一帧", lambda: seek(self.slider.value() - 1)),
                button("下一帧", lambda: seek(self.slider.value() + 1)),
                self.slider,
                self.time,
                self.speed,
            )
        )
