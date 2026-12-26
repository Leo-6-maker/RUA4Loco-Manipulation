# R35-B 主审复核与单次仿真裁决

2026-12-26 · [Codex 物理实验任务书](../docs/plans/R35B_PHYSICS.md) · [上轮反例](audit_r35/FOLLOWUP_PROBES.md) · [B3 单次许可](audit_r35/B3_APPROVAL.json) · [G3 单次许可](audit_r35/G3_APPROVAL.json)

**通过 B1.3 的本轮准入复核。分别批准 B3.1 的 24 格和 G3 的 12 格，仅限隔离 MuJoCo。** 发布时新结果为 0/24 和 0/12。建议先检验 B3 的决策结果，再检验 G3 的通路保真。两项各用一次许可，均不补跑。一项没有达到科学目标仍可执行另一项。共同安全或证据边界破坏时两项暂停。保留分支隔离，主线未合并实现。

## 科学判断

在固定 Go2-X5、G1 技能和 H1 策略后，Harness 如何处理“决策时可发，实际写入时已有上一动作在执行”的状态变化？历史两条 +40 ms 轨迹中，物体已放稳而任务返回 unknown。现有证据支持把可信交付和物理交付分开测。即使 B3 恢复可信验收，也必须单列物理终点的变化。G3 用相同 H1 比较平台路径，不能证明新决策优于原决策。恢复或停止的选择仍由 A 路线独立检验。[并行 A2 筛查](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/reports/r35a/a2_screen/A2_SCREEN_REPORT.md)新增的五个报告文件不改变 G3 输入。公开表有 36 个前缀，入选 7/12，余时 10.8 至不足 12 s 的两层均空。该观察没有恢复结局，不能据此调整 D3 或认定 10.8 s 正确，A2 后续另审。

### 新的历史对照

我将 [全部指令](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/77c858882ae4365ac9b96edc653d2de1676a2785/reports/r35b/b1/timing/all_commands.csv) 以 run_id 和 cid 对齐[独立时钟表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/77c858882ae4365ac9b96edc653d2de1676a2785/reports/r35b/b1/history/clocks.csv)的 run_id 和 request_id。1,132 个键唯一，接收物理步和结果一致。筛选 op=1 的 270 条手臂指令，266 条 submit、4 条 busy。单独取 delay_ms=40 的两条 F1 轨迹，共 39 条手臂指令，Direct 为 1 busy、17 submit，XR 为 3 busy、18 submit。

**四次冲突都发生在上一条 ARM 被接收的同一拍提出下一条 ARM 的情形。** 提议帧显示空闲，最新反馈转忙且活动 ID 切换到上一条 ARM。相同 tick 不能证明同一拍内的先后次序。历史最新反馈来自事后按发送时刻对齐，旧档无法还原新写锁内的精确可见性。

| 通路及指令 ID | 提议拍 | 最新反馈拍 | 接收拍 | 活动 ID 变化 |
|---|---:|---:|---:|---|
| Direct 1008 | 486 | 492 | 493 | 1006 → 1007 |
| XR 1008 | 490 | 495 | 496 | 1006 → 1007 |
| XR 1013 | 645 | 650 | 651 | 1010 → 1012 |
| XR 1086 | 1685 | 1690 | 1691 | 1084 → 1085 |

对每个时长 x，只考察两通路共用、x ≥ c 即标记的一维规则。为了覆盖全部四次 busy，c 最大只能取四条 busy 的最小 x。再降低 c 只能增加或保持误标数。下面是同一数据上事后选取的最有利结果。[逐指令数据及判定](audit_r35/B3_age_controls.csv)可直接复核。

| 规则 | 阈值 ms | 标出 busy | 误标 submit | Direct 误标 | XR 误标 |
|---|---:|---:|---:|---:|---:|
| 提议所用反馈至发送的墙钟时长 proposal_wall_ms | 53.510196 | 4/4 | 17/35 | 0/17 | 17/18 |
| 最新反馈至发送的墙钟时长 latest_wall_ms | 3.318404 | 4/4 | 20/35 | 6/17 | 14/18 |
| 两帧仿真时间差 proposal_latest_sim_ms | 50 | 4/4 | 29/35 | 11/17 | 18/18 |
| 决策至发送时长 decision_send_ms | 50.831941 | 4/4 | 25/35 | 7/17 | 18/18 |
| 最新反馈忙 latest_busy=1 | — | 4/4 | 0/35 | 0/17 | 0/18 |
| 活动 ID 变化 proposal_active ≠ latest_active | — | 4/4 | 0/35 | 0/17 | 0/18 |
| 提议反馈忙 proposal_busy=1 | — | 0/4 | 0/35 | 0/17 | 0/18 |

**推论限于这两次运行。** 时长和状态变化提供了不同信息。前两种状态变化指标在历史上完全重合，不能拆出各自的作用。39 条命令共享两条轨迹，不能当作 39 次独立任务。阈值不写入控制器。下轮固定第一条时长规则，在新 R0 样本上与状态指标做只读对照，见任务书。

## 独立核对范围

| 复核对象 | 本轮证据 | 结论边界 |
|---|---|---|
| [共同分叉点](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/77c858882ae4365ac9b96edc653d2de1676a2785) | 核对有效策略与实际帧重放、终态归属、4200 只读终验、逐写授权和撤权检查，以及公开红绿记录 | 同意作为共同实现。执行清单的 b13 字段依约指向 e1aaff4f，分叉提交为 77c85888 |
| [历史投影](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/77c858882ae4365ac9b96edc653d2de1676a2785/reports/r35b/b13/policy.json) | 15 个 ID 对应旧账本与证据文件，复算汇总 48,411 帧、47,399 次决策、1,132 条非空提议，公布摘要一致且无首差 | 本轮核验公开投影，未重放原机二进制。历史完整验收仍为 8/10，公共 6/8 |
| [B3.1](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b122587c5c5f9b92cd8b8b24df2767556345be03/reports/r35b/async31/REPORT.md) | 46/46 项锁定依赖，18/18 项证据。原矩阵 24 个唯一格、12 个相邻对。四层各 3 对，两种顺序各 6 对 | 执行提交与报告提交分离，尚无新闭环收益数据 |
| [G3](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4e14ead23efc8da2c536c1c7d7aa564683cef90c/reports/r35b/g3/REPORT.md) | 46/46 项锁定依赖，22/22 项证据。12 格、12 对、每对 7 流。[A 固定输入](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/86633723fa9094428cf144719dab541d23bc6d63/reports/r35a/g3_v2_1)四项逐字节与 fcc0a317 一致，126 条事件，三段长度 15,685、120、6,274 | 只确认输入及映射，跨路线物理保真待测 |
| 单次许可 | 两个固定执行版本的 CPU 预检、候审输入和 check_decision 均通过。逐项改变阶段、版本、仿真范围、格数、重跑数、候审摘要，两边分别拒绝 6/6 | 执行 SHA、配置、矩阵及完整规范化候审摘要分别锁定。两份许可不可互换。原机仍须验资产、缓存、独占锁和隔离 |

从 Linux CI 日志核对[共同基线](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51923996294) 1,154 项通过，[B3 执行](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924694221)与[报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924958470)各 1,214 项通过，[G3 执行](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924281280)与[报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924829506)各 1,245 项通过，均 8 项跳过。两份报告提交只增报告区内容。主审在 Windows 对所选专项测试另跑，B3 为 47 通过、13 失败，G3 为 89 通过、2 失败。失败涉及 Unix 套接字与文件链接支持或权限。此环境无 WSL 访问权，未独立复现原机 XR 回环、控制资产、启动隔离及物理轨迹。

## 三项裁决与解释限制

1. **批准异步两组共同使用 100 ms 反馈停更保护。** 保留 25 ms 采集年龄门，G3 同步维持原配置。历史 356 条异步非空指令的 latest_wall_ms 最大为 16.547917 ms，四条冲突最大仅 5.340691 ms。该量在发送时测量，和新门检查时刻有差异。停更保护单列触发，不能据此宣称 100 ms 最优或将其归功于仲裁。
2. **批准分项、单次、固定执行版本的仿真。** 只认本次发布的两份 JSON 和各自原始执行条件。任何消费后中断均保留失败和缺格。无真机、安装版 ROS、控制器改动、新策略混用、训练或追加试验授权。
3. **接受同一对内的冲突与替代证据要求。** 同时保留注册终点、机制见证、可评价配对差异三种结果。R1 的 arm_busy 与 selection_unobserved 两类撤回分别统计，二者均可能被[替代判据](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4ef62d7796009e6baebe7f2bdf54695caa9e4792/research/r35b/async31/judge.py#L236-L265)接受。只观察到后一类时，只能支持组合仲裁的表现。

我用[原合成夹具](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4ef62d7796009e6baebe7f2bdf54695caa9e4792/tests/r35b/test_async31_execute.py)验证了[聚合逻辑](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4ef62d7796009e6baebe7f2bdf54695caa9e4792/research/r35b/async31/execute.py#L111-L238)的解释边界。保留两通路 +40 ms 的 repeat=2 配对，另四个 +40 ms R0 行改为 validated=false、credible_on_time_claim=null、unresolved=1、full_acceptance=false、status=unknown。此时 endpoints_met 和 mechanism_supported 仍都能为真。该合成例测试聚合函数，不代表真实执行已经缺证。两项布尔值可证明的范围受限于 R1 目标及各通路至少一对见证，不能据此声称全部基线可比或平均改善。主审要求同时报告可评价分母和未知方向，保持锁定执行器和预登记终点不变。
