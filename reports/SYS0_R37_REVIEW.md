# R37 主审复核与 R38 取舍

2026-12-29 · [下一轮](../docs/plans/R38_LONG_RUN.md) · [固定交接](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/HANDOFF.md) · [补审](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/supplement/README.md) · [主判](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/ENDPOINTS.md) · [原始资料复算方式](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/supplement/REPRODUCE.md)

**接受 R37 的有限结论，保留负结果，结束本轮。** 复核范围为 GitHub 上的代码、逐格与逐拍公开表。未在原机重积分，未独立确认库外原件。旧 D、V 和 J1 永久关闭。R37 测的是执行层内的放置规则差异，四臂都使用执行层。

## 研究主线

在同样的任务、技能、控制器和预算下，RUA 与 System0 之间的 Execution Harness 能否读懂运动结果，改变下一条实际执行的动作，让机器人在截止前多完成安全交付？

| 证据 | 可以说什么 | 仍需证明 |
|---|---|---|
| [R34](SYS0_R34_AUDIT.md) | 仿真接触抓放、行走搬运已成立。同技能真值双方 48/48，带噪可恢复组严格末窗 B1 30/36、H1 25/36 | 优于强基线的物理交付率 |
| [R35-A](SYS0_R35_A2_RESULTS.md) · [B](SYS0_R35_B_RESULTS.md) | 四个域内状态仅臂恢复 4/4、底盘恢复 3/4。同步三路保真。异步 XR +40 ms 完整验收 0/3 → 3/3，物理均 3/3 | 未选任务总体的收益，及验收改善以外的物理增量 |
| [R36](SYS0_R36_J1_REVIEW.md) | 联合试点启动 22/160，安全交付 21，桌碰保护 1，后续 138 未启 | 先于 H2 选择已出现驱动差异，不能归因唯一胜例 |
| [R37 总账](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/ledger.csv) | D 四臂各 8，已证数 5、4、6、5。V 四个配齐区组各 3/4。随后第 17 格首抓触发保护，79 未启 | C3 对 C2 在 D 双方已知 5 对，V 仅 2 对，均同成。没有可检验的已知胜负，也没有等效结论 |

## 三个会改变下一轮设计的发现

1. **放置后的恢复值得单独试验。** 在 49 个启动任务中，32 已证、1 保护失败、16 缺末窗。筛选 `started=1, at42=NA`，16 条都有早期合格窗，15 条以 `unrecoverable_time_infeasible_b` 结束，1 条以掉落判断结束。早期达标与最终交付之间可能有受扰滑移、核验偏差和恢复。15 条代表诊断机会，不能当作 15 个能救回的失败。先让拒绝后的物理结果可观测，再检验改变动作是否有效。
2. **换一个更准的支撑位，未必改变动作。** 复算 [D](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/D/choices.csv) 234 行和 [V](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/V/choices.csv) 95 行。保留每行原有提议、可用性、连续计数和历史，只将 [common](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/research/r37/choice.py) 中的 `support_proxy` 换成同拍 `true_b`。原输入在各自执行臂与记录吻合。替换后 C2 改变 **0/329** 个局部选择，C3 也为 **0/329**。V 下降时代理报阳性 43 次，实际同拍接触仅 2 次。22 个实际非 KEEP 选择都发生在 B 接触且双垫仍接触时。接触不能证明桌面已经承重。这个单字段敏感性检查未重算历史，也未估计更换整套感知的闭环效果。
3. **找到过动作被下一拍抵消的例子。** [历史索引](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/reports/r37/supplement/r38/points.csv) 63 行来自 40 条轨迹，其中 C3 与 C2 首差仅 6 行、4 个区组。D 第 14 格在 3618 拍 WAIT，3619 拍复用 3615 源，3625 拍受理 −20.185 mm 下降。D 第 25 格连续等待后，第 2114 拍复用 2110 源，2116 拍受理 −9.742 mm 下降。两格最后都交付。它们可反驳“等一拍一定阻止下降”，也能检验干预会不会伤害原有成功。另有 65 次原生转 RELEASE，其中 35 次该拍无 B 接触。[旧适配器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9f1532b6b86e9fe0854a58782d9107fa1ab83f2b/research/r37/provider.py) 只改下降提议，不能延后这些原生转移。故分开测等待延续和开爪时机。

**资源判断。** 49 行 `cost_s` 合计 38.57 分钟，中位 52.03 秒。这是逐格用时，不能把其余墙钟都算作工程开销。下一轮优先尽早运行小对照，信息不足就换问题。没有必要以文档数量、测试数量或用满时长考核研究。

## 复算局部选择

在交接版本根目录用标准库执行。只读公开表，未向策略提供真值。

```python
import csv
from pathlib import Path

rows = []
for stage in ("D", "V"):
    with Path(f"reports/r37/{stage}/choices.csv").open(newline="") as f:
        rows.extend(csv.DictReader(f))


def local(r, arm, support):
    def n(k):
        return float(r[k])

    if r["move"] != "1" or not n("dz_mm") < 0 or r["progress"] == "NA":
        return "KEEP"
    if arm == "C2":
        risk = n("progress") <= 2
    else:
        risk = (
            r["lower"] != "NA"
            and n("bottom") <= 5
            and n("lower") < 0
            and n("wrist") + n("lower") <= 20
        )
    if not (
        risk
        and n("usable")
        and n("dual_proxy")
        and n(support)
        and abs(n("z")) <= 15
        and n("xy") <= 15
    ):
        return "KEEP"
    if n("consecutive") >= 6 and n("xy") <= 9:
        return "RELEASE"
    return "WAIT" if n("wait_age") < 18 else "KEEP"


for a in ("C2", "C3"):
    old = [local(r, a, "support_proxy") for r in rows]
    assert all(d == r["action"] for d, r in zip(old, rows) if r["arm"] == a)
    print(a, len(rows), sum(d != local(r, a, "true_b") for d, r in zip(old, rows)))
```
