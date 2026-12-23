"""Event projections of pre-existing recordings. No physics step or new trajectory."""

import json
import shutil
from bisect import bisect_left
from pathlib import Path

from r7_common import WS, lines, read, require, sha, write
from r16_baseline import OLD, ROOT

from rua.evaluation.r1 import trace
from rua.studio.native import SCENE, NativeModel


def aligned(times, markers):
    return {msg: min(len(times) - 1, bisect_left(times, t)) for msg, t in markers.items()}


def historical(out):
    folder = next(Path("../rua-loco-mani/outputs/E003").glob("*f1c29700"))
    history = read(ROOT / "history.json")
    for f, h in history["files"].items():
        require(sha(folder / f) == h, "input")
    model = NativeModel(WS / SCENE)
    _, _, _, frames = trace(folder, model)
    times = [x["wall"] for x in frames]
    markers = {}
    for name, r in zip(("C", "E"), history["motion"], strict=True):
        markers.update(
            {
                name + " 发出": r["send"],
                name + " 首个目标窗": r["rx"],
                name + " 求解器匹配": r["solver"],
            }
        )
    stop = history["hold"]
    markers.update(
        {
            "历史 · 请求 HOLD": stop["request"],
            "历史 · HOLD 确认": stop["confirmation"],
            "历史 · 停止后末秒": times[-1] - 0.99,
        }
    )
    markers = aligned(times, markers)
    with (out / "frames.jsonl").open("x") as f:
        for i, frame in enumerate(frames, 1):
            frame.update(elapsed=frame["wall"] - times[0], cycle=i)
            f.write(json.dumps(frame, allow_nan=False) + "\n")
    return dict(
        frames=sha(out / "frames.jsonl"),
        run=folder.name,
        source=model.digest,
        source_kind="E003",
        markers=markers,
        initial=markers["C 求解器匹配"],
        title="SYS0-R16  /  历史 E003  ·  f1c29700",
        count=len(frames),
        summary="历史原生记录    C 绝对误差超限    E 只核对历史停止    R16 无新派发",
        button="逐项记录",
    )


def prior(out, slot):
    group = OLD / ("g02" if slot == "P3-B" else "g01")
    src = group / "results" / slot
    meta = read(src / "recovery.json")
    for name in ("frames.jsonl", "index.json"):
        shutil.copyfile(src / name, out / name)
    times = [x["wall"] for x in lines(out / "frames.jsonl")]
    b = read(ROOT / "baseline.json")
    markers = {}
    if slot in b["paths"]:
        r = b["paths"][slot]
        markers = {
            "业务开始": r["first_intent"],
            "旧快照选择边界": r["observation_cutoff"],
            "唯一重读": r["read"]["mono"],
            "宏实收": r["entry"],
        }
        if r["abort_log"]:
            markers["100 ms 反馈保护"] = r["abort_log"]
    labels = {
        "P3-B": "原宏实收一次    ac / bc 超时    手指指令 0    R16 无新运动",
        "P2-B": "R15 空载动作已完成    R16 只读预检在此拒绝 +Z 请求",
        "P2-A": "首次 HOLD 早于首周期 3.776 ms    原资格未通过",
    }
    meta.update(
        summary=labels[slot], title="SYS0-R16  /  历史 R15  /  " + slot + "  ·  " + meta["run"][-8:]
    )
    meta["markers"].update(aligned(times, markers))
    meta["initial"] = meta["markers"].get("业务开始", 0)
    return meta


def main():
    directory = ROOT / "studio"
    directory.mkdir()
    index = {}
    for k in ("P3-B", "P2-B", "P2-A", "E003"):
        out = directory / k
        out.mkdir()
        info = historical(out) if k == "E003" else prior(out, k)
        write(out / "info.json", info)
        index[k] = {"hash": sha(out / "info.json"), "name": info["title"]}
    (directory / "sessions.json").write_text(json.dumps(index))


if __name__ == "__main__":
    main()
