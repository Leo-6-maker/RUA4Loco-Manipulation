"""Local read-only R9 event viewer. No simulated motion or transport."""

import hashlib
import json

from PyQt5.QtCore import QTimer
from PyQt5.QtWidgets import (
    QComboBox,
    QPlainTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from rua.studio.panels import button, label, row

NAMES = dict(
    WINDOW_OPEN="接收窗口开启",
    MARK="到达原调度点",
    OPPORTUNITY="申请宏许可",
    CHECK="核对站立观测",
    PERMIT="签发许可",
    INTENT="消费许可并登记意图",
    SUBMIT="调用记录端",
    RECEIVED="记录端实收",
    RETURN="调用返回",
    ACK="确认回执",
    MARK_RETURN="返回原收尾位置",
    WINDOW_CLOSED="接收窗口关闭",
    COMPETITION="并发对账",
    DENY="拒绝",
    REVOKE="撤销许可",
    REREAD="重读一次",
    INJECTED_STOP="故障注入 · 进程中断",
    INJECTED_LATE_WRITE="故障注入 · 越权写入",
    UNCONFIRMED="缺少回执",
    INIT="接收进程初始化",
    READY="订阅已注册",
    CALLBACK="测量回调",
    PUBLISH="测试消息发布",
    EXIT_REQUEST="主管发出退出请求",
    INTERRUPT="节点捕获中断",
    FINALLY="进入清理",
    END="节点清理结束",
)


class MacroReview(QWidget):
    def __init__(self, path, expected):
        super().__init__()
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError("R9 event archive mismatch")
        self.archive = json.loads(raw)
        self.setObjectName("window")
        self.setWindowTitle("RUA Studio   /   SYS0-R9   ·   只读事件回放")
        self.resize(1050, 760)
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 18, 22, 18)
        box.setSpacing(12)
        self.pick = QComboBox()
        order = [
            "M1-f1/" + x
            for x in [
                "revoke",
                "admit",
                "expired",
                "stale-again",
                "race",
                "crash",
                "no-ack",
                "exit-attempt",
            ]
        ] + ["X1/D1-S", "X1/D2-D", "X1/D2-A"]
        self.pick.addItems(order + sorted(set(self.archive) - set(order)))
        box.addLayout(
            row(
                label("RUA  Studio", "brand"),
                label("SYS0-R9    /    事件回放", "title"),
                None,
                self.pick,
            )
        )
        box.addWidget(
            label(
                "X1 未放行整机启动    ·    原生宏调用 0    ·    无闭合或再开物理帧    ·    仅显示本轮证据",
                "muted",
            )
        )
        self.title = label("", "teal")
        self.stats = label("", "title")
        box.addWidget(self.title)
        box.addWidget(self.stats)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["相对时间  ms", "事件", "原始标记", "许可前缀", "观测值或结果"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setStyleSheet(
            "QTreeWidget{background:white;border:1px solid #cedade;alternate-background-color:#f6fafb} QTreeWidget::item{height:25px} QTreeWidget::item:selected{background:#116866;color:white}"
        )
        for i, n in enumerate([135, 200, 196, 155]):
            self.tree.setColumnWidth(i, n)
        box.addWidget(self.tree, 4)
        self.clock = QTimer(self)
        self.clock.setInterval(750)
        self.clock.timeout.connect(lambda: self.step(1))
        self.play = button("逐事件播放", self.toggle, "primary")
        self.note = label("", "muted")
        box.addLayout(
            row(
                self.play,
                button("上一项", lambda: self.step(-1)),
                button("下一项", lambda: self.step(1)),
                None,
                self.note,
            )
        )
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setStyleSheet("font:10pt Consolas;padding:6px;background:#142f42;color:#effbff")
        box.addWidget(self.detail, 2)
        self.tree.currentItemChanged.connect(self.on_event)
        self.pick.currentTextChanged.connect(self.load)
        self.load(self.pick.currentText())

    def pause(self):
        self.clock.stop()
        self.play.setText("逐事件播放")

    def toggle(self):
        if self.clock.isActive():
            self.pause()
        else:
            if self.tree.currentItem() == self.tree.topLevelItem(len(self.events) - 1):
                self.tree.setCurrentItem(self.tree.topLevelItem(0))
            self.clock.start()
            self.play.setText("暂停")

    def step(self, delta):
        pos = max(0, self.tree.indexOfTopLevelItem(self.tree.currentItem()) + delta)
        if pos >= len(self.events) - 1:
            self.pause()
        self.tree.setCurrentItem(self.tree.topLevelItem(min(pos, len(self.events) - 1)))

    def on_event(self, item):
        if item:
            i = self.tree.indexOfTopLevelItem(item)
            self.detail.setPlainText(json.dumps(self.events[i], indent=2, ensure_ascii=False))
            self.note.setText(
                f"第 {i + 1} / {len(self.events)} 项    ·    时间为本实例单调钟差值    ·    播放按事件步进"
            )

    def load(self, key):
        self.pause()
        self.tree.clear()
        data = self.archive[key]
        self.events = data["events"]
        r = data["result"]
        if key.startswith("X1/"):
            self.title.setText("ROS 隔离测量    /    仅首末样本与退出事件    /    无控制输出")
            self.stats.setText(
                f"发送 {r['sent']}    ·    应用取消息 {r['rmw_takes']}    ·    回调 {r['callbacks']}    ·    退出请求后回调 {r['callbacks_after_request']}    ·    进程退出 {r['leaf']}"
            )
        else:
            title = (
                "首轮开发中断    /    计时错误"
                if key.startswith("M1/")
                else "M1 修正版    /    无执行器 · 独立记录端"
            )
            if r["unpermitted"]:
                title += "    /    已识别退出故障注入"
            self.title.setText(title)
            self.stats.setText(
                f"许可 {r['permit']}    ·    意图 {r['consumed']}    ·    实发 {r['caller']}    ·    实收 {r['received']}    ·    确认 {r['ack']}    ·    {r['final_state']}    /    退出码 {r['caller_exit']}"
            )
        for e in self.events:
            shown = e.get("reason", e.get("status", e.get("seq", e.get("observed", ""))))
            self.tree.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        f"{(e['mono_ns'] - self.events[0]['mono_ns']) * 1e-6:.3f}",
                        NAMES[e["kind"]],
                        e["kind"],
                        (e.get("token") or "")[:12],
                        str(shown),
                    ]
                )
            )
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
