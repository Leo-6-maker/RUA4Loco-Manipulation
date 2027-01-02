# R46-A6 独立复审 · B 桌再抬升

2027-01-02 · [agy 下一步任务书](../../docs/plans/R46A7_AGY.md) · [复算脚本](crosscheck.py) · [固定输出](summary.json)

**通过候选筛选与选点复核。退回“新策略物理收益、严格逐包与真实 EOF 已证”三项表述。** 保留唯一候选 `LIFT_handoff` 和原 24 格顺序。允许进入 A7 的原机只读核验与 CPU 实现。当前物理启动数为 0，未签发新许可。

核对了 [agy A6 报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/reports/r46a_relift/REPORT.md)、[预登记草案](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/reports/r46a_relift/PROTOCOL.md)、[CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/53277352553) 和 [Codex C7 源表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/fe3cfbf9bc7846760245ad632076b2dde5086416/reports/r46c_onset/C7_DRAFT.csv)。A6 协议列出的 11 个文件 SHA-256 全匹配，原 recount 与封存 JSON 按 LF 逐字节相同。另按可见表重选 12 源，复原全部 24 格、先后位各 6 次，和 C7 的 16 个 block_id 无重合。两项干预的下游影响仍可能互相作用。历史结局已经公开，选点可重建，不能称独立盲测。

本审查使用公开代码和投影表，没有原机 WSL 的 states.bin、feed.bin、原始收发及进程退出文件。下列结论受此限制。没有重积分或运行新的机器人仿真。

## 1　有多大机会提高 42 秒安全交付

| 口径 | 独立复算 | 可支持的判断 |
|---|---:|---|
| R44 G2 与 R45 M 的历史 SL 基线 | 240 源，89 败，其中 37 败曾完成再抬升 | 其余 52 败不在这次节点的直接覆盖内 |
| 历史 SL 触发 | 113，含 98 个已交付，15 个失败 | 若 15 全救回且零退化，历史增量上限 6.25 个百分点。每救 1 个只要损失 1 个就抵消 |
| 再抬升仍失败的条件覆盖 | 15/37，若只看评估拍达到夹持与高度条件则 15/18 | 两者分母不同，不能当救回率。15/89 才是全部 SL 失败的覆盖 |
| 另 20 个常规迁移源 | 触发 10，原 V 均交付 | 合并 123 个触发源的当拍抬升资格均满足，不能据此推断未来交付 |
| 10 个触发试点源 | 原 V 物理成功 8，其中 6 个 J=0，2 个 J=1 | 另 2 个阴性对照只检查不应变化的路径。同步 J=NA |
| 217 个合格评估拍 | 去重 201 源，整数年龄 30 ms 有 208 拍，40 ms 有 9 拍 | 两种判定差异 0，但历史样本没有 50 ms 边界覆盖 |

### 两个失败源把问题限定得很具体

用 [历史时间表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/reports/r46a_relift/b_timeline.csv) 量化。假定从交接机会到原 CHECK_ALIGN_B 的全部时间差都能转给末段，其他时长不变。与同延迟、同为 SL 且触发、原 V 成功的源比较。时间单位 ms。

| 原失败 | 进入 DESCEND_PLACE 时剩余 | 假设可转移 | 合计预算 | 同档进入下降至开爪后首次脱垫的最短值 / 中位数 | 加 200 ms 末窗后相对最短值仍差 |
|---|---:|---:|---:|---:|---:|
| S03 · G2_050 · 0 ms | 770 | 470 | 1240 | 1752 / 1836，48 源 | 712 |
| S04 · G2_116 · 40 ms | 1270 | 520 | 1790 | 1880 / 1962，50 源 | 290 |

这是事后敏感性计算。历史最快值不构成物理下界，200 ms 按原末窗名义长度计算。实际分叉可能改变横移、下降次数、接触和放置质量。应测量节省的时间是否传递至首次受理下降和最终脱垫，尤其是 S03/S04 的 PRE_PLACE 原长 3500/2680 ms。若同步 V 复现原结局，最理想物理结果也只有 2 胜 0 负，配对精确双侧 p=0.5。24 格用来判断机制能否成立，无法承担总体显著性证明。

## 2　必须修订的物理解释

- [采样代码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/lift_state_audit.py#L125-L179) 从同一条历史 V 取两拍。7.22 和 15.66 mm/s 分别是早拍和晚拍的速度中位数。+6.38 和 −11.43 mm 是 610 mm 减实测 TCP 高度。[候选](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/policy_a62.py#L553-L577) 仅输出 IDLE 转入 CHECK_ALIGN_B。实际横移方向、速度和净收益待测。
- [抬升目标为 625 mm，预放置目标为 610 mm](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r34/policies34.py#L63-L64)。到 621 mm 只说明高于下阶段目标。123 例 V 的实际 PRE_PLACE 提议均在原 CHECK_ALIGN_B 进入后 1 拍，届时几何差中位 −11.59 mm。拟跳过的第二条向上参考增量为 27.481–35.298 mm，中位 31.006 mm，勿与实测位移混算。交接拍 OBB 净空 61.03–76.09 mm 不保证之后的最小净空。
- [未覆盖表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/reports/r46a_relift/uncovered_relift_fails.csv) 中 22 例均为 pad=3、sup=0，19 例在首次可评估拍高度未达 580 mm。维持原门槛合理，替代动作是否可行仍未知。另 3 例中 M_072 的 TCP 595.3088 mm 独立低于 600 mm，即使校正视觉高度仍被挡。G2_024/051 是可见 pad 与同拍真值不一致，需区分源拍时延和噪声。
- [累计合格时长](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/shadow_a62.py#L354-L368) 用求和，通常不能代表连续尾长。本批 123 项均与从 true_relift_ms 至评估拍含端点的总时长相等，表内未见缺口。新实验直接报连续尾长。
- [两次撤臂异常](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/lift_state_audit.py#L254-L291) 的取样起于 t=0，机制标签由代码预填。表支持起始已有速度且随后衰减。未展示负时间接触或冲量，G2_144 还在 +10 ms 达峰。保留落桌弹跳假说，不独立确认冲量来源。

## 3　原检查器的三个可运行反例

[前缀实现](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/fork_audit.py#L34-L158) 与 [反馈解码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/shadow_a62.py#L46-L55) 的原函数片段均按散列绑定后在 CPU 上执行。

1. 0.03 与 0.030000000001 是不同的双精度值，格式化为九位有效数字后比较通过。
2. 单条反馈、单条提议、没有终态记录仍得到 eof_seen=True，两个同样不完整的流可通过。
3. 一整帧再多一个字节，读取器默默舍弃最后一个字节。

[回放循环](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc8078b351201d0b891900b5ccaceaff9cca4785/research/r46a_relift/fork_audit.py#L203-L335) 可跳过缺帧或空提议，状态部分沿用历史，阴性后段仅比较两个模型，事件按 CID 查四个参数有容差。38,609 是表中分叉前比较记录之和。保留十次 IDLE 和提交状态检查作为离线支持。现有证据不足以声称完整传输逐位相等或真实 EOF。反例证明检查存在盲区，未发现原档必然有错。

## 4　复算

在已获取两个研究分支的 Linux 仓库根目录运行。脚本只读两份固定导出，不需要 ROS 或仿真资产。

```bash
set -eu
d=$(mktemp -d)
mkdir "$d/a" "$d/c"
git archive dc8078b351201d0b891900b5ccaceaff9cca4785 reports/r46a_relift research/r46a_relift | tar -x -C "$d/a"
git archive fe3cfbf9bc7846760245ad632076b2dde5086416 reports/r46c_onset/C7_DRAFT.csv | tar -x -C "$d/c"
(cd "$d/a" && python3 -S -B -m research.r46a_relift.recount) | cmp - "$d/a/reports/r46a_relift/recount.json"
python3 -I -B reports/audit_r46a7/crosscheck.py "$d/a" "$d/c" | cmp - reports/audit_r46a7/summary.json
```
