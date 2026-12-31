"""Print the R35-B lift regression report. Reads archived files only, no simulator.

Usage: python lift_report.py RUN_DIR >lift_regression.md
Optional RUA_R33_ROOT locates the sealed original for a byte-level comparison.
"""

import csv
import hashlib
import json
import math
import os
import struct
import sys
from pathlib import Path

STATE = struct.Struct("<64d")
TICK = struct.Struct("<24d")
PRIOR = {
    "states.bin": "f8ed49fae4fa1632b31d5e2e8eca8e4d119a5bb2a873e62efbb6f20aaee48097",
    "ticks.bin": "12c66758c9d9be3d433348a7644a54ee222587235fa8a776ecb56a86261eb8bf",
}
PREFIX = "59d4dfe4daf14b41c5a07c593a3855ffb67f080ec771acc48b2c85f6db2b8359"
SKILLS = ("observe", "reach", "grasp", "lift")
MISSING = "—"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def show(value):
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)


def xyz(point):
    if not point:
        return MISSING
    return "(" + ", ".join(f"{v * 1000:.3f}" for v in point) + ")"


def table(header, rows):
    print()
    print("| " + " | ".join(header) + " |")
    print("|" + "---|" * len(header))
    for row in rows:
        print("| " + " | ".join(map(show, row)) + " |")
    print()


def binary(path, record):
    data = path.read_bytes() if path.is_file() else b""
    if len(data) % record.size:
        print(f"\n**证据缺口**　{path.name} 存在残行，仅展示完整记录。")
    return data[: len(data) - len(data) % record.size]


def first_difference(a, b, size, ignore):
    """Exact bytes, including the sign of zero. The tail length is not compared."""
    for offset in range(0, min(len(a), len(b)), size):
        old, new = a[offset : offset + size], b[offset : offset + size]
        if (
            old[: 8 * ignore] == new[: 8 * ignore]
            and old[8 * (ignore + 1) :] == new[8 * (ignore + 1) :]
        ):
            continue
        for col in range(size // 8):
            i = 8 * col
            if col != ignore and old[i : i + 8] != new[i : i + 8]:
                k = int(struct.unpack_from("<d", old)[0])
                x, y = (struct.unpack_from("<d", row, i)[0] for row in (old, new))
                return f"首差 k={k}，零基列 {col}，旧值 {x:.12g}，新值 {y:.12g}"
    return f"共同的 {min(len(a), len(b)) // size} 行逐位相同"


def previous():
    print("""## R33 的失败为何被冒烟总分漏掉

旧账本把 observe、reach、grasp 判为 verified，lift 判为 failed，末次摘要中物体 z 为 587.0 mm 且 held 为真，保护标志为假。旧总判据只检查前三项、保护和 z 大于 550 mm，所以仍给出 live_smoke_passed=true。

根据夹爪开始闭合、42 个反馈周期和控制参考变化，重建 Lift 起点为 k=7485。物体世界坐标为 (435.012, 0.762, 521.875) mm，原请求上抬 80 mm，目标为 (435.012, 0.762, 601.875) mm。以下为旧档可核对的采样，k 按 2 ms 计，均为零基索引。""")
    samples = (
        (7485, 521.875, 530.745, 3, 1),
        (7800, 556.988, 565.772, 3, 0),
        (7960, 569.169, 578.118, 3, 0),
        (8190, 587.016, 595.971, 3, 0),
    )
    table(["k", "物体 z / mm", "TCP z / mm", "夹指接触掩码", "支撑掩码"], samples)
    target = (0.4350123903116664, 0.0007624930819821805, 0.5218746525214798 + 0.08)
    tcp = (0.43389094162561637, 0.001006914738176829, 0.5959705999247826)
    obj = (0.43317244236598285, 0.0024586212103362925, 0.5870163469264433)
    print(f"""旧档 k=8190 时 TCP 与该目标相距 {1000 * math.dist(tcp, target):.3f} mm，已在旧后端的 12 mm 范围内。物体中心与目标仍相距 **{1000 * math.dist(obj, target):.3f} mm**，超出公共接口严格小于 15 mm 的要求。用该帧重放验证器得到 effect_missing。旧 states.bin 截至 k=8191，markers.csv 和 events.csv 均为空，旧终端失败码与最后一帧时刻没有完整留存。该码属于复算推断。

## 本轮判据

新后端用当前物体中心误差修正手臂参考，保留原增益和限幅。内部收敛余量为 9 mm，公共验收仍按起点加 80 mm、末端三维误差小于 15 mm 且保持抓持。独立状态评分另查悬空、足端、碰撞、保护与退出清理。只有四项均返回 verified 且 effect_verified 为真，并通过独立评分和交权收尾，才计作通过。""")


def differences(raw, controls):
    print("\n## 与旧档的首差\n")
    if len(raw) >= 7486 * STATE.size:
        h = hashlib.sha256()
        for k in range(5750, 7486):
            h.update(raw[k * STATE.size : k * STATE.size + 504])
        match = h.hexdigest() == PREFIX
        print(f"从 k=5750 到 k=7485，状态列 0–62 的历史前缀摘要相同　{show(match)}。")
    else:
        print("未覆盖历史 Lift 起点，无法完整比较前缀。")
    if not os.environ.get("RUA_R33_ROOT"):
        print("未提供 RUA_R33_ROOT，仅核对历史前缀摘要。")
        return
    old = Path(os.environ["RUA_R33_ROOT"]) / "outputs/SYS0-R33/core_runtime_smoke/live_run"
    if any(not (old / file).is_file() or digest(old / file) != sha for file, sha in PRIOR.items()):
        print("旧档不存在或摘要不匹配，停止逐行比较。")
        return
    for filename, current, record, ignore, label in (
        ("ticks.bin", controls, TICK, 3, "控制"),
        ("states.bin", raw, STATE, 63, "状态"),
    ):
        legacy = (old / filename).read_bytes()
        if current:
            result = first_difference(legacy, current, record.size, ignore)
            print(f"\n{label}记录从文件开头比到双方共同长度，剔除壁钟耗时列 {ignore}。{result}。")
    if len(controls) > 2994 * TICK.size and len(controls) % TICK.size == 0:
        a = TICK.unpack_from((old / "ticks.bin").read_bytes(), 2994 * TICK.size)
        b = TICK.unpack_from(controls, 2994 * TICK.size)
        if a[0] == b[0] == 7485:
            print(
                f"\n历史首个 Lift 参考时刻 k=7485，控制列 9–11 旧值 {xyz(a[9:12])} mm，新值 {xyz(b[9:12])} mm。参考值和物体实测位置分开记录。"
            )


def trajectory(raw, frames, skills, physical, proposals):
    print("\n## 轨迹与命令\n")
    origin = physical.get("origin_step")
    lift = skills.get("lift")
    if not lift or origin is None or not raw:
        print("缺少 Lift 返回、原点或原始状态。保留已有技能记录。")
        return
    k0, k1 = (origin + 5 * lift[name] for name in ("start_tick", "end_tick"))
    n = len(raw) // STATE.size
    if not 0 <= k0 < k1 < n:
        print("Lift 首尾样本未完整落入状态文件。")
        return

    def at(k):
        return STATE.unpack_from(raw, k * STATE.size)

    proposal_steps = {origin + 5 * c["tick"] for c in proposals if c["skill"] == "lift"}
    goal = (*at(k0)[49:51], at(k0)[51] + 0.08)
    last = at(k1)
    print(
        f"世界系目标 {xyz(goal)} mm。实测抬升 {(last[51] - at(k0)[51]) * 1000:.3f} mm，末次物体误差 **{math.dist(last[49:52], goal) * 1000:.3f} mm**，TCP 至该目标 {math.dist(last[15:18], goal) * 1000:.3f} mm。"
    )
    samples = []
    for k in sorted({k0, k1, n - 1, *range(k0, k1, 125), *proposal_steps}):
        if not k0 <= k < n:
            continue
        row = at(k)
        labels = []
        if k == k0:
            labels.append("入口")
        if k in proposal_steps:
            labels.append("提议")
        if k == k1:
            labels.append("返回")
        if k == n - 1:
            labels.append("尾帧")
        samples.append(
            (
                "/".join(labels) or "采样",
                k,
                2 * (k - k0),
                xyz(row[49:52]),
                xyz(row[15:18]),
                int(row[59]),
                int(row[61]),
                f"{math.dist(row[49:52], goal) * 1000:.3f}",
            )
        )
    table(
        ["阶段", "k", "相对 ms", "物体 xyz / mm", "TCP xyz / mm", "接触", "支撑", "误差 / mm"],
        samples,
    )
    lost = next((k for k in range(k0, n) if at(k)[59] != 3), None)
    print("双指接触持续到可见尾帧。" if lost is None else f"双指接触首次中断在 k={lost}。")
    if frames:
        gap = next((f["tick"] for i, f in enumerate(frames) if f["tick"] != i), None)
        repeated = next(
            (
                b["tick"]
                for a, b in zip(frames, frames[1:], strict=False)
                if b["capture_s"] <= a["capture_s"]
            ),
            None,
        )
        age = max(f["sim_s"] - f["capture_s"] for f in frames) * 1000
        print(
            f"\n共 {len(frames)} 帧公共观测，最大仿真采集年龄 {age:.3f} ms，首个序号异常 {show(gap)}，首个采集时钟重复或倒退 {show(repeated)}。"
        )
    commands = []
    for c in proposals:
        if c["skill"] != "lift":
            continue
        op, cid, epoch, x, y, z, dur, _ = c["proposed"]
        commands.append((c["tick"], int(cid), int(epoch), int(op), xyz((x, y, z)), f"{dur:.3f}"))
    if commands:
        table(["提议 tick", "ID", "epoch", "操作码", "参考增量 xyz / mm", "时长 / s"], commands)
        print("提议记录只表示执行意图。以下单独列出 plant 事件和状态证据。")


def main(run):
    summary = run / "lift.json"
    s = json.loads(summary.read_text())
    skills = s["skills"]
    physical = s.get("physical", {})
    checks = {
        key: (run / key).is_file() and digest(run / key) == expected
        for key, expected in s["sha256"].items()
    }
    complete = all(
        checks.get(k)
        for k in ("states.bin", "ticks.bin", "markers.csv", "events.csv", "lift_frames.jsonl")
    )
    passed = s["passed"] and complete and all(checks.values())
    print("# G1　公共 Lift 独立复验\n")
    print(
        f"**本次{'通过' if passed else '未通过或证据不完整'}。** 本页仅计一次 R33 同步仿真调试，独立于 G2 的 15 格工程矩阵。"
    )
    results = []
    for name in SKILLS:
        skill = skills.get(name, {})
        result = skill.get("result", {})
        judged = physical.get("skills", {}).get(name, {})
        results.append(
            (
                name,
                skill.get("start_tick"),
                skill.get("end_tick"),
                result.get("status", "未返回"),
                result.get("failure_code"),
                result.get("effect_verified"),
                judged.get("verified"),
                judged.get("held"),
                xyz(judged.get("object")),
                xyz(judged.get("tcp")),
            )
        )
    table(
        [
            "技能",
            "起 tick",
            "止 tick",
            "返回",
            "失败码",
            "效果通过",
            "独立状态通过",
            "持物",
            "物体 xyz / mm",
            "TCP xyz / mm",
        ],
        results,
    )
    previous()
    raw = binary(run / "states.bin", STATE)
    controls = binary(run / "ticks.bin", TICK)
    trace = run / "lift_frames.jsonl"
    frames = (
        [json.loads(line) for line in trace.read_text().splitlines()] if trace.is_file() else []
    )
    differences(raw, controls)
    trajectory(raw, frames, skills, physical, s.get("proposals", []))
    print("\n## 保护与退出\n")
    events = run / "events.csv"
    if events.is_file():
        with events.open() as stream:
            rows = list(csv.DictReader(stream))
        print(
            "plant 事件按顺序列为 "
            + ("，".join(f"{e['tick']} {e['event']} (ID {e['id']})" for e in rows) or MISSING)
            + "。"
        )
    print(f"""
退出码 {show(s.get("exit_code"))}。保护反馈帧 {show(s.get("protection"))}，保护标记 {show(physical.get("safety"))}，异常物理步数 {show(physical.get("violations"))}。传输异常 {show(s.get("fault"))}，运行错误 {s.get("errors", [])}。

交权回执 {show(s.get("release_confirmed"))}，同步尾段排空 {show(s.get("hold_drained"))}，HOLD 物理记录 {show(physical.get("hold_steps"))} 步，清洁结束 {show(physical.get("clean_end"))}。完整 120 步对应 240 ms 积分，首末采样间隔 238 ms。单次短时保持无法说明长期持稳或重复成功率。

## 校验

本次 lift.json SHA256 为 `{digest(summary)}`。外部证据摘要复核 {sum(checks.values())}/{len(checks)}。""")
    table(["原始记录", "SHA256", "匹配"], [(k, v, checks[k]) for k, v in s["sha256"].items()])
    print(
        "历史状态文件 SHA256 为 "
        + chr(96)
        + PRIOR["states.bin"]
        + chr(96)
        + "。历史案例对应 tests/r35b/test_lift.py。"
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
