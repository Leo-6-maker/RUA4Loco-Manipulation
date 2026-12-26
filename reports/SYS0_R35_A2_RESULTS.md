# A2-CF 主审结果 · 恢复选择、余时与验收

2026-12-26 · [原分配](audit_r35/A2_CF_MATRIX.json) · [11 项主动恢复](audit_r35/A2CF_MILESTONES.csv) · [复算与 CPU 反例](audit_r35/A2CF_RECOUNT.md) · [agy 计划](../docs/plans/R35A_T1_REVIEWED.md) · [Codex 计划](../docs/plans/R35B_CONTACT.md)

**限定通过。** 在已测 4 个域内状态，保持同一套技能和底层控制，仅改变首次 B 桌恢复选择，ARM 在 13 号得到一次额外物理达标，在 04 号得到一次额外按时可信声明。域外 3 状态的 BASE 均未交付。保留这组有范围的对照，修订阶段、时长和阈值解释。v4 终验仍需原机补核。暂不合并实现、不改策略阈值。A2-CF 25 格已结项，不得补跑。

## 一　证据范围

- [原任务书](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/392da45538abbc7e774edee811c72c4bce4ddf54/docs/plans/R35A_COUNTERFACTUAL.md)与执行矩阵逐字节相同，SHA-256 为 `6d3dd17d15e66d0236afb7ed8874b1be16b3a432dc0fa1918609d691cdf4f3ac`。[执行版](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/9a62f7bdcce3af094e9732d29c0e3e32ddbe57dd) `9a62f7bdcce3af094e9732d29c0e3e32ddbe57dd` 至 [结果版](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/reports/r35a/a2_cf/A2_CF_REPORT.md) `ade9330dd27391d9af9612379387613add78d67a` 只新增 7 份报告材料。相对筛查版本合计 19 个文件，均在 A 区。[执行 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51933540603) 和 [结果 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51935136592) 均为 919 通过、14 跳过，R34 404 条、E001 90 例。本机 926 通过、7 跳过为执行者口径。
- 主审在独立临时目录运行原 `verify_a2_cf.py --require-results`，核对 17 个锁定文件与 6 项结果摘要。另从[逐格账本](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/reports/r35a/a2_cf/episodes_a2_cf.csv)复算全部状态和首选动作、有效目标、机身系偏移、时钟、声明记录、路程和胜负。25 格对应 7 个状态，去重后有 7 个 HOLD、4 个 ARM、7 个 BASE。7 个自然分支用于核对，不增加独立样本。
- 从[原机导出的摘要](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/reports/r35a/a2_cf/prelaunch_homologous_audit.json)重建 14/14 个新旧聚合承诺，11 块中只改变 plant_exec_and_disturbances。原 RELEASE 的唯一 ID 计数多一与[采样位置](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2/plant35a_a2.cpp#L841-L898)一致。25/25 行的前缀、FSM 与回推的命令前聚合摘要相符，4 组自然 ARM 的完整状态摘要相同，3 组自然拒绝对照只包括分叉后共同 120 步。脚本显示本批均无 4199 或 4200 起新增主动命令。筛查中 5 个落地案例的导出支撑码均为 2。
- **独立性限制**　主审环境无法读取原机 WSL 的二进制轨迹。未重算每个隐态块原始字节、未重积分。零补跑、实际持锁、原机 275 块逐字节核验和保护记录仍依赖原机证据。原[同态检查](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2_cf/run_a2_cf.py#L441-L511)覆盖状态、FSM 和块摘要，未完整逐条证明前缀命令、观测、事件与代次的一致性。used_ids 的大小不代表集合内容相同。必须用旧档补核，缺失写明。

## 二　分开回答两个科学问题

**域外 01、07、22。** 余时 13.39–14.15 s，BASE 的 42 s 物理与可信交付均为 0/3，三例仍为双垫、无支撑。22 还触发二次重定位。相对长 HOLD 共多走 1.286234 m。原 H1 拒绝后的短观察均没有 42 s 窗，记 NA。结果与这三次拒绝可以避免无产出的尝试一致。不能推断 15.5 s 是物理下界或测试区间之外的最优规则。

**域内 03、04、13、21。** 单次替换首选，后续仍走冻结 H1，四个 ARM 均无底盘补步。下表为从分叉到连续 100 帧首次达标窗末端和有效声明的耗时，单位为秒。空项表示没有观察到相应事件。

| 状态 | 余时 | ARM 达标 / 声明 | BASE 达标 / 声明 | ARM 较早闭爪 | 可区分的终点 |
|---|---:|---|---|---:|---|
| 03 | 15.34 | 10.050 / 12.19 | 12.160 / 14.30 | 1.83 | 两项均平 |
| 04 | 15.32 | 12.122 / 14.22 | 14.580 / — | 1.66 | ARM 赢按时声明 |
| 13 | 13.83 | 12.240 / — | — / — | 0.64 | ARM 赢物理交付 |
| 21 | 13.22 | 9.080 / 11.23 | 11.078 / 13.20 | 1.94 | 两项均平，BASE 只余 20 ms |

- 42 s 物理达标 4/4 对 3/4，v4 可信交付 3/4 对 2/4。两项都是 1 胜、3 平、0 负、0 不可判。唯一未声明的自然放行 13 没被 BASE 救回。每项只有一对不一致，无法建立总体严格优势。4 个域内的相对 RL 相位为 2、3、2、2，3 个域外为 0、0、1。状态间还混有几何与故障历史差异。
- 3 个共同物理成功状态的 ARM 提前 2.110、2.458、1.998 s。在闭爪事件之前已分别快 1.83、1.66、1.94 s，合计 5.43 / 6.566 = 82.7%。这是时段分解，不能把全部差值因果归给某个导航模块。2 个共同声明成功状态提前 2.11、1.97 s。
- 四个域内状态由任务原点至截止的底盘总路程为 ARM 5.810306 m、BASE 6.634800 m，差 0.824494 m，按 BASE 合计节省 **12.43%**。仅分叉后原始里程为 0.028617 / 0.853111 m，BASE 约为 ARM 的 29.81 倍。分别扣同态长 HOLD 漂移后增量为 0.017537 / 0.842031 m，只有这个口径得到 48.01 倍。不得解释成全程节省 48 倍。
- 7 个长 HOLD 的物体几乎不动，TCP 最大位移却有 52.69–53.68 mm，末帧世界 z 相对分叉下降 50.08–51.41 mm。物体由桌面支撑，不能据此论证持物保高。

## 三　需要更正的结论

1. **未声明是右删失。** 去重后 5 个实际声明的分支，首次合格窗至声明为 2.098、2.122、2.140、2.140、2.150 s，中位 2.140 s。04 BASE 和 13 ARM 从放稳到截止分别剩 0.740、1.590 s，未测得最终声明延迟。二者都停在 RETRACT。13 ARM 的 13.680 s 只对应[高度和位置条件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2_cf/scoring_a2_cf.py#L667-L702)首次满足，14.060 s 为首次满足静稳阈值的单帧。[真实状态机](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2/policy_a2.py#L925-L957)需先退出 RETRACT，再等待至少 35 拍。不能认定只差这 35 拍。13 BASE 未开爪且 still_grasped_at_42s 为假，不能据此认定已掉落或仍悬空。
2. **旧动作延续**共有 7/25 格，去掉 13 原 H1 的重复后是 6/11 个主动组合。未按时可信交付者 6/6 有标记，成功者 0/5 有标记。[标记条件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2/plant35a_a2.cpp#L1008-L1019)指旧参考仍在有效时段。不能据此推定违规新发、实际运动速度或失败原因。44 s 尾窗禁止新任务动作，不能当作延长任务预算。
3. **导出缺陷。** [逐格循环](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2_cf/run_a2_cf.py#L688-L841)用末格的 res 写 wall_s，25 格均为 26.276 s。80 条决策摘要都填终态阶段，request_id 与 epoch 均为空，sim_step 由 tick 推出。这些记录不能充当实际收端日志。时间分析只取仿真步。按[评分器比较逻辑](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2_cf/scoring_a2_cf.py#L844-L867)，v4_vs_v3_diff 未比较 at42。3 个自然短拒绝的 v3 和 v2 均为 False，v4 为 NA。所谓 v3 一致仅限所比较的终验及虚假声明字段。
4. **验证器与评分器。** 主审在临时副本只改 01 BASE 配对汇总和对应哈希，原逐格文件未改，[原验证器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2_cf/verify_a2_cf.py#L267-L303)仍报告 1/3。另用合成轨迹复现错代、错误仿真时间、缺前缀、缺抬升帧、4199 接收但首次可能使用越界等问题。[复现代码](audit_r35/A2CF_RECOUNT.md)保留阳性、4200 拒绝和晚发失稳对照。尚未发现这些困难在本批真实发生并翻转胜负。正式验收前须从原件另行核对。

## 四　T1 纸面方案裁决

[原设计](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/reports/r35a/a2_cf/T1_PAPER_DESIGN.md)需要修订。按[冻结候选](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r35a/a2_candidates.json#L1188-L1214)及[第 31 行记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/reports/r35a/a2_screen/a2_prefix_screen.csv#L32)，A2C_31 的 y 为 **0.96 m**，非 0.86 m。原点 5805，分叉 2959，实际 T2_out，机身 dy 为 +167.416 mm，距 3001 拍还差 42 拍。原方案三档名义增程只有 0.10、0.16、0.22 m。沿用 0.24 m/s 粗算约为 3001、3026、3051 拍，真实速度、停靠与接触都会改变结果。

[桌面几何](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ade9330dd27391d9af9612379387613add78d67a/research/r34/scenes/scene_two_station.xml#L260)为 x∈[0.39,0.75]、y∈[0.68,1.26] m。策略容差框更宽。负 y 扰动不能保证不掉落。按 origin_drive=2300+shift 与每四个 drive 的推理条件，任务相对相位 q=(phase−shift) mod 4。原拟弱、强两档的 q=0/1/2/3 分别为 3/3/1/1 和 1/1/3/3，仍不平衡。改用[四个条件块完整交叉](audit_r35/T1_S2_MATRIX.json)。

**已有时序提供了可检验的预测。** 固定旧轨迹，观察分叉后 10.80–11.99 s，四个 ARM 中只有 03、21 的首次合格窗已出现，11.23 s 起只有 21 已声明。BASE 仅 21 从 11.08 s 起出现首次窗，均无声明。首窗出现不能代替逐截点重评分。这是旧轨迹的时间敏感性，不是新 T1 成功率。只有真实域内 T1 能检验这段放行是否足够。检验过早拒绝还要看 10.8 s 以下域内的恢复反事实。域外仍对应 15.5 s 规则。

[B3 和 G3](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/392da45538abbc7e774edee811c72c4bce4ddf54/reports/SYS0_R35_B_RESULTS.md)没有改变这 7 个状态。Codex 负责把时序追到接触与结果，agy 负责选择、预算与同状态恢复。两者在共同终点上比较，暂不拼接成功率。
