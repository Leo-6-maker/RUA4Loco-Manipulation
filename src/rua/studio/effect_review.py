"""Read-only event navigation for the R7 review of native R6 recordings."""

from rua.studio.sys0_review import Sys0Review


class EffectReview(Sys0Review):
    def __init__(self, worker, native, focus):
        super().__init__(worker, native)
        self.pending = focus
        self.category.setItemText(0, "R6 · 原生历史记录")
        self.setWindowTitle("RUA Studio  /  SYS0-R7  ·  原生双指效果复核  /  只读")
        self.review.event.setToolTip("P 为旧服务回调，S 与 T 为离线判断。选择事件后点击定位事件。")

    def send(self, op, **args):
        if op in ("catalogue", "review", "load"):
            super().send(op, **args)

    def receive(self, topic, data):
        super().receive(topic, data)
        if topic == "review" and data[0] == self.key:
            doc = data[1]
            if "闭合 · P 完成 · T 等待" in doc["events"]:
                self.plot_title.setText("指垫间距 · FK 复核 / mm    橙线为当前帧")
                self.trace.series = [(f["t"], f["gap_fk_mm"]) for f in self.frames]
                self.trace.update()
                self.review.event.setCurrentText("闭合 · P 完成 · T 等待")
                self.review.jump()
                self.focus_hand()
            else:
                self.view.home()
            self.link.setText("R6 历史  /  离线复核")

    def tick(self):
        super().tick()
        if self.frames:
            f = self.frames[self.index]
            self.link.setText("R6 历史  /  离线复核")
            if f["name"] == "SYS0 fingers":
                self.review.status.setText(
                    f"R6 原采样行 {f['hand_row']}  ·  目标为单侧行程换算的总开度\n"
                    "P 为原服务报告，S 和 T 均为离线判断。\n"
                    "闭合后已切换再开，无法判定闭合满 200 ms。"
                )
            gap = f"{1000 * f['gap']:.2f}" if f["t"] else "—"
            self.position.setText(
                f"SIM {f['t']:.3f} s   #{f['hand_seq']}    "
                f"开度 {gap}   FK {f['gap_fk_mm']:.2f}   目标 {1.048 + 2000 * f['command']:.2f} mm"
            )
