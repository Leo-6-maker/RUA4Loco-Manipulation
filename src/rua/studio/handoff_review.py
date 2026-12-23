"""Separate, read-only L0 timeline. Never align synthetic calls to native frames."""

import hashlib
import json
from collections import defaultdict

from PyQt5.QtWidgets import (
    QComboBox,
    QDialog,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from rua.studio.effect_review import EffectReview
from rua.studio.panels import button, label, row

LABELS = {
    "PERMIT": "签发许可",
    "CHECK": "前驱核验",
    "INTENT": "消费并登记意图",
    "RECEIVED": "接收端实收",
    "ACK": "回执",
    "REREAD": "唯一一次重读",
    "REVOKE": "作废许可",
    "DENY": "拒绝",
    "END": "结束",
    "INTERNAL_OBSERVED": "宏内部观测",
    "UNCONFIRMED": "回执缺失",
}


class Timeline(QDialog):
    def __init__(self, parent, path, expected):
        super().__init__(parent)
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("Incorrect R8 event stream")
        self.data = defaultdict(list)
        for line in raw.splitlines():
            event = json.loads(line)
            self.data[event["case"]].append(event)
        self.setWindowTitle("SYS0-R8   /   无执行器交接记录")
        self.resize(950, 695)
        box = QVBoxLayout(self)
        self.pick = QComboBox()
        self.pick.addItems(["M-chain", *sorted(set(self.data) - {"M-chain"})])
        box.addLayout(row(label("L0   /   许可与接收记录", "title"), None, self.pick))
        box.addWidget(
            label(
                "独立替身调用   ·   合成观测   ·   与 R6 物理帧不对时   ·   选中事件查看原记录",
                "muted",
            )
        )
        self.status = label("", "teal")
        box.addWidget(self.status)
        self.steps = QTreeWidget()
        self.steps.setRootIsDecorated(False)
        self.steps.setHeaderLabels(["相对时间 / ms", "事件", "请求或读数", "许可前缀", "结果"])
        for i, width in enumerate([132, 164, 185, 150]):
            self.steps.setColumnWidth(i, width)
        self.steps.setAlternatingRowColors(True)
        self.raw = QPlainTextEdit()
        self.raw.setReadOnly(True)
        self.raw.setStyleSheet("font: 10pt Consolas; padding: 6px;")
        box.addWidget(self.steps, 3)
        box.addWidget(self.raw, 2)
        self.steps.currentItemChanged.connect(self.detail)
        self.pick.currentTextChanged.connect(self.choose)
        self.choose(self.pick.currentText())

    def detail(self, item):
        if item:
            v = self.data[self.pick.currentText()][self.steps.indexOfTopLevelItem(item)]
            self.raw.setPlainText(json.dumps(v, indent=2, ensure_ascii=False))

    def choose(self, key):
        self.steps.clear()
        events = self.data[key]
        result = events[-1]["result"]
        note = (
            "同源错误，独立真值在区外"
            if "alias" in key
            else "仅发起整段宏和信息观测"
            if key == "M-chain"
            else "仅查账，禁止重发"
            if result.get("reconcile")
            else "无原生物理结论"
        )
        self.status.setText(
            f"接收端实收 {result['dispatch_observed']} 次    /    {result['delivery']}    /    {note}"
        )
        for v in events:
            req = v.get("request", "")
            if isinstance(req, dict):
                req = req["skill"]
            if "index" in v:
                req = f"#{v['index']}    {v['dwell'] * 1000:.0f} ms"
            shown = v.get("reason") or v.get("evidence", {}).get("physical_effect", "")
            if v["kind"] == "END":
                shown = result["delivery"]
            self.steps.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        f"{(v['mono_ns'] - events[0]['mono_ns']) * 1e-6:.3f}",
                        LABELS[v["kind"]],
                        req,
                        (v.get("token") or "")[:12],
                        shown,
                    ]
                )
            )
        self.steps.setCurrentItem(self.steps.topLevelItem(0))


class HandoffReview(EffectReview):
    def __init__(self, worker, native, focus, events, expected):
        super().__init__(worker, native, focus)
        self.setWindowTitle("RUA Studio    /    SYS0-R8    ·    R6 历史回放与离线许可核查")
        self.timeline = Timeline(self, events, expected)
        self.layout().itemAt(0).layout().addWidget(
            button("R8 许可记录   ·   无执行器", self.timeline.show, "primary")
        )
