# R41 主审复核 ｜ 在什么条件下能多交付，什么时候能真正撤离

2026-12-30 · [R41-A 原报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7f14da3e0bc0ec404c254e4b5d702d118ce0406a/reports/r41a/REPORT.md) · [R41-B 原报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/REPORT.md) · [逐对复算](audit_r41/c_pairs.csv) · [给 agy 的 R42-A 任务书](../docs/plans/R42A_AGY.md)

**裁决**　保留 R41-B 的局部正向证据，关闭两轮旧批。优先在冻结 System0 上复验 SL 的任务编排增益，把高延迟下交付后能否真正撤离作为下一项设计问题。在主比较之外查证末端偏航的现有指令链。机身姿态和运动中另发臂动作留到独立接口研究。

## 复核边界

我核对了 A `7f14da3e0bc0ec404c254e4b5d702d118ce0406a`、B `b3161412738fdc558521d33337737075d021af8e`、[原任务书](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1de93ea9a5d56d63f2a821f0389ea2b9d232efbe/docs/plans/R41A_AGY.md)与代码。A、B 的结果提交分别可查 [A CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52682875250) 和 [B CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52712746356)。B 报告所列前四阶段执行版本为 `88cc4d7e3a85ce90ab277824337ee71112e119cb`，Q 为 `8a13c25d95b86e6434893374f23449c9a77952d8`。

复算了 [B 公开清单](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/manifest.json) 16/16 个文件 SHA-256，运行[原汇总器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41b/recount.py)与封存一致。另从五份 CSV 独立计数，按 [C 原表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/ledgers/C.csv) 的 block_id 匹配 B/V，核同 seed、phase、shift、delay 和模板。未取得原机全部原始流，本次没有重积分、逐步重建接触或实机验证。表内的 raw、动作与净空信息在此范围内解读。带噪视觉和仿真接触力仍有观测假设。

## 一　停止与样本

- A 在第 5 格保护。4/5 安全交付且实退，3/5 完整验收。[A03](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7f14da3e0bc0ec404c254e4b5d702d118ce0406a/reports/r41a/stop_5_autopsy.json) 的实测高度比抓取阈值高 0.047 mm。低净空时交权进入 mode=3，记录显示 338 ms 内下沉 27.376 mm。交权与开爪是不同事件，交权也不能推出静止。
- B 中 S0、A、F、C 共 2 + 8 + 64 + 102 = 176 格。C 的第 102 格即 C51 的 B 触发原生保护，按失败保留。余 13 对未启动。C51 属于已知配对，不可删除。S0、A 含历史工况重复，不能充作新的独立证据。
- [B 协议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41b/PROTOCOL.md) 要求原生保护后停止全部新启动。[Q 协议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41b/Q_PROTOCOL.md) 及 [Q 执行器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41b/q_runner.py#L24-L64) 另建了停止标记，记录父批停止状态但没有用它阻止运行。公开材料未核到覆盖 C 停批后 Q 的独立新指令。请补充可核时间与授权范围，缺证就明确标注。保留两次报称零物理步的失败目录和 Q 的 16 格，仅作事后探索。Q 不补 C，不视作主批合规通过。
- 合看 192 个不同 run_id，账本的完整性故障和对外虚假成功均为 0，原生保护 1 次。C45 的 V 有一次内部假 DONE，末窗误差约 15.71 mm。保留内部与公开两种口径。

## 二　从 51 对能推到哪里

B 为 WG_ONLY 加共同防护与恢复基础，V 为 H40_V2 加同一防护，见[开关表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41a/policy.py#L102-L123)。比较的是整套新增编排的增量。两臂已经都有 Harness。下表实退取交付与持续实测撤离的交集。完整验收取公共验收字段，需另查两者交集。

| 已知配对 | 安全交付 B → V | 交付胜 / 负 | 交付并实退 B → V | 完整验收 B → V | 平均节时 B−V |
|---|---|---|---|---|---|
| C 全部 51 | 39 → 46 | 9 / 2 | 39 → 41 | 38 → 41 | +1.211 s |
| SL 15 | 5 → 13 | 8 / 0 | 5 → 8 | 4 → 8 | +0.629 s |
| SL 0 ms 9 | 4 → 8 | 4 / 0 | 4 → 7 | 3 → 7 | +1.984 s |
| SL 40 ms 6 | 1 → 5 | 4 / 0 | 1 → 1 | 1 → 1 | −1.405 s |
| 其余模板 36 | 34 → 33 | 1 / 2 | 34 → 33 | 34 → 33 | +1.454 s |

1. 交付净增 7/51，双侧精确 McNemar p=0.06543。交付并实退 6 胜 4 负，p=0.75391。验收 6 胜 3 负，p=0.50781。64 对原分配交付净差可能介于 −9.38 与 +31.25 个百分点。选择性停批后，已知样本的区间或次要终点不能替代原主检验。
2. SL 的双侧 p=0.0078125 是很值得复验的分层发现。它来自[固定模板](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r36b/allocation.py#L61-L104)中的 [T1S2_05](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r36b/inputs/T1_S2_MATRIX.json)，兼有携物打滑、外力、放手后再推和更远工位。不能把净增 8 次归给某个模块或单一打滑因素。其余模板中 V 在 C31 和 C45 各退化一次。
3. 按原定义，交付且按时可信声明时取 DONE 拍数除 100，其余已知记录取 42 s。均值从 37.310 降到 36.099 s。34 快、10 慢、7 平，双侧符号检验 p=0.000388 检验方向。双方达标 35 对的平均差 1.755 s 受筛选影响。原表 cost_s 是墙钟，不能拿来算物理节时。SL 单对 C01 贡献 10.30 s，超过该组净节时总和 9.43 s。
4. SL 40 ms 中完整验收的 1 → 1 含一胜一负。C23 新增验收，C34 丢失验收。C51 的 B 因保护失败，V 交付却没有持续实退。对 #102 加共同停靠防护会改变对照的表现，因此新实验也可能推翻旧增益。

## 三　下一个动作应该改在哪里

- [F 的 16 个四臂区组](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/ledgers/F.csv) 中 W0T0、W1T0、W0T1、W1T1 交付依次为 12、14、14、15，完整验收为 8、12、11、11。时间规则 T 和航点交接 W 可能相互影响。只有 3 个 WH_ARM_ADMIT 计数，普通 REC 也能进入部分路径，需看同输入首差和实际受理。
- C 的 V 中有 8 个晚时纯臂准入，其中 6 个物理交付，1 个完整验收。7 个止于 RETRACT，全部缺少 EO 交接。只有 C05、C13、C22 在这 8 个中还记录了 gated 时间判定差异。按是否触发分组属于处理后描述。
- 7 个 RETRACT 中只有 5 个完成物理交付。C05 直到 41.814 s 才脱垫，剩余 186 ms，旧放稳记录不属于最后一次抓放。C27 曾重新放稳但末窗失败。C20、C51 记录了退出时刻，却未保持到终窗。要分别找出末次脱垫过晚、末次放置失稳、实退不足与结算超时各自的动作原因。
- [Q](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/ledgers/Q.csv) 的 Q02、Q06、Q08 触发 EO-RC，两臂都交付并验收，节时依次为 0.01、1.42、0.00 s。唯一物理胜例 Q07 及完整验收胜例 Q03、Q07 没有这个触发。三次中间决策变化不能计作三次新增交付。新的探索要追踪提前交接、下游补步和最后一次实退之间的净变化。

## 四　两个安全证据缺口

**桌 A**　192 格未见桌 A 碰撞停机。两臂都用了 WG v2，不能估计它单独降低了多少风险。68 次 WG 计数分布在 62 格。6 次抬升计数只来自同一工况的 S0_01 及 A03 两次重复，三格均中止任务。[runner](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41b/runner.py#L238-L245) 统计 shadow 记录，必须再查真受理与实际运动。[代码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r41b/policy.py#L95-L138) 允许在两次上抬后即使未证腕隙达到 70 mm 也发交权，未见活动 ID 的等待也只有 120 拍。不能把设计目标直接写作已保证的不变量。

**桌 B**　[报警记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/stop_102_autopsy.json) 显示相对 27.484 s、PRE_PLACE、geom 8 对 74，记录距离 +0.976934 mm。触发了原生保护，正距离不能证明穿透。[场景](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/scenes/scene_two_station.xml#L99) 中鼻球局部偏置 (293, 0, −60) mm，半径 47 mm，桌前沿 x=390 mm。按 1 mm 裕量，姿态未知时有保守前沿余量下界
`390 − x_base − hypot(293,60) − 47 − 1 ≈ 42.92 − x_base` mm。
[默认停靠点](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/policies34.py#L236-L249) 的 x 上限 10 mm 与[末航点容差](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/policies34.py#L551-L585) 32 mm 组合，在边缘只剩约 0.92 mm 的下界，尚未包含滞后、制动和站稳后漂移。这是一个保守算例，不能替代 #102 原始姿态和实际停靠路线重建。前鼻单球同样不能代表足、腕和整机安全。

## 五　冻结 WBC 的实际利用边界

1. [plant](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/testbed/plant34.cpp#L128-L175) 给腿部 RL 的是平面速度与偏航角速度。行走时已有机身相对携物跟踪。OCS2/MRT 和采用 CMD_MODE_POSE_ONLY 的 [WbcBridgeCore](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/testbed/solver34.cpp#L139-L186) 生成臂关节目标，PD 执行。求解器导出的底座字段 12–17 没有作为该路径的腿部控制指令。无法定义有依据的“已利用 35%–45%”。更好的度量是命令覆盖、跟踪、可达域、退出和交付。
2. [standing](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/src/rua/harness/mobile.py#L72-L75) 的 55 是[每 2 ms 更新的物理步](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/testbed/plant34.cpp#L495-L501)，即约 110 ms。另有约 140 ms 的行走结束忙位，二者可重叠。100 Hz 指令采样及异步传输另计。行走中[原生 MOVE_ARM 忙拒](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/testbed/plant34.cpp#L822-L844)仍生效。只改 Python 等待不能获得并行操作。
3. [move_pkt](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/common34.py#L75-L96)、[公共校验](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/src/rua/harness/receipts.py#L26-L49)、原生执行端 pkt.r0 与[轨迹生成](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r34/testbed/solver34.cpp#L85-L130) 已有绕世界 Z 的增量偏航。默认 G1 取零。[事件核对](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/research/r35b/payload.py#L7-L19) 没有比较偏航，需补看同一指令的目标四元数、驱动与实测 TCP。尚不能推论任意 6D、机身俯仰、阻抗或并行操作已经打通。

**主线保留**　先验冻结技能下的决策净增益，再做新能力实验。后者以后要独立比较控制器版本和 Harness 策略，避免把底层改动计成上层收益。
