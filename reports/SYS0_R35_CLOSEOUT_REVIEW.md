# R35 末轮审计与启动裁决

2026-12-26 · [实验入口](../NEXT.md) · [agy 任务书](../docs/plans/R35A_CLOSEOUT.md) · [Codex 任务书](../docs/plans/R35B_CLOSEOUT.md) · [R36 联合对照](../docs/plans/R36_JOINT.md)

**裁决**　接收 A0/A1、T1-S2 和 B4.1/B4.2 的限定结论。仅在原机隔离 MuJoCo 中放行 [A3 条件许可](audit_r35/A3_APPROVAL.json)和 [B4.3 固定版本许可](audit_r35/B4_APPROVAL.json)。最多 8 + 12 格，分别单次，零补跑。可并行开始 R36 的离线方法与对照设计。两分支继续独立，main 的运行基线仍为 R34。旧许可均已用完。

## 审核对象与复算边界

| 版本 | 执行与结果 | GitHub Actions |
|---|---|---|
| A | [7d81b20d](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/7d81b20d3c0bcfbe1c373b44d685e769b88c0e90) → [b51db13c](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/b51db13c5cb7a3ead4ec42137d5cb2811cf00643)，结果只新增 7 份筛查材料 | [执行通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941880239) · [结果通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51942884006) |
| B | [2c52ee9c](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/2c52ee9cc497a9d0621127186257e615303c8f1a) → [e7181168](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/e7181168e63d6c7fb11ddb7f6ba794f19504b99d)，交接只新增或更新 4 份材料 | [执行通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941572590) · [交接通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941774058) |

相对各自上轮结果 ade9330d、267bfecf，A 的 29 项与 B 的 55 项变更均在各自研究、测试及报告目录。主审从 GitHub 固定提交读取协议、实现与公开投影，另在隔离目录运行 A 的两项标准库校验器、独立计数及 CPU 反例。B 逐项复核 54 份封存材料、60 个源依赖及配置和许可绑定。本轮没有读取 WSL 全部原始轨迹或重新求解动力学。实际持锁、物理原件、隐态逐字节相同、资产实体和零补跑仍需依赖原机封存及启动时复查。

## A　两个时间问题必须分开

[旧档与截点](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b51db13c5cb7a3ead4ec42137d5cb2811cf00643/reports/r35a/a2_audit/A0_A1_REPORT.md)的 25 行 v4 与 v5 主结论没有翻转。80 条决策按时钟复核，历史缺失的逐拍实际可见观测和提议仍缺。4 个自然 ARM 全长配对、3 个拒绝共同 120 步只支持各自覆盖区间。13 BASE 已获桌面支撑且误差 0.855 mm，两指仍接触，未开爪。13 ARM 和 04 BASE 已放稳但尚在撤臂，声明时间删失。

对 11 条主动轨迹的 1,320 个截点复计，物理与主动链同时满足 332 次。03 ARM 和 21 ARM 各 120 次，21 BASE 从第 1108 拍起另有 92 次。可信声明只有 21 ARM 自 1123 拍起的 77 次。03 BASE 在扩展时域第 1216 拍首次合格，1232–1253 拍再次失格。截点不可当作独立样本。原 7 状态结论保持。

[16 条前缀](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b51db13c5cb7a3ead4ec42137d5cb2811cf00643/reports/r35a/t1_s2/T1_S2_REPORT.md)与[主审矩阵](audit_r35/T1_S2_MATRIX.json)的设计副本逐字相同。逐行核过 origin + 5 × tick、余时、4 个区组、触发偏移 460 步、持续 60 步与分层。14 个 T1_in、2 个早到，全部自然许可 ARM。域外与低于 10.8 s 的自然拒绝均为 0。按 rank 和区组去重选择 03、05。当前恢复执行数为 0。只检验已放行路线能否兑现，不校准门槛。

**接触新线索。** 将[扰动遥测](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b51db13c5cb7a3ead4ec42137d5cb2811cf00643/reports/r35a/t1_s2/t1_s2_disturbance_telemetry.csv)与配对表关联。8 对记录的施力前共同前缀检查通过。下表按实际施力首步计时。

| 冲量绝对值 | 重新接触 B 桌 | 再碰指垫 | D3 时平均平面误差 |
|---|---|---|---|
| 0.150 N·s | 48 ms | 84–86 ms | 99.44 mm |
| 0.186 N·s | 42 ms | 74 ms | 68.20 mm |

强扰动在 6/8 对的误差更小，反向两对同属区组 2，分别大 16.054、4.721 mm。桌面接触先于指垫，二者和撤臂运动均可能影响结果。只凭指垫再接触无法分离冲量贡献。

**须在 A3 之前修复的核验缺口。**

- [筛查运行器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b51db13c5cb7a3ead4ec42137d5cb2811cf00643/research/r35a/t1_s2/run_t1_s2.py#L507-L615)的 agent_stream 只保存舍入后的部分字段。8/8 只称记录范围内相同。旧筛查还在持锁前检查输出目录内的消费凭据。A3 必须在锁内跨目录原子消费。
- 主审对[评分函数](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b51db13c5cb7a3ead4ec42137d5cb2811cf00643/research/r35a/a2_audit/scoring_a2_v5.py#L99-L280)复现两条 CPU 反例。origin=5690，step=origin+5t，sim_time=step×0.002。先在 t=2200 以代次 1、ID 10 收到 busy，再在 t=3000 同代同 ID 获 grip，检查仍通过。另给完整任务的唯一事件 t=1200、代次 5、ID 10 的 grip，缺少起始代次锚时仍通过。按 [plant](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b51db13c5cb7a3ead4ec42137d5cb2811cf00643/research/r35a/a2/plant35a_a2.cpp#L870-L905)，busy 前已占用 ID。第二次应为 replayed。以上是验证器缺陷，未发现旧任务实际重用了 ID。
- 03 状态在 4198、4199 拍接纳 WALK 的首次可能 RL 使用相对步均为 21000。05 分别为 20992、21002。必须逐条核实际应用或取消，不能只审最后一个提议拍。

## B　实际接触与命令生命周期

[交接包](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e7181168e63d6c7fb11ddb7f6ba794f19504b99d/reports/r35b/b4/README.md)对应既往 B3 与 G3 的再次分析。24 条接触记录的声明前窗与截止窗均通过，完整验收 21/24。126 条下降提议分为 119 条实际驱动、4 条忙拒与 3 条本地撤回。21 次按容差退出，3 次因到达上限退出。438 条手臂提议中间隔 7 拍的 20 条恰为 10 次忙拒和 10 次撤回。忙位与 ID 变化仍未在真实冲突上分离。

XR +40 ms 三对的首双垫 TCP 目标误差均值为 R0 4.959、R1 1.549 mm。按[首次分化时刻](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e7181168e63d6c7fb11ddb7f6ba794f19504b99d/reports/r35b/b4/clocks/early.csv)复计，TCP 分化分别早于两侧较早的竞争提议 6、2236、4736 ms。仅靠该配对不能把误差变化归给仲裁。G3 F2 三条路径在第二次抓持后都记录到 [20537,21521) 的双垫、无支撑、物体高度至少 0.580 m，共 984 步。支持该工况的真实仿真重抓。

[执行源码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c52ee9cc497a9d0621127186257e615303c8f1a/research/r35b/b4/execute.py)要求新的 origin/main 许可，绑定旧设计、配置、共同基线字段及规范 review 摘要。原设计保留历史未授权标记。只承认本次单独的 B4_APPROVAL.json。处理发生在 XR 回调的等待点，可能同时改变下一拍是否可见。只有实收双达标且已记录前缀可比的配对支持局部解释。其余仍保留在全分配表。

## 研究结论与下一关

[已审计的 R34](SYS0_R34_AUDIT.md)证明冻结控制器的仿真接触搬运，带噪严格物理达标为强规则 30/36、H1 25/36。按时间拒绝或实际发起 B 桌重抓定义决策机会，H1 这 11 个缺证任务中只有 5 个直接进入该选择。若前缀、其他动作及外界时序固定，全部挽回且没有新损失也只能追平旧强规则。这个描述只适用于该批历史记录。R36 将干预前移至放手和执行有效性，按全任务分配检验物理净收益。局部恢复、验收改善和真实机器人泛化分别报告。
