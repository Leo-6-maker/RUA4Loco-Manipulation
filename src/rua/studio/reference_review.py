"""Read-only R17B telemetry for the existing StartupReview window."""

import csv
import json
import math


def xyz(v):
    return "NA" if v is None else " / ".join(f"{x * 1000:.2f}" for x in v[:3])


def history_text(sample, stopped):
    stop = (
        "停止键已发"
        if sample["section"] == "stop"
        else "已见 HOLD"
        if sample["section"] == "exit"
        else "站立或初始化"
    )
    if stopped:
        stop = "末帧后收到 HOLD"
    return (
        f"历史实测  XYZ mm    世界 TCP  {xyz(sample['tcp'])}     安装座  {xyz(sample['mount'])}     座内 TCP  {xyz(sample['local'])}\n"
        f"关联桥接参考  {xyz(sample['bridge_link'])}     所见策略目标  {xyz(sample['solver_seen'])}     {stop}    新任务 NA"
    )


def attach(view, directory, key):
    from PyQt5.QtWidgets import QComboBox, QLabel

    frames = json.loads((directory / f"{key}_frames.json").read_bytes())
    with (directory / "window_timing.csv").open(encoding="utf8") as stream:
        cases = list(csv.DictReader(stream))
    if len(view.frames) != len(frames) or any(
        x["wall"] != y["wall"] or math.dist(x["tcp"][:3], y["tcp"]) > 1e-9
        for x, y in zip(view.frames, frames, strict=True)
    ):
        raise ValueError("different run or timeline")
    timing = QComboBox()
    timing.addItem("R17.1  原生历史回放    ·    无新增原生提交    ·    原目标关联不提供唯一策略 ID")
    labels = [
        "14D 初装",
        "周期滚动",
        "同后缀重新绑定",
        "切至 7D",
        "禁用保持",
        "再次禁用",
        "禁用时收到旧包",
        "旧 14D 再次出现",
        "最终禁用保持",
    ]
    for label, c in zip(labels, cases, strict=True):
        timing.addItem(
            f"R17B 隔离求解    {c['seq']}/9    {label}    ·    {c['width']}D    ·    无执行器"
        )
    view.layout().insertWidget(2, timing)
    detail = QLabel()
    detail.setWordWrap(True)
    view.layout().insertWidget(3, detail)

    def refresh():
        i = timing.currentIndex()
        j = view.slider.value()
        content = history_text(frames[j], key == "G2" and j == len(frames) - 1)
        if i:
            c = cases[i - 1]
            content += f"\n隔离窗 {c['hash'][:10]}   {c['points']} 点   最大距离 {float(c['max_to_M_mm']):.3f} mm   求解器携带已核对，和原生回放不共用时钟"
        detail.setText(content)

    view.slider.valueChanged.connect(refresh)
    timing.currentIndexChanged.connect(refresh)
    refresh()
    return timing, detail, cases
