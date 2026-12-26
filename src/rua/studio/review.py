"""Read-only native event alignment and local observations."""

from bisect import bisect_right

from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QComboBox, QLineEdit, QVBoxLayout, QWidget

from rua.studio.panels import button, combo, label, row


class Plot(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(148)
        self.lines = []
        self.cursor = None
        self.title = "TCP Z"
        self.unit = "mm"

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#152e40"))
        p.setPen(QColor("#eefbff"))
        w = self.width()
        values = [y for line in self.lines for _, y in line if y is not None]
        if not values:
            p.drawText(10, 28, "无有效窗口样本")
            return
        low, high = min(values), max(values)
        p.drawText(8, 19, f"{self.title}   {low:.2f} – {high:.2f} {self.unit}")
        p.drawText(8, 140, "−1 s")
        p.drawText(4 + (w - 16) // 5, 140, "0")
        p.drawText(w - 38, 140, "+4 s")

        def px(t):
            return 8 + (w - 16) * (t + 1) / 5

        for t, color in [(0, "#94acba"), (self.cursor, "#ffffff")]:
            if t is not None and -1 <= t <= 4:
                p.setPen(QColor(color))
                p.drawLine(int(px(t)), 24, int(px(t)), 119)
        for line, color in zip(self.lines, ["#49ecd1", "#ffac62"], strict=False):
            path = QPainterPath()
            prev = None
            for t, y in line:
                if y is None:
                    prev = None
                    continue
                op = path.moveTo if prev is None or t - prev > 0.05 else path.lineTo
                op(px(t), 117 - 90 * (y - low) / max(high - low, 0.1))
                prev = t
            p.setPen(QPen(QColor(color), 1.6))
            p.drawPath(path)


class Review(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.data = {}
        self.event = QComboBox()
        self.event.currentIndexChanged.connect(self.align)
        self.other = QComboBox()
        self.other.currentIndexChanged.connect(self.compare)
        self.plot = Plot()
        self.measure = combo(
            {
                "z": "TCP Z · mm",
                "drift": "相对起点 ΔZ · mm",
                "absolute": "位置绝对误差 · mm",
                "angle": "姿态最短角误差 · °",
                "dz": "实测 − 参考 Z · mm",
            }
        )
        self.measure.currentIndexChanged.connect(self.align)
        self.point = QComboBox()
        self.point.currentIndexChanged.connect(self.locate)
        self.raw = label("", "muted")
        self.raw.setWordWrap(True)
        self.status = label("", "muted")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(5 * self.status.fontMetrics().lineSpacing() + 10)
        self.setMinimumHeight(610)
        self.text = QLineEdit()
        self.text.setPlaceholderText("本地观察，不写入实验")
        self.state = combo({"open": "待查", "reviewed": "已阅", "closed": "关闭"})
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.addLayout(row(self.event, button("定位事件", self.jump)))
        box.addWidget(label("原生采样    青 · 当前    橙 · 同事件对照", "muted"))
        box.addWidget(self.other)
        box.addWidget(self.measure)
        box.addWidget(self.plot)
        box.addWidget(self.status)
        box.addWidget(label("HOLD 事件  ·  WSL 单调时钟  ·  相对发布 μs", "muted"))
        box.addWidget(self.point)
        box.addLayout(
            row(button("上个事件", lambda: self.step(-1)), button("下个事件", lambda: self.step(1)))
        )
        box.addWidget(self.raw)
        box.addWidget(self.text)
        box.addLayout(row(self.state, button("保存观察", self.note)))
        self.hide()

    def step(self, delta):
        self.point.setCurrentIndex(
            max(0, min(self.point.count() - 1, self.point.currentIndex() + delta))
        )
        self.locate()

    def locate(self):
        r = self.point.currentData()
        if not r or not self.win.frames:
            return
        seq = r["seq"] or "—"
        stamp = r["t"]
        idx = min(
            range(len(self.win.frames)), key=lambda i: abs(self.win.frames[i]["wall"] - stamp)
        )
        gap = (self.win.frames[idx]["wall"] - stamp) * 1000
        cycle = r["cycle"] or "—"
        sample = r.get("interval_ms")
        dt = f"{sample:.3f} ms" if sample is not None else "—"
        self.raw.setText(
            f"{stamp:.9f} s · #{seq} · 周期 {cycle}\n物理采样间隔 {dt} · 回放帧偏差 {gap:+.2f} ms"
        )
        self.win.seek(idx)

    def note(self):
        f = self.win.latest[1]
        if f and self.text.text().strip():
            self.win.send(
                "note",
                key=self.win.key,
                time=f["t"],
                event=self.event.currentText() + " " + self.point.currentText()
                if self.point.currentIndex() >= 0
                else self.event.currentText(),
                text=self.text.text(),
                status=self.state.currentData(),
            )

    def load(self, key, native):
        self.setVisible(bool(native))
        self.data.clear()
        self.event.clear()
        self.point.clear()
        self.raw.clear()
        self.other.clear()
        self.plot.lines = []
        self.plot.update()
        self.status.clear()
        self.text.clear()
        if native:
            self.other.addItem("选择对照记录", None)
            for k, (_, kind, name, *_) in self.win.catalogue.items():
                if kind.startswith("E003") and k != key:
                    self.other.addItem(f"{k[-8:]}  {name}", k)
            self.win.send("review", key=key)

    def receive(self, key, doc):
        if key == self.win.key:
            self.data[key] = doc
            self.event.blockSignals(True)
            self.event.addItems(sorted(doc["events"], key=doc["events"].get))
            self.event.setCurrentText("start" if "start" in doc["events"] else "B_hold")
            self.event.blockSignals(False)
            self.point.blockSignals(True)
            for r in doc.get("track", []):
                suffix = " · 次序未知" if r["unknown"] else ""
                self.point.addItem(f"{r['us']:+.3f}   {r['label']}{suffix}", r)
            self.point.setCurrentIndex(-1)
            self.point.setPlaceholderText("选择原始事件" if self.point.count() else "缺少原始事件")
            self.point.blockSignals(False)
            self.raw.setText(doc.get("reason", ""))
        elif key == self.other.currentData():
            self.data[key] = doc
        self.align()

    def compare(self):
        other = self.other.currentData()
        if other:
            self.win.send("review", key=other)
        self.align()

    def align(self):
        self.plot.lines = []
        for key in [self.win.key, self.other.currentData()]:
            d = self.data.get(key, {})
            t = d.get("events", {}).get(self.event.currentText())
            measure = self.measure.currentData()
            self.plot.title = self.measure.currentText().split(" ·")[0]
            self.plot.unit = "°" if measure == "angle" else "mm"
            data = d.get("series", [])
            zero = next((r[1] for r in data if t is not None and r[0] >= t), None)
            col = {"z": 1, "drift": 1, "absolute": 2, "angle": 3, "dz": 4}[measure]
            origin = zero if measure == "drift" else 0
            self.plot.lines.append(
                []
                if t is None or origin is None
                else [
                    (r[0] - t, r[col] - origin if r[col] is not None else None)
                    for r in data
                    if -1 <= r[0] - t <= 4
                ]
            )
        self.position(self.win.latest[1])

    def jump(self):
        d = self.data.get(self.win.key)
        if d and self.win.frames and self.event.currentText():
            t = d["events"][self.event.currentText()]
            self.win.seek(
                min(range(len(self.win.frames)), key=lambda i: abs(self.win.frames[i]["wall"] - t))
            )

    def position(self, f):
        d = self.data.get(self.win.key)
        self.plot.update()
        if not d or not f or not self.event.currentText():
            return
        events = d["events"]
        t = f["wall"]
        origin = events[self.event.currentText()]
        self.plot.cursor = t - origin
        layers = d["layers"]
        i = bisect_right(layers, t, key=lambda r: r[0]) - 1
        detail = "selected / applied   unavailable"
        if i >= 0 and 0 <= t - layers[i][0] < 0.03 and f["mode"] == "WBC":
            _, stamp, z, _ = layers[i]
            detail = f"selected {stamp:.4f} s · applied FK {z * 1000:.1f} mm"
        times = "  ".join(
            f"{k} {(events[k] - origin) * 1000:+.1f} ms" if k in events else k + " unavailable"
            for k in ("requested", "planner", "solver")
        )
        missing = " · 无同名事件" if self.other.currentData() and not self.plot.lines[1] else ""
        self.status.setText(
            f"{times}\n{detail}\nmeasured {f['ee'][2] * 1000:.1f} mm · Δt {t - origin:+.3f} s{missing}"
        )
