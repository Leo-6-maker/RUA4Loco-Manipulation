"""Offline Studio comparisons. No simulation client or command transport."""

import hashlib
import json

from PyQt5.QtCore import QPointF, Qt, QTimer
from PyQt5.QtGui import QColor, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import (
    QComboBox,
    QHeaderView,
    QSlider,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rua.studio.panels import button, label, row

PALETTE = ["#1262b1", "#098275", "#b3501c"]


class Graph(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(190)
        self.position = 0
        self.record = None

    def paintEvent(self, event):
        if self.record is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor("white"))
        points = self.record["data"]
        n = len(self.record["cols"])
        w, h = self.width() - 91, self.height() - 78
        vals = [v for a in points for v in a[1:-1]]
        high = max(vals) * 1.1
        low = min(0.0, min(vals) * 1.1)

        def x(j):
            return 56 + w * j / (len(points) - 1)

        def y(v):
            return 42 + h * (high - v) / (high - low)

        for j in range(5):
            v = low + (high - low) * j / 4
            p.setPen(QColor("#dfebed"))
            p.drawLine(QPointF(x(0), y(v)), QPointF(x(len(points) - 1), y(v)))
            p.setPen(QColor("#567387"))
            p.drawText(QPointF(9, y(v) + 5), f"{v:.1f}")
        for j in sorted({round(k * (len(points) - 1) / 6) for k in range(7)}):
            p.drawText(QPointF(x(j) - 9, self.height() - 11), f"{points[j][0]:g}")
        for i in range(n):
            color = QColor(PALETTE[i])
            p.setPen(
                QPen(color, 2.6, Qt.DashLine if i == 2 and self.record["limit"] else Qt.SolidLine)
            )
            p.drawText(
                QPointF(55 + 190 * i, 24),
                f"●  {self.record['cols'][i]}    {points[self.position][i + 1]:.3f}",
            )
            curve = QPolygonF([QPointF(x(j), y(a[i + 1])) for j, a in enumerate(points)])
            if self.record["axis"] == "独立历史回合" and i != 2:
                p.setBrush(color)
                for point in curve:
                    p.drawEllipse(point, 3.0, 3.0)
                p.setBrush(Qt.NoBrush)
            else:
                p.drawPolyline(curve)
            p.setBrush(color)
            p.drawEllipse(curve[self.position], 4.0, 4.0)
            p.setBrush(Qt.NoBrush)
        cursor = x(self.position)
        p.setPen(QPen(QColor("#567387"), 1, Qt.DashLine))
        p.drawLine(QPointF(cursor, 35), QPointF(cursor, h + 45))
        p.end()


class ExpertReview(QWidget):
    def __init__(
        self,
        path,
        expected,
        *,
        campaign="SYS0-R10",
        subtitle="Expert 与退出对照",
        initial="E2 · 9b4a5c2a",
    ):
        super().__init__()
        source = path.read_bytes()
        if hashlib.sha256(source).hexdigest() != expected:
            raise ValueError(f"{campaign} evidence changed")
        self.archive = json.loads(source)
        self.setObjectName("window")
        self.setWindowTitle(f"RUA Studio   /   {campaign}   ·   只读对照")
        self.resize(1010, 735)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(10)
        self.pick = QComboBox()
        self.pick.addItems(sorted(self.archive, key=lambda k: (not k.startswith("E2"), k)))
        box.addLayout(
            row(
                label("RUA  Studio", "brand"),
                label(f"{campaign}    /    {subtitle}", "title"),
                None,
                self.pick,
            )
        )
        box.addWidget(label("只读回放    ·    原生整机启动 0    ·    无新增抓取或运动帧", "muted"))
        self.title = label("", "teal")
        self.note = label("", "muted")
        self.note.setWordWrap(True)
        self.graph = Graph()
        box.addWidget(self.title)
        box.addWidget(self.note)
        box.addWidget(self.graph, 4)
        self.slider = QSlider(Qt.Horizontal)
        box.addWidget(self.slider)
        self.cursor = label("", "teal")
        self.clock = QTimer(self)
        self.clock.setInterval(450)
        self.clock.timeout.connect(self.next_step)
        self.play = button("逐项播放", self.toggle, "primary")
        box.addLayout(
            row(
                self.play,
                button("上一项", lambda: self.step(-1)),
                button("下一项", lambda: self.step(1)),
                None,
                self.cursor,
            )
        )
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setStyleSheet(
            "QTreeWidget {background:white;alternate-background-color:#f2f7fa;border:0} QTreeWidget::item {height:26px} QTreeWidget::item:selected{background:#106660;color:white}"
        )
        box.addWidget(self.tree, 3)
        self.tree.currentItemChanged.connect(self.select)
        self.slider.valueChanged.connect(self.show_index)
        self.pick.currentTextChanged.connect(self.load)
        self.pick.setCurrentText(initial)
        self.load(self.pick.currentText())

    def load(self, key):
        self.pause()
        r = self.archive[key]
        self.record = r
        self.graph.record = r
        self.title.setText(r["heading"])
        self.note.setText(r["about"])
        self.tree.clear()
        self.tree.setColumnCount(len(r["cols"]) + 2)
        self.tree.setHeaderLabels([r["axis"], *r["cols"], "阶段或事件"])
        header = self.tree.header()
        for i in range(len(r["cols"]) + 1):
            header.setSectionResizeMode(i, QHeaderView.Stretch)
        header.setSectionResizeMode(len(r["cols"]) + 1, QHeaderView.ResizeToContents)
        for line in r["data"]:
            self.tree.addTopLevelItem(
                QTreeWidgetItem([f"{line[0]:g}", *[f"{v:.6f}" for v in line[1:-1]], line[-1]])
            )
        self.slider.setRange(0, len(r["data"]) - 1)
        self.show_index(0)

    def show_index(self, i):
        self.graph.position = i
        self.graph.update()
        line = self.record["data"][i]
        self.cursor.setText(f"{i + 1} / {len(self.record['data'])}     ·     {line[-1]}")
        self.slider.setValue(i)
        self.tree.setCurrentItem(self.tree.topLevelItem(i))
        self.tree.scrollToItem(self.tree.currentItem(), QTreeWidget.PositionAtCenter)

    def select(self, item):
        if item:
            self.slider.setValue(self.tree.indexOfTopLevelItem(item))

    def pause(self):
        self.clock.stop()
        self.play.setText("逐项播放")

    def toggle(self):
        if self.clock.isActive():
            self.pause()
        else:
            if self.slider.value() == self.slider.maximum():
                self.slider.setValue(0)
            self.play.setText("暂停")
            self.clock.start()

    def step(self, delta):
        self.slider.setValue(self.slider.value() + delta)

    def next_step(self):
        self.step(1)
        if self.slider.value() == self.slider.maximum():
            self.pause()
