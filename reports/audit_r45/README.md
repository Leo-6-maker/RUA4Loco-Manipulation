# R45 主审复核与 R46 分工

2027-01-02 · [给 agy 的任务书](../../docs/plans/R46A_AGY.md) · [独立复算](review.py) · [机读结果](summary.json) · [原报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/reports/r45/REPORT.md) · [PR #5](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/pull/5)

**裁决**　保留 R45 阴性主结果，冻结 V 为后续共同基线。V_DS、V_Cap2 均不晋级。R45 的 412 格公开分配、结果及摘要可以复算。执行时钟、撤回事件与 D 的出线证据仍待原机核对，暂缓合并与新物理启动。R46-A 先回答放手时机的独立价值。Codex 在另一条线上研究携物起步。

## 一、已经成立的主张

科学问题是同一 RUA 任务、相同可见信息、技能和冻结 System0 下，Execution Harness 选择**何时发哪一个可执行动作**，能否增加安全交付。任务分配是总效果的分母。动作受理、真实运动、放稳、实退、可信声明和调用方验收分别记账。

- [R31–34](../SYS0_R34_AUDIT.md) 在隔离 Go2-X5 仿真中走通抓取、携物行走、重新定位、接触抓放与扰动恢复。R34 真值同技能双方 48/48，带噪严格物理评分 B1 30/36、H1 25/36。预设不可恢复标签有反例。不能把技能升级或拒绝计为多交付。
- [R35](../r35b/physics_g3/REPORT.md) 同步直连、Direct、XR 在已测 4 种工况保真。[异步 +40 ms 的 XR](../r35b/physics_b3/REPORT.md) 仲裁使完整验收 0/3 → 3/3，物理交付无增量。[R36](../r36_joint/results/REPORT.md) 第 22 格保护，21 格安全交付，余下 138 格未启动。H2 贡献未识别。
- [R37](../SYS0_R37_REVIEW.md)、[R38](../SYS0_R38_REVIEW.md)、[R39](../r39/REPORT.md) 暴露了放置判断、末段余时和首次受理问题。R38 额外重抓可把偏差降至毫米级，截止时仍夹持。R39 的 5 次启动未进入主要比较。[R40](../SYS0_R40_REVIEW.md) 提出组合候选，[R41](../SYS0_R41_REVIEW.md) 在携物打滑 SL 子集观察到改善。早期停批和探索性样本不并入后续检验。
- 当前能支持的强结论限于隔离仿真、既定工位、夹持物体、任务脚本与可见状态代理。RL 控腿，OCS2/MRT 生成臂目标，底层执行和夹爪接触闭环冻结。Harness 编排原语、选恢复与检查证据。尚未证明真机、任意场景、任意物体、通用 LLM 规划增益或底盘六自由度与机械臂的统一全身控制。

### 从原始公开 CSV 重新配对

各行独立按区组比对。B 为当轮强基线，V 为组合编排策略，R2 包含后段撤臂与核验变化。不同版本、任务构成与停止规则不合并。p 为名义双侧精确 McNemar 值。at42 为 42 s 独立安全交付。J 为 at42、实测撤离及完整验收同时成立。

| 对照 | 可判对 | at42 | 胜 / 平 / 负 | p | J |
|---|---:|---:|---:|---:|---:|
| [R42-B C](../../reports/r42b/REPORT.md) B → V | 64 | 25 → 39 | 17 / 44 / 3 | .00258 | 14 → 21 |
| [R43 C](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/ledgers/C.csv) B → R2 | 64 | 21 → 36 | 18 / 43 / 3 | .00149 | 8 → 27 |
| R43 M V → R2 | 32 | 18 → 17 | 4 / 23 / 5 | 1 | 12 → 16 |
| [R44 G2](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/REPORT.md) B → V，预设次比较 | 144 | 51 → 88 | 47 / 87 / 10 | 7.51×10⁻⁷ | 30 → 51 |
| R44 G2 V → R2，另 1 对未知 | 143 | 87 → 87 | 26 / 91 / 26 | 1 | 51 → 75 |
| R45 M V → V_DS | 96 | 63 → 60 | 15 / 63 / 18 | .72833 | 41 → 39 |

**主线进展**　R42-B 和 R44 的 B → V 说明特定 SL 分布下整套编排有可重复的任务价值。R44 物理增量 +25.69 个百分点。R2 对 V 的 J 提高 16.78 个百分点（41 胜、17 负，p=.00223），物理非劣界未过。R44 G1 第 1 格技术中断，G3 未启动。不能从这些结果拆出每个模块的独立贡献，也不能把验收改善推成物理改善。

## 二、R45 的实质结果

本次使用 [回执](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/reports/r45/LAUNCH_RECEIPT.json)、[索引](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/reports/r45/archive_index.json)、[三份账本](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/cf4ca675ecf7035bc3299b9c124c92d208061a54/reports/r45/ledgers)、[分歧与阶段表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/reports/r45/causal_and_mechanism_audit.json)及冻结源码。独立重建所有 run_id、矩阵顺序、D 来源和可算终点，另运行原版 recount，解析后与 recount.json 相等。M/T/D 各有 105/3/15 次任务失败。账面安全停机、碰撞与完整性故障为 0。新启动 0。未取得 WSL 私有原件，不声称复验过每帧动力学、票据时钟或所有撤回。

| 场景 / 臂 | 触发早闭 | at42 | 交付且实退 | J |
|---|---:|---:|---:|---:|
| 异步 SL M，V | 0 | 63/96 | 50/96 | 41/96 |
| M，固定次数 V_Cap2 | 16 | 60/96 | 46/96 | 36/96 |
| M，进展感知 V_DS | 10 | 60/96 | 47/96 | 39/96 |
| 常规 T，V / Cap2 / DS | 0 / 5 / 1 | 20 / 18 / 19，均分母 20 | 20 / 18 / 19 | 19 / 18 / 19 |
| 同步 D，V / Cap2 / DS / Ratio | 0 / 14 / 10 / 11 | 10 / 13 / 13 / 13，均分母 16 | 6 / 8 / 7 / 8，事后复核 | NA |

1. **主比较约束**　DS − V 为 −3.125 个百分点，原 20,000 次分层区组重采样的 95% 区间 [−14.583, +8.333]。未检出增益，仍容得下有意义的正负效应。DS − Cap2 为 14 胜 14 负。T 每模板 4 对，只有两个相位，无法确证常规非劣。
2. **谁真正接受了干预**　M 的 DS 触发 10 次，at42 为 5/10，对 V 为 0 胜 6 平 4 负。J 为 0/10，对 V 为 0 胜 3 平 7 负。全部 15 个物理胜例和 15 个 J 胜例均无早闭。触发是运行后的变量，不能据此估计伤害。主比较 33 个物理差异对在公开表中均标注为干预前分歧，首个事件差异在第 4–895 拍。另两组上界为 1273 和 1040 拍。事件时间差不必然表示力矩差，更不能把全部差异归因于抖动。真实异步总效果与同状态动作效应分开回答。
3. **D 的正证据与分母**　16 个来自 R44 的选择性状态。64 格可比 FEED 与分叉列报零差，不覆盖全部求解器隐态。DS 相对 V 的 3 胜 0 负（p=.25）出现在 D_02/03/10，三次均未按时实退。DS 相对 Cap2 为 1 胜 14 平 1 负。D_15 是过早截断可能有害的样例，D_01 提供反方向证据。不能据此宣称选择性早闭在总体上更安全。D 的 J、完整验收保留 NA。
4. **截止造成右删失**　D_01、09、11 两臂均在 DESCEND_PLACE 到期。D_09 的 V 在第 4104 拍进入，DS 在 3920 拍进入，观察到的 0.96 s 与 2.80 s 均由同一个 4200 截止点决定。另两对同理。可说更早到达仍未交付，无法量出下降还需多久。已见 RELEASE 的 D_03 可补作机制对照，需再核实际受理和脱垫。
5. **末段失败需要分型**　按 M 未交付、末相 RELEASE/RETRACT、最终 XY ≤15 mm 取 18 格。6 格末次脱垫 NA，7 格末次脱垫后不足 200 ms，M_014/DS 剩 760 ms 却无后续合格窗。M_011/026/029 的 DS 和 M_086 的 Cap2 有末次脱垫后合格窗，末窗又不通过。M_029 最终 XY 为 11.661 mm。这 18 格无法统一归入“只差等待”。托举、回触、再滑、速度及目标变化有待逐帧区分。
6. **放置机会尚待实测**　报告列 83 个 V 终段，53+19+9 只覆盖 81 个。12 次放置停滞、8 次失败、10 次首放的逐例依据尚未公开。两种干预必须在同一 V 母样本上计算并集和交集，不可把另一臂的 10 次触发直接相加。真值支撑只能供独立评分。可见 support=4 源自视觉位置分区，与低高度门限高度重合。538 mm 附近的低实降支持进一步研究，浮动基座计划与实执行不匹配仍是假说，缺少优化器内部计划与约束激活记录。

## 三、起步与放手为什么要分开

| V 的相对 RL 相位 | 历史 midgap 标签 | 安全交付 | J |
|---|---:|---:|---:|
| R44 偶 / 奇，各 72 | 18 / 0 | 43 / 45 | 33 / 18 |
| R45 偶 / 奇，各 48 | 10 / 0 | 31 / 32 | 24 / 17 |

**触地点勘误**　复核期间 Codex 新增 [C2 时序表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/6d3bd9671f570f926723a2f0fc974ebeea503156/reports/r46c/onsets.csv) 与[提取说明](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/6d3bd9671f570f926723a2f0fc974ebeea503156/reports/r46c/C2.md)。我按 block 与 order 对齐 R44 G2 V 144 格。4 格没有进入起步，140 格均记录了先失去双垫接触、再触 A 桌。122 格在 A 桌重新抬升。历史 midgap 的 18 格中有 **17 格首次触地在 A 桌近侧**，到触地前 y 最大仅 61.04 mm。唯一标为桌间的是 015，首条 WALK 与打滑锚相隔 2 秒。R45 仍只有历史标签，需逐条定位。不要将失去指垫、重新落桌、落地和最终任务失败混作一个事件。Codex 的 [S1 运动学判断](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/6d3bd9671f570f926723a2f0fc974ebeea503156/reports/r46c/S1_FREEZE.md) 属于事后冻结，尚无减速干预收益证据。

取 abort_reason 精确为 unrecoverable_midgap_floor_drop。两轮各自观察到强相位关联。两组后续死亡原因和余时分布可能不同，不能由此指定奇数相位执行。R45 仅用偶数 shift，绝对与相对相位奇偶相同。−7、−5 代入现行 origin_step 得 5732、5737，均不满足五步对齐。新时钟实验单独立项。Codex 继续读首次携物平移，agy 研究放置。二者都要说明减少局部失败后，有多少任务能通过最终判据。

## 四、原机补核及复现

- 按索引的 UTC 结束时刻减回执开窗时刻，M 最多容纳 14,050.428 s。cost_s 累计 14,638.895 s，差 588.467 s。到 D 结束三阶段累计仍多 496.766 s。各阶段首尾票据 UTC 均为 null。需对齐票据、实际发车、单调时钟与主机 UTC 校时，暂不判断是否提前运行。报告所列 R44 STOP 摘要以 b5db3d74 开头，索引以 4c56109d 开头，须比对同一文件原始字节。
- [上游 WG](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/research/r44/policy.py#L231-L303) 发出 wg_safe_retract_unverified_halt。[异步计数](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/research/r45/runner.py#L217-L219) 和 [同步结算](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/cf4ca675ecf7035bc3299b9c124c92d208061a54/research/r45/d_replay.py#L614-L650) 查的是另一种字段组合。计数为零无法排除漏记，也没有直接证据表明本批确有漏停。同步异常路径还可能将缺证异常误分为纯前缀失配。已报 64 格均匹配，没有使用这项豁免。
- 执行链为 P 2cad49d4 → E f6f6ecc4 → L 6efadb5d → R cf4ca675。[提交 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/53174453027) 与 [PR CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/53174940399) 通过。CI 无法替代上述主机证据。

在本审查分支根目录用 Python 3.11+ 和已获取历史分支的 Git 运行。脚本只读公开文件，使用本分支既有 R36-B 模板读取器。三份导出分别取 R45、R43 与 R46-C，避免假定历史工作树已合并。

```bash
set -eu
src=$(mktemp -d)
git archive cf4ca675ecf7035bc3299b9c124c92d208061a54 research/r45 reports/r45 reports/r44/ledgers/G2.csv reports/r42b/ledgers/C.csv | tar -x -C "$src"
git archive dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0 reports/r43/ledgers/C.csv reports/r43/ledgers/M.csv | tar -x -C "$src"
git archive 6d3bd9671f570f926723a2f0fc974ebeea503156 reports/r46c/onsets.csv | tar -x -C "$src"
python3 -I -B reports/audit_r45/review.py "$src" > "$src/review.json"
diff -u reports/audit_r45/summary.json "$src/review.json"
(cd "$src" && python3 -S -B -m research.r45.recount > reproduction.json)
```

统计设计敏感性见 [summary.json](summary.json) 的 planning_power。假设独立配对、真实不一致概率固定在 33/96，先对不一致数取二项分布，再对条件胜率 (1+Δ/d)/2 加总双侧精确检验的拒绝概率。128 对检出 +6 / +8 个百分点的把握度约 17% / 29%。这是规划假设，换策略后需重估。不能用事后子组或多看几次结果来补足把握度。
