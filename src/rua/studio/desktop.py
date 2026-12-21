"""A native Windows UI. The Linux process owns all simulation state."""

import json
import os
import sys
import time
from functools import partial

import mujoco as mj  # Load the Windows plugin DLLs before Qt.
from PyQt5.QtCore import QProcess, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import QApplication, QComboBox, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from rua.studio.panels import Card, Inspector, Manual, ReplayBar, Trace, button, combo, label, row
from rua.studio.review import Review
from rua.studio.theme import FAULT_NAMES, SKILL_NAMES, STYLE, TASK_NAMES
from rua.studio.viewport import Viewport


def logo():
    icon = QPixmap(96, 96)
    icon.fill(QColor("#11364a"))
    paint = QPainter(icon)
    paint.setFont(QFont("Segoe UI", 44, QFont.Bold))
    paint.setPen(QColor("white"))
    paint.drawText(icon.rect(), Qt.AlignCenter, "R")
    paint.fillRect(67, 69, 11, 11, QColor("#47dbbf"))
    paint.end()
    return QIcon(icon)


class Window(QWidget):
    def __init__(self, worker, legacy):
        super().__init__()
        self.setWindowTitle(f"RUA Studio    /    MuJoCo {mj.__version__}")
        self.setObjectName("window")
        self.setWindowIcon(logo())
        self.resize(1370, 875)
        self.mode = 0
        self.latest = [None, None, None]
        self.frames = []
        self.playing = False
        self.index = 0
        self.key = None
        self.buffer = b""
        self.last_live = 0
        self.closing = False
        self.errlog = ""
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self.read)
        self.proc.readyReadStandardError.connect(self.stderr)
        self.proc.finished.connect(self.exited)
        self.proc.errorOccurred.connect(lambda: self.warn(self.proc.errorString()))
        main = QVBoxLayout(self)
        main.setContentsMargins(16, 14, 16, 14)
        main.setSpacing(12)
        self.nav = [
            button(title, partial(self.select, i), "nav")
            for i, title in enumerate(
                ("实时观察   Live", "实验回放   Replay", "独立测试   Playground")
            )
        ]
        for btn in self.nav:
            btn.setCheckable(True)
        top = row(label("RUA  Studio     ", "brand"), *self.nav, None)
        self.openers = []
        self.pending = ""
        self.active = {}
        self.last_pipe = time.monotonic()
        self.managed = False
        if legacy:
            for title, path in legacy.items():
                opener = button(title, partial(os.startfile, str(path)))
                opener.setToolTip("独立旧入口，禁止与受管实验并行启动")
                opener.setDisabled(True)
                self.openers.append(opener)
                top.addWidget(opener)
        main.addLayout(top)
        self.alert = label("")
        self.alert.setStyleSheet("color:#a43c2c;background:#ffe7df;padding:7px;")
        self.alert.setWordWrap(True)
        self.alert.hide()
        main.addWidget(self.alert)
        content = QHBoxLayout()
        content.setSpacing(12)
        main.addLayout(content, 1)
        left = QVBoxLayout()
        content.addLayout(left, 1)
        stage = Card(10)
        left.addWidget(stage, 1)
        self.source = label("准备仿真环境", "teal")
        self.run_id = label("", "muted")
        stage.box.addLayout(
            row(self.source, None, self.run_id, button("重置视角", lambda: self.view.home()))
        )
        self.view = Viewport()
        stage.box.addWidget(self.view, 1)
        self.caption = label("左键旋转   ·   右键平移   ·   滚轮缩放", "muted")
        self.position = label("", "code")
        stage.box.addLayout(row(self.caption, None, self.position))
        self.bar = ReplayBar(self.seek, self.play)
        left.addWidget(self.bar)
        self.hint = Card(12)
        self.hint_text = label("", "muted")
        self.hint_text.setWordWrap(True)
        self.hint.box.addWidget(self.hint_text)
        left.addWidget(self.hint)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFixedWidth(386)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        right = QWidget()
        right.setObjectName("scroll")
        side = QVBoxLayout(right)
        side.setContentsMargins(0, 0, 3, 0)
        side.setSpacing(10)
        self.scroll.setWidget(right)
        content.addWidget(self.scroll)
        live = Card()
        live.box.addWidget(label("后台连接", "title"))
        self.link = label("正在连接 WSL …", "teal")
        live.box.addWidget(self.link)
        self.description = label("", "muted")
        self.description.setWordWrap(True)
        live.box.addWidget(self.description)
        self.preview = button("Go2-X5   /   仅预览模型", self.toggle_preview)
        self.preview.setCheckable(True)
        self.preview.setVisible(bool(os.getenv("RUA_GO2_SCENE")))
        live.box.addWidget(self.preview)
        self.follow = QComboBox()
        self.follow.addItem("自动跟随", "")
        self.follow.currentIndexChanged.connect(
            lambda: self.send("follow", run=self.follow.currentData())
        )
        self.finish = button("进入本次回放", self.open_current)
        self.finish.setEnabled(False)
        self.demo = button("演示一次  DEMO", self.once)
        live.box.addWidget(self.follow)
        live.box.addLayout(row(self.demo, self.finish))
        if legacy:
            live.box.addWidget(label("旧入口独立启动，实验期间禁用", "muted"))
        rec = Card()
        rec.box.addLayout(
            row(label("本地记录", "title"), None, button("刷新", lambda: self.send("catalogue")))
        )
        self.catalogue = {}
        self.preview_frame = None
        self.category = combo(
            {
                "all": "全部物理记录",
                "E003-R2": "E003-R2  ·  执行诊断",
                "E003-S1": "E003-S1  ·  观察开销",
                "E003-R1": "E003-R1  ·  原生对照",
                "E003": "E003  ·  Go2-X5 原生仿真",
                "E002": "E002  ·  移动触达",
                "skills": "后台技能实验",
                "playground": "PLAYGROUND",
                "mock": "REPLAY · E001  ·  Mock",
            }
        )
        self.category.currentIndexChanged.connect(self.list_runs)
        rec.box.addWidget(self.category)
        self.records = QComboBox()
        self.records.setMinimumContentsLength(12)
        self.records.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.records.currentIndexChanged.connect(self.load)
        rec.box.addWidget(self.records)
        self.meta = label("", "muted")
        self.meta.setWordWrap(True)
        rec.box.addWidget(self.meta)
        self.trace = Trace()
        self.plot_title = label("末端至方块距离    /    橙线为当前帧", "muted")
        rec.box.addWidget(self.plot_title)
        rec.box.addWidget(self.trace)
        self.jump_button = button("跳到首次异常", self.jump)
        rec.box.addWidget(self.jump_button)
        self.review = Review(self)
        rec.box.addWidget(self.review)
        self.manual = Manual(self.send)
        self.panels = [live, rec, self.manual]
        for card in self.panels:
            side.addWidget(card)
        self.info = Inspector()
        side.addWidget(self.info)
        side.addStretch()
        self.select(0)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)
        self.proc.start(worker[0], worker[1:])

    def select(self, i):
        self.mode = i
        self.stop_play()
        self.scroll.verticalScrollBar().setValue(0)
        for j, btn in enumerate(self.nav):
            btn.setChecked(i == j)
            self.panels[j].setVisible(i == j)
        self.hint.setVisible(i != 1)
        self.bar.setVisible(i == 1)
        self.hint_text.setText(
            "只读观察   /   后台实验自动接入。切换到回放或独立测试，实验会照常运行。"
            if i == 0
            else "独立仿真   /   可从「接近目标 → 伸手 → 抓取 → 抬升 → 放置 → 收臂」开始。每次执行自动保存到实验回放。"
        )
        if i == 1:
            self.send("catalogue")
        self.view.dirty = True

    def warn(self, msg):
        self.alert.setText(msg[-420:])
        self.alert.show()

    def stderr(self):
        self.errlog = (
            self.errlog + bytes(self.proc.readAllStandardError()).decode("utf-8", "replace")
        )[-1800:]

    def exited(self, *_):
        if not self.closing:
            self.warn("WSL 进程已退出，请关闭工作台后重新打开。 " + self.errlog)
            self.manual.setDisabled(True)
            self.link.setText("DISCONNECTED")

    def send(self, op, **args):
        self.proc.write((json.dumps({"op": op, **args}) + "\n").encode())

    def read(self):
        self.buffer += bytes(self.proc.readAllStandardOutput())
        lines = self.buffer.split(b"\n")
        self.buffer = lines.pop()
        for line in lines:
            try:
                topic, data = json.loads(line)
                self.receive(topic, data)
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                self.warn(str(exc))

    def toggle_preview(self):
        if self.preview.isChecked():
            self.send("preview")
        self.view.dirty = True

    def once(self):
        self.follow.setCurrentIndex(0)
        self.preview.setChecked(False)
        self.latest[0] = None
        self.send("demo")

    def open_current(self):
        if self.active:
            self.pending = "outputs/" + self.active["result"]
            self.category.blockSignals(True)
            self.category.setCurrentIndex(0)
            self.category.blockSignals(False)
            self.select(1)

    def heartbeat(self, info, ids, managed):
        self.last_pipe = time.monotonic()
        self.managed = managed
        for w in [*self.openers, self.demo, self.manual]:
            w.setDisabled(managed)
        if getattr(self, "choices", None) != ids:
            selection = self.follow.currentData()
            self.follow.blockSignals(True)
            self.follow.clear()
            self.follow.addItem("自动跟随", "")
            for key in ids:
                self.follow.addItem("固定   " + key[-8:], key)
            self.follow.setCurrentIndex(max(0, self.follow.findData(selection)))
            self.follow.blockSignals(False)
            self.choices = ids
        run = (info or {}).get("run_id")
        if self.active.get("run_id") != run:
            if (self.latest[0] or {}).get("run") != run:
                self.latest[0] = None
            if run:
                self.preview.setChecked(False)
        self.active = info or {}
        self.finish.setEnabled(bool(info and info["connection"] == "FINISHED"))
        if info:
            s = info
            age = s.get("frame_age", s["age"])
            self.link.setText(f"{s['lifecycle']} · {s['controller_mode']} · {s['connection']}")
            self.description.setText(
                f"{s['experiment_id']}   {run[-8:]}   {s['condition']}   {s['trial_index']}/{s['trial_count']}\n{s['runner_mode']} · {s['phase']} · sim {s['sim_time']:.2f} s\n数据年龄 {max(0, age):.2f} s   {s['reason']}"
            )
        elif not self.latest[0]:
            self.link.setText("IDLE")
            self.description.setText("等待后台实验，可查看静态模型或选择回放。")
        elif self.latest[0].get("state") != "running":
            self.link.setText("IDLE · 终帧")

    def receive(self, topic, data):
        if topic == "status":
            self.heartbeat(*data)
        elif topic == "review":
            self.review.receive(*data)
        elif topic == "note":
            self.review.text.clear()
            self.meta.setText("已保存本地观察 · " + data["run_id"][-8:])
        elif topic == "preview":
            self.preview_frame = data
        elif topic == "live":
            if data["source"] == "native" and self.preview.isChecked():
                self.preview.setChecked(False)
            self.latest[0] = data
            self.last_live = time.monotonic()
        elif topic == "manual":
            self.latest[2] = data
        elif topic == "paused":
            self.manual.set_paused(data)
        elif topic == "idle":
            self.manual.set_busy(False)
            self.view.dirty = True
        elif topic == "saved":
            self.manual.status.setToolTip(data)
            if self.mode == 1:
                self.send("catalogue")
        elif topic == "catalogue":
            self.catalogue = data
            self.list_runs()
        elif topic == "replay":
            key, frames = data
            if key != self.key:
                return
            self.frames = frames
            self.review.load(key, frames and frames[0]["source"] == "native")
            if frames and frames[0]["source"] == "mock":
                for frame in frames:
                    frame["seed"] = self.catalogue[key][4]
                    frame["fault"] = self.catalogue[key][3]
            go2 = frames and frames[0]["source"] == "native"
            self.plot_title.setText(
                "TCP 绝对跟踪误差  /  空白段无有效参考"
                if go2
                else "末端至方块距离   /   橙线为当前帧"
            )
            self.jump_button.setText("跳至原生参考 / 保持" if go2 else "跳到首次异常")
            self.trace.series = [(f["t"], f["err"]) for f in frames]
            self.bar.slider.setRange(0, max(0, len(frames) - 1))
            self.seek(0)
            self.bar.setEnabled(bool(frames))
        elif topic == "error":
            self.warn(data)

    def list_runs(self, *_):
        category = self.category.currentData()
        self.stop_play()
        self.key = None
        self.frames = []
        self.latest[1] = None
        self.trace.series = []
        self.trace.update()
        self.bar.setEnabled(False)
        self.records.blockSignals(True)
        self.records.clear()
        for key in sorted(self.catalogue, key=lambda k: (self.catalogue[k][0], k), reverse=True):
            stamp, kind, name, fault, seed, ok = self.catalogue[key]
            if (category == "all" and kind == "mock") or (category != "all" and category != kind):
                continue
            title = TASK_NAMES.get(name, SKILL_NAMES.get(name, name))
            prefix = {"mock": "E001", "playground": "测试", "skills": "技能"}.get(kind, kind)
            text = f"{'✓' if ok else '×'}  {prefix}  {title}  {FAULT_NAMES.get(fault, fault)}  #{seed}  {stamp[9:]}"
            if kind.startswith("E003"):
                text = f"{'✓' if ok else '×'}  {prefix}   {name}   {stamp[9:]}  ·  {key[-8:]}"
            self.records.addItem(text, key)
            self.records.setItemData(self.records.count() - 1, key, Qt.ToolTipRole)
        if self.pending:
            i = self.records.findData(self.pending)
            if i >= 0:
                self.records.setCurrentIndex(i)
            else:
                self.warn("本次没有可用回放")
                self.records.setCurrentIndex(-1)
            self.pending = ""
        self.records.blockSignals(False)
        if self.records.count():
            self.load()
        else:
            self.bar.time.setText("0.00 s")
            self.meta.setText("该分类暂无记录，请切换分类或运行任务")

    def load(self, *_):
        self.stop_play()
        self.key = self.records.currentData()
        if not self.key:
            return
        self.frames = []
        self.latest[1] = None
        self.bar.setEnabled(False)
        stamp, kind, name, fault, seed, ok = self.catalogue[self.key]
        self.meta.setText(
            f"{stamp[:8]}   {stamp[9:11]}:{stamp[11:13]}:{stamp[13:]} UTC     ·     {kind}     ·     {'通过' if ok else '失败'}"
        )
        self.meta.setToolTip(self.key)
        self.alert.hide()
        self.send("load", key=self.key)

    def jump(self):
        if self.frames and self.frames[0]["source"] == "native":
            for stages in [("C_track", "G_base"), ("B_hold",)]:
                for i, f in enumerate(self.frames):
                    if f["skill"] in stages:
                        self.seek(i)
                        return
            return
        for i, f in enumerate(self.frames):
            if any(e[2] not in ("verified", "completed") for e in f["events"]):
                self.seek(i)
                return
        self.meta.setText("本段没有记录到技能异常")

    def seek(self, i, auto=False):
        if not self.frames:
            return
        if not auto:
            self.stop_play()
        self.index = max(0, min(i, len(self.frames) - 1))
        f = self.frames[self.index]
        self.latest[1] = f
        self.review.position(f)
        self.bar.slider.blockSignals(True)
        self.bar.slider.setValue(self.index)
        self.bar.slider.blockSignals(False)
        self.bar.time.setText(f"{f['t']:.2f} / {self.frames[-1]['t']:.2f} s")
        self.trace.index = self.index
        self.trace.update()

    def stop_play(self):
        self.playing = False
        self.bar.play.setText("播放")

    def play(self):
        if self.playing:
            self.stop_play()
        elif self.frames:
            if self.index == len(self.frames) - 1:
                self.seek(0)
            self.playing = True
            self.cursor = self.frames[self.index]["t"]
            self.last = time.monotonic()
            self.bar.play.setText("暂停")

    def tick(self):
        now = time.monotonic()
        if self.playing and self.frames:
            self.cursor += (now - self.last) * self.bar.speed.currentData()
            self.last = now
            new = self.index
            while new + 1 < len(self.frames) and self.frames[new + 1]["t"] <= self.cursor:
                new += 1
            if new != self.index:
                self.seek(new, True)
            if new == len(self.frames) - 1:
                self.stop_play()
        if self.isMinimized():
            return
        if now - self.last_pipe > 1.5:
            self.link.setText(f"DISCONNECTED · {now - self.last_pipe:.1f} s")
            for b in self.openers:
                b.setDisabled(True)
        elif (
            not self.active
            and self.latest[0]
            and self.latest[0]["state"] == "running"
            and now - self.last_live > 1.5
        ):
            self.link.setText("STALE · 最后可信帧")
        frame = self.latest[self.mode]
        if self.mode == 0 and self.preview.isChecked() and self.preview_frame:
            frame = self.preview_frame
        paused = self.mode == 2 and self.manual.paused
        if (
            frame is self.view.frame
            and not self.view.dirty
            and paused == getattr(self, "prev_pause", None)
        ):
            return
        self.prev_pause = paused
        self.view.show_frame(frame)
        self.info.update_state(frame, paused)
        if (
            frame
            and self.mode == 2
            and not self.manual.busy
            and frame["state"] in ("failed", "cancelled", "done")
        ):
            if frame["state"] == "failed" and frame["events"]:
                self.manual.status.setText("失败  ·  " + frame["events"][-1][2])
            else:
                self.manual.status.setText("已停止" if frame["state"] == "cancelled" else "已完成")
        if not frame:
            self.source.setText(
                (
                    "LIVE · batch / 状态"
                    if self.active.get("runner_mode") == "batch"
                    else "LIVE · 等待首帧"
                    if self.active
                    else "IDLE"
                )
                if self.mode == 0
                else ("REPLAY" if self.mode == 1 else "PLAYGROUND")
            )
            self.run_id.clear()
            self.position.clear()
            return
        src = frame["source"]
        if src == "native":
            preview = frame["mode"] == "MODEL"
            active = (
                frame["mode"] == "WBC"
                and frame.get("applied", 0) > 0
                and frame["desired"] is not None
            )
            source = "MODEL" if preview else "REPLAY" if self.mode == 1 else "LIVE"
            mode = "WBC 闭环" if active else frame["mode"]
            self.source.setText(f"{source}    /    Go2-X5    /    {mode}")
            self.run_id.setText(frame["run"])
            self.position.setText(
                "青色  实测 TCP    ·    橙色  求解器目标" if active else "无活动的求解器参考"
            )
            if self.active or self.mode == 1:
                return
            self.link.setText("IDLE · 静态预览" if preview else "WSL    /    原生 MuJoCo")
            self.description.setText(
                "初始模型姿态，无控制器或物理运行。再次点击预览可返回实时画面。"
                if preview
                else "只读采样。控制指令和物理积分均由原生仿真链路完成。"
            )
            return
        titles = {
            "demo": "DEMO   单次演示     /     MuJoCo",
            "headless": "LIVE   后台实验     /     MuJoCo",
            "playground": "独立测试     /     MuJoCo",
            "mock": "E001   /   Mock",
        }
        self.source.setText(
            "REPLAY     /     MuJoCo" if self.mode == 1 and src != "mock" else titles[src]
        )
        self.run_id.setText("只读    ·    单次演示" if src == "demo" else frame.get("run", ""))
        if self.mode == 0:
            self.link.setText(
                "已连接    /    " + ("单次演示" if src == "demo" else "正在观察后台实验")
            )
            self.description.setText(
                "暂无实时实验。当前画面来自独立的抓放仿真，不计入实验结果。"
                if src == "demo"
                else "正在接收后台进程的实际关节和物体状态。实验结束后可在回放中查看完整轨迹。"
            )
        if src == "mock":
            self.position.setText("E001  /  MOCK")
        else:
            self.position.setText(
                "Cube   {:+.3f}   {:+.3f}   {:+.3f}  m".format(*tuple(frame["q"][9:12]))
            )

    def closeEvent(self, event):
        self.closing = True
        self.timer.stop()
        self.proc.closeWriteChannel()
        if not self.proc.waitForFinished(2400):
            self.proc.terminate()
        self.view.renderer.close()
        event.accept()


def main(worker, legacy=None):
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    key = "rua-studio-windows-v1"
    client = QLocalSocket()
    client.connectToServer(key)
    if client.waitForConnected(300):
        client.write(b"show")
        client.waitForBytesWritten(400)
        return
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    if not server.listen(key):
        raise RuntimeError(server.errorString())
    win = Window(worker, legacy)

    def focus():
        server.nextPendingConnection().deleteLater()
        win.showNormal()
        win.raise_()
        win.activateWindow()

    server.newConnection.connect(focus)
    area = app.primaryScreen().availableGeometry()
    win.resize(min(1370, area.width() - 40), min(875, area.height() - 56))
    win.move(area.center() - win.rect().center())
    win.show()
    app.exec_()
