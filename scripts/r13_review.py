"""Read-only Studio projections for isolated target messages and the passive clock."""

import csv
from collections import Counter

from r7_common import lines, read, require, write
from r13_registry import ROOT


def panel(title, note, axis, columns, data):
    require(len(data) > 1 and all(len(x) == len(columns) + 2 for x in data), "panel")
    return dict(heading=title, about=note, axis=axis, cols=columns, limit=False, data=data)


def archive():
    panels = {}

    def load(slot, file):
        return lines(ROOT / slot / (file + ".jsonl"))

    d = ROOT / "A1-1"
    measure = read(d / "account.json")
    points = load(d.name, "graph")
    origin = points[0]["ns"]
    rows = [[(p["ns"] - origin) / 1e6, len(p["nodes"]), 0, "发现节点"] for p in points]
    rows.append(
        [
            (measure["closure"]["sent_ns"][0] - origin) / 1e6,
            len(points[-1]["nodes"]),
            0,
            "端点未解析 · 停止",
        ]
    )
    panels["A1-1 · 发现中断"] = panel(
        "原入口 · 活动流在发送前中断",
        "记录器先停，数据源清理异常。CTF 追溯到本方数据源。",
        "相对 ms",
        ["图节点", "应用发送"],
        rows,
    )
    for slot, label in [
        ("A1-2", "托管 · 活动"),
        ("A1-3", "原入口 · 排空"),
        ("A1-4", "托管 · 排空"),
    ]:
        d = ROOT / slot
        m = read(d / "result.json" if slot != "A1-3" else ROOT / "A1-3.review.json")
        origin = m["signal_ns"]
        tx = [v for v in load(slot, "listener") if v["kind"] == "SEND"]
        rx = load(slot, "received")
        points = []
        for i, (a, b) in enumerate(zip(tx, rx, strict=True), 1):
            require(a["states"] == b["states"] and a["times"] == b["times"], "payload")
            points.append(
                [
                    round((b["ns"] - origin) / 1e6, 3),
                    a["states"][0][2] * 1000,
                    b["states"][0][2] * 1000,
                    f"HOLD {i} · {(b['ns'] - a['ns']) / 1e6:.2f} ms",
                ]
            )
        note = "清理顺序缺失，未获资格。" if slot == "A1-3" else "托管入口清理完成。"
        panels[slot + " · " + label] = panel(
            label + " · 保持目标逐条核对",
            f"隔离图，零运动接收端。横轴相对 SIGINT，曲线重合。{note}目标来自原记录的 EE 状态，不代表新运动。",
            "接收 ms",
            ["发布 Z mm", "实收 Z mm"],
            points,
        )
        if slot != "A1-3":
            events = [
                ("最后状态", "last_callback_ms"),
                ("信号", "origin"),
                ("结束轮询", "spin_return_ms"),
                ("执行器停止", "executor_ms"),
                ("销毁节点", "destroy_ms"),
                ("上下文关闭", "shutdown_ms"),
                ("入口返回", "end_ms"),
            ]
            times = sorted([(0 if k == "origin" else m[k], name) for name, k in events])
            panels[slot + " · 退出"] = panel(
                label + " · 生命周期",
                "相对 SIGINT，记录的是方法返回时刻。信号处理函数进入时刻不可见。",
                "序号",
                ["相对 ms"],
                [[i, t, name] for i, (t, name) in enumerate(times, 1)],
            )
    trace = lines(ROOT / "clock_trace.jsonl")
    for j, rid in enumerate(read(ROOT / "B1/sessions.json")["runs"], 1):
        data = []
        for f in trace:
            if f["request"]["run_id"] != rid:
                continue
            if f["event"] == "catchup" and f["step"] % 10:
                continue
            name = {"single": "单步", "catchup": "追帧", "paused": "暂停回执", "readback": "复读"}[
                f["event"]
            ]
            data.append([f["step"], f["qpos"][0], f["qvel"][0], f"{name} · {f['sim_s']:.3f} s"])
        panels[f"B1 · {j}"] = panel(
            "独立无执行器摆 · 绝对步与状态复读",
            "实际 MuJoCo 积分，追帧每十步显示一条，保留全部暂停帧。与机器人控制无连接。",
            "物理步",
            ["角度 rad", "角速度 rad/s"],
            data,
        )
    with (ROOT / "reference-dev-ns/schedule.csv").open() as f:
        data = [
            [
                int(r["step"]),
                1000 * float(r["expiry_margin_s"]),
                "本地安装 " + r["lease"] + " · 窗口 " + r["index"],
            ]
            for r in csv.DictReader(f)
        ]
    panels["B · 双参考缓冲"] = panel(
        "14 维静止参考 · 每窗结束后的有效期余量",
        "独立缓冲区。固定世界目标和合成源时戳，未接入 WBC。每 7 窗续装，剩余时间接近 50 ms 时先续装。",
        "起点步",
        ["剩余 ms"],
        data,
    )
    for key, title in [("reference-dev", "首次拒绝"), ("reference-dev-ns", "本地撤销")]:
        docs = load(key, "receipts")
        counts = Counter()
        data = []
        for row in docs:
            counts[row["kind"]] += 1
            data.append(
                [
                    row["step"],
                    counts["accepted"],
                    counts["installed"],
                    counts["canceled"],
                    row["kind"],
                ]
            )
        if key == "reference-dev":
            data.append([5128, 16, 16, 0, "源时钟不一致 · 拒绝"])
        panels["B · " + title] = panel(
            title + " · 仅本地回执",
            "本地解析和安装，未启动原生控制。保留首版失败与修正后的独立记录。",
            "物理步",
            ["接受", "安装", "撤销"],
            data,
        )
    for rec in read(ROOT / "boundary/result.json"):
        data = []
        for i, name in enumerate(rec["events"], 1):
            data.append([i, i, int(name == "RETURN"), name])
        panels["记录端 · " + rec["slot"]] = panel(
            "调用适配 · " + rec["slot"],
            "无图录制端。只检验调用路径，未占用原生 Q 槽，未运行手指。",
            "序号",
            ["边界事件", "录制端已返回"],
            data,
        )
    samples = []
    count = Counter()
    with (ROOT / "scheduler-dev/calls.csv").open() as f:
        journal = list(csv.DictReader(f))
    for sample in journal:
        count[sample["role"]] += 1
        samples.append(
            [
                round((int(sample["wall_ns"]) - int(journal[0]["wall_ns"])) / 1e6, 3),
                count["fast"],
                count["slow"],
                float(sample["sim_s"]) * 1000,
                "固定帧 · " + sample["role"],
            ]
        )
    panels["B · 墙钟回调"] = panel(
        "暂停物理积分后的本机 LoopFunc",
        "只读计数回调。物理时间保持在 2 ms，两个周期任务仍然运行。没有运行控制器或策略。",
        "墙钟 ms",
        ["5 ms 计数", "20 ms 计数", "仿真 ms"],
        samples,
    )
    return panels


if __name__ == "__main__":
    review = archive()
    write(ROOT / "studio-v2.json", review)
    print(len(review), sum(len(p["data"]) for p in review.values()))
