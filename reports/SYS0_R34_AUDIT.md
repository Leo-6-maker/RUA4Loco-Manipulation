# R34 审计结论与证据边界

2026-12-26 · [研究版本](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/16d58043c920a9d83d7629c7e8a712540fb0acad) · [复算快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/48f2bcd61ce0501f36fcba111f06e30bff68a679) · [R34 实验报告](SYS0_R34.md) · [R35 分工](../NEXT.md)

本页给出 C01 独立审计对历史报告的解释与更正。原报告、协议、评分程序和实验账本原样保留。研究对象是 Robot-Use Agent 与 System0 之间的执行决策。主实验使用脚本和 Go2-X5 专用仿真副本，真实机器人、安装版完整双桌任务、LLM 自主规划均未验证。

## 已经建立的物理证据

- R32 静态两套实验 486 条，R33 移动实验 400 条。R33 完整方案在 35 个预设可恢复条件下交付 26 次，四个基线各 11 次。42.86 个百分点的差值包含导航和技能差异。固定序列 F 有 27 次虚假成功，完整方案为 0。
- 冻结腿部 RL 执行行走。OCS2/MRT 通过姿态模式的 WbcBridgeCore 输出六轴机械臂位置与速度目标，关节 PD 驱动，夹爪独立控制。名义携物重积分中 60 g 方块重力为 0.58860 N，双垫和腕部几何体平均竖向贡献分别约 0.58671 N 与 0.00251 N。证据支持接触搬运，未证明腿臂联合力矩优化。
- 原机审计按存档臂目标对 R32–R34 合计 32 个回合、733,545 步做条件重积分。所比物理量最大绝对差为 0。该检查未重新求解完整 OCS2 与 Agent 闭环。完整轨迹、权重和原生依赖未上传。

## 两套时间口径必须同时保留

| 任务与终点 | 规则基线 B1 | 相同 G1 技能的 H1 |
|---|---:|---:|
| 平行真值可恢复交付 | 48/48 | 48/48 |
| 平行真值按标签拒绝 | 8/16 | 16/16 |
| L 形真值可恢复交付 | 10/10 | 10/10 |
| 带噪可恢复，原记录末窗 | 31/36 | 25/36 |
| 带噪可恢复，严格 42 s 物理达标 | 30/36 | 25/36 |
| 带噪可恢复，物理达标且按时声明 | 27/36 | 23/36 |
| 带噪按标签拒绝 | 6/12 | 11/12 |

严格截止按 origin 后相对步 20900–20999，每步 2 ms。尾窗 100 帧均须 B 桌支撑、无指垫接触、水平误差 ≤15 mm、速率 <15 mm/s，另查抓持、抬升和安全。声明另查 claimed_success 与 done_tick ≤4200。缺窗不记为有成功证据，物理状态保持未知。按时声明不保证已完全静稳。

- 带噪 F3 s1 B1 在 41.896 s 已有一次合格窗，截止前最后 19 帧又超速。F3 s5 B1 在 40.222 s 放稳，42.33 s 才声明。
- 真值平行综合净增 8 次全部来自 F7 拒绝。带噪 F7 s0、s1 B1 在重抓后 40.828、40.688 s 物理达标，均未按时声明。两对早在 D2 就分叉，足以反驳任务族绝对不可恢复，尚无法评价 H1 所处状态的替代动作。
- 带噪可恢复任务中，24 对共同交付样本的平均里程缩短 10.81%。计入全部 36 个分配的任务里程后，B1 为 47.393/30 = 1.580 m/件，H1 为 41.684/25 = 1.667 m/件。未到 origin 的启动失败保留在分配中，启动里程另列。此指标未估计能耗。

## 为什么下一轮分两路

1. 有 15 对历史记录在 B 桌拒绝前可比。B1 都重抓且到截止仍双垫无托，H1 进入 HOLD 后只记录 120 帧。7 个状态有待检验的仅臂机会。89 次历史仅臂尝试中，84 次出现重放合格窗，70 次短于 10.8 s，82 次声明均不早于 10.8 s。扫描包含原始尾段，不能将时长分布当作被拒状态的成功率。
2. B 桌预置外力 240 次，实际触发 212 次，其中 211 次受力窗指垫再接触。带噪 F6 s5 H1 在 B 桌开爪后遇扰滑落。另有五次报告掉落时物体尚在双垫之间。需隔离放手、净空、故障识别和时间门的作用。
3. 通用 Runtime 的 R33 冒烟记录中物体升到 0.587 m，仍被夹持，但 lift_status 为 failed。旧总判据漏查该项。R34 主矩阵由研究脚本直连，XR 另测 12 次，共 8 次物理交付、2 次落地拒绝、2 次撤权保持。同步三对记录前 63 列一致。XR 回执只涉及命令托管，物理成功需另证。

## 复核范围

公开仓库根目录运行 `python3 -I -B scripts/check_r34_ledgers.py` 复核原协议的 404 条账目。严格截止、接触、力与重积分来自原机 C01 审计，不能仅凭公开账本重建。原机可用 R34 的 `frames.csv`、`prefix/forks.csv`、`prefix/durations.csv`、`noise/nudge_all.csv`、`paths/path_episodes.csv`、`replay25.csv` 与 R33 的 `episode_ledger.csv` 交叉核对。原机两卷审计包 SHA-256 为 `da27f71530cd18863770c4e3dfadafd2ba8eb11af732283796abcf50764e13b2`。事后分析独立标记，不回写 R34 原评分。

### 可公开复算的 C01 摘要

以下是已经核对原机文件清单的字段摘录。表格彼此重叠，不能加到 404 条分母上。空值代表未观察到相应时刻或缺少窗口。以原始实验 ID 关联公开账本。

- [96 条带噪结果](audit_r34/noisy42.csv) 取自 frames 和 path_episodes。label_ref 表示期望拒绝，published 是原物理交付分，at42 是独立截止结果，claim_strict 为同时按时声明，streak42 是末尾连续合格帧数。task_path_m 从 origin 累计至截止或提前终止。
- [15 对分叉位置](audit_r34/forks.csv) 取自 prefix/forks，增加批次和 tick。k、origin、first_close 是绝对物理步，dy_B_m 为 B1 决策时观测横向偏差。A、B 批均属 agy 路线。H_120 为原 HOLD 记录，B_sup_42 与 B_pad_42 为 B1 截止支撑与垫掩码。
- [131 条 B 桌恢复](audit_r34/recoveries.csv) 取自 prefix/durations 与 frames。route 为起始路线，t_need 与 t_rem_s 单位秒，带 k 的时刻以绝对物理步为单位。window_k 必须在本次重抓再开爪后取得连续合格窗。

在仓库根目录用 Python 3.11 执行下段，可核对摘要一致性。预期两行分别为 B1 的 36、[31, 30, 27]、47.393 与 H1 的 36、[25, 25, 23]、41.684，末行是 131、89、84、70。

```python
import csv
from pathlib import Path


def read(p):
    with Path(p).open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


root = Path("reports/audit_r34")
noisy = read(root / "noisy42.csv")
ledger = read("research/r34/results/confirm34_deployable_ledger.csv")
assert len(noisy) == len(ledger) == 96
refs = {r["id"]: r for r in ledger}
assert set(refs) == {r["id"] for r in noisy} and len(refs) == 96
for r in noisy:
    ref = refs[r["id"]]
    assert r["label_ref"] == ref["expect_refusal"]
    assert r["published"] == ref["physical_success"]
    assert r["claimed"] == ref["claimed_success"]
    reported = r["claimed"] == "True" and 0 <= int(r["done_tick"]) <= 4200
    assert (r["claim_strict"] == "True") == (reported and r["at42"] == "True")
for arm in ("B1", "H1"):
    sub = [r for r in noisy if r["label_ref"] == "False" and refs[r["id"]]["arm"] == arm]
    keys = ("published", "at42", "claim_strict")
    counts = [sum(r[k] == "True" for r in sub) for k in keys]
    print(arm, len(sub), counts, round(sum(float(r["task_path_m"]) for r in sub), 3))
forks = read(root / "forks.csv")
assert len(forks) == len({r["B1"] for r in forks}) == 15
assert all(int(r["k"]) == int(r["origin"]) + 5 * int(r["tick"]) for r in forks)
assert sum(r["batch"] == "A" for r in forks) == 7
records = read(root / "recoveries.csv")
arm_only = [r for r in records if r["route"] == "arm_only"]
dt = [int(r["window_k"]) - int(r["start_k"]) for r in arm_only if r["window_k"]]
print(len(records), len(arm_only), len(dt), sum(t < 5400 for t in dt))
```
