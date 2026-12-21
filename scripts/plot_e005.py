"""Plot sealed case counts and two preselected seed-110 diagnostic trajectories."""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from check_e005 import ROOT, lines, need, read, sha
from matplotlib import font_manager
from matplotlib.patches import Rectangle

from rua.evaluation.record import run_dir, write_json

INK = "#182d43"
MUTED = "#4f657b"
GREEN = "#006b60"
RED = "#ab4322"
AMBER = "#f7d79b"
PALE = "#edf2f6"
ARMS = ["direct", "check", "repeat", "observe_retry", "repair", "adaptive"]
NAMES = ["直接执行", "监测验证", "普通重试", "观察后重试", "规则恢复", "自适应恢复"]
CASES = [
    "nominal",
    "miss_soft",
    "miss_wide",
    "jam",
    "push_low",
    "push_mid",
    "push_high",
    "push_back",
    "drop_early",
    "drop_mid",
    "drop_late",
    "drop_repeat",
    "miss_push",
    "push_drop",
    "miss_drop",
    "drop_out",
    "release_early",
    "post_shift",
]
LABELS = [
    "正常",
    "抓空 · 轻",
    "抓空 · 重",
    "持续抓空",
    "推移 · 低",
    "推移 · 中",
    "推移 · 高",
    "反向推移",
    "抬升早期滑落",
    "抬升中期滑落",
    "抬升晚期滑落",
    "重复滑落",
    "抓空后推移",
    "推移后滑落",
    "抓空后滑落",
    "滑落并跌出台面",
    "提前松爪",
    "释放后推移",
]


def matrix(d, out):
    fig = plt.figure(figsize=(11.6, 10.2), facecolor="white")
    ax = fig.add_axes([0.195, 0.117, 0.77, 0.725])
    fig.text(0.045, 0.945, "E005   /   六组物理恢复对照", fontsize=21, color=INK)
    fig.text(
        0.046,
        0.909,
        "确认组共 1,296 回合。每格为 12 个配对种子中的终局放置成功数，每种方法共 216 回合。",
        fontsize=11,
        color=MUTED,
    )
    for i, (a, label) in enumerate(zip(ARMS, NAMES, strict=True)):
        x = 0.195 + 0.77 * (i + 0.5) / 6
        fig.text(x, 0.873, label, ha="center", color=INK, fontsize=11)
        row = d["arms"][a]
        fig.text(
            x,
            0.848,
            f"{row['physical'] / row['n']:.1%}",
            ha="center",
            color=GREEN,
            fontsize=13,
            weight="bold",
        )
        for j, c in enumerate(CASES):
            count = d["cases"][a][c]["physical"]
            color = GREEN if count == 12 else PALE if count == 0 else AMBER
            ax.add_patch(
                Rectangle((i + 0.015, j + 0.035), 0.97, 0.93, facecolor=color, edgecolor="none")
            )
            ax.text(
                i + 0.5,
                j + 0.51,
                str(count),
                ha="center",
                va="center",
                color="white" if count == 12 else INK,
                fontsize=11,
            )
    for i, title in enumerate(LABELS):
        ax.text(
            -0.09,
            i + 0.5,
            title,
            ha="right",
            va="center",
            fontsize=10.5,
            color=RED if CASES[i] in ("push_high", "miss_push", "post_shift") else INK,
        )
    ax.set(xlim=(0, 6), ylim=(len(CASES), 0))
    ax.axis("off")
    fig.text(
        0.046,
        0.073,
        "与规则恢复配对比较，自适应多挽回 24 回合，在强推移下少成功 11 回合，净增加 13 回合。",
        fontsize=11,
        color=INK,
    )
    fig.text(
        0.046,
        0.038,
        "简化 MuJoCo 场景，物体状态精确可见。灰色为 0 次成功，绿色为 12 次成功，浅黄为部分成功。",
        fontsize=10,
        color=MUTED,
    )
    fig.savefig(out / "e005_matrix.png", dpi=144)
    plt.close(fig)


def trajectories(d, src, out):
    batch = ROOT / d["run"]
    fig, axes = plt.subplots(2, 2, figsize=(12, 6.3))
    fig.subplots_adjust(left=0.09, right=0.97, bottom=0.18, top=0.75, wspace=0.2, hspace=0.29)
    fig.text(0.045, 0.917, "E005   /   等待之后，物体停下来了吗？", fontsize=19, color=INK)
    fig.text(
        0.045,
        0.855,
        "种子 110，首个失败时刻记为 0。两列曲线均来自 MuJoCo 公开位姿的相邻采样差分。",
        fontsize=10.8,
        color=MUTED,
    )
    for col, (case, title) in enumerate([("miss_push", "抓空后推移"), ("push_high", "强推移")]):
        for j, (arm, name) in enumerate([("repair", "规则恢复"), ("adaptive", "自适应恢复")]):
            ax = axes[j, col]
            r = next(v for v in src if v["arm"] == arm and v["seed"] == 110 and v["case"] == case)
            p = batch / "runs" / r["run"]
            frames = lines(p / "frames.jsonl")
            t = np.array([f["t"] for f in frames]) - round(r["first_error_s"], 5)
            pos = np.array([f["q"][9:12] for f in frames])
            speed = np.linalg.norm(np.diff(pos, axis=0), axis=1) / np.diff(t)
            color = GREEN if r["task_success"] else RED
            ax.plot(t[1:], 1000 * speed, color=color, lw=2.2)
            for e in lines(p / "events.jsonl"):
                if (
                    e["kind"] == "request"
                    and e["data"]["skill_name"] == "observe"
                    and e["timestamp"] >= r["first_error_s"]
                ):
                    a = e["timestamp"] - r["first_error_s"]
                    ax.axvspan(a, a + 0.2, color="#c6e1ee", alpha=0.6, zorder=-1)
            if j:
                ax.axhline(25, ls="--", lw=1.2, color=MUTED)
            ax.axvline(0, color=INK, ls=":", lw=1.0)
            if not r["task_success"]:
                ax.scatter(t[-1], speed[-1] * 1000, s=35, color=color, zorder=4)
            ax.text(
                0.97,
                0.81,
                name + "   " + ("最终成功" if r["task_success"] else "最终失败"),
                ha="right",
                transform=ax.transAxes,
                color=color,
                fontsize=11,
            )
            ax.set_xlim(-0.08, 0.72)
            ax.set_ylim(-18, 1050)
            ax.grid(axis="y", lw=0.5, color="#d7dfe7")
            ax.spines[:].set_visible(False)
            ax.tick_params(length=0, colors=MUTED, labelsize=9)
            if not j:
                ax.set_title(title, color=INK, fontsize=13)
            if not col:
                ax.set_ylabel("物体速度 (mm/s)", color=INK)
    fig.text(0.51, 0.101, "相对首次失败的仿真时间 (s)", fontsize=10.5, ha="center", color=INK)
    fig.text(
        0.046,
        0.033,
        "蓝色带为观察调用，虚线为自适应的 25 mm/s 判断线，红点为失败终止。曲线只展示前 0.72 s。",
        fontsize=10,
        color=MUTED,
    )
    fig.savefig(out / "e005_motion.png", dpi=145)
    plt.close(fig)


if __name__ == "__main__":
    summary = ROOT / "summary" / sys.argv[1] / "full.json"
    data = read(summary)["confirmation"]
    need(sha(ROOT / data["run"] / "seal.json") == data["seal"], "confirmation")
    out = run_dir(ROOT, "figures")
    print(out)
    font = Path("/mnt/c/Windows/Fonts/msyh.ttc")
    font_manager.fontManager.addfont(str(font))
    plt.rcParams.update(
        {
            "font.family": font_manager.FontProperties(fname=font).get_name(),
            "axes.unicode_minus": False,
        }
    )
    matrix(data, out)
    trajectories(data, lines(ROOT / data["run"] / "results.jsonl"), out)
    write_json(out / "meta.json", dict(script=sha(Path(__file__)), summary=sha(summary)))
