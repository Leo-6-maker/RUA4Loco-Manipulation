# R35-B 结果复审 · 写前仲裁改善了什么

2026-12-26 · [原判据](../docs/plans/R35B_PHYSICS.md) · [独立复算](audit_r35/B_RESULTS_RECOUNT.md) · [Codex 下一步](../docs/plans/R35B_TIMING.md) · [分工](../NEXT.md)

**G3 通过同步通路验收。B3.1 通过预登记数值终点，机制证据限定在 XR +40 ms。** 原跨通路判据维持 `mechanism_supported=false`。在 F1、真值、同一设定下，R1 使已交付的任务获得完整执行证据，尚未观察到物理交付或按时可信声明的增加。两次单批许可均已消费。接收报告与公开证据，保留原始分支，不把 R1 设为默认调度器。main 的运行基线仍是 R34。

## 1　审计证据

| 项目 | 执行 SHA | 结果 SHA 和报告 | CI 日志 |
|---|---|---|---|
| B3.1 | `4ef62d7796009e6baebe7f2bdf54695caa9e4792` | [267bfecf630bbee1e6d2a045ba163d82a5bf3aad](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/reports/r35b/physics_b3/REPORT.md) | [1214 通过、8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51932118195) |
| G3 | `30a1d361a78316cd8d42584099dde242271fa202` | [f4f7237a238a7fd54d9a99a630b29cca3beb33fe](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f4f7237a238a7fd54d9a99a630b29cca3beb33fe/reports/r35b/physics_g3/REPORT.md) | [1245 通过、8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51932864485) |

**主审独立核对**　两条线从执行版本到结果各前进两个提交，差异限于报告目录。核对原许可、矩阵、配置与提交，运行两份公开投影复算，另按事件、分配和摘要独立计算下表。两条 CI 均保留 R34 的 404 条和 E001 的 90 例。A 的 [G3 数据](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/86633723fa9094428cf144719dab541d23bc6d63/reports/r35a/g3_v2_1/judge.json)固定在 `86633723fa9094428cf144719dab541d23bc6d63`。并行 [A2-CF](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/9a62f7bdcce3af094e9732d29c0e3e32ddbe57dd/research/r35a/a2_cf/PROTOCOL_A2_CF.md) 仍为 7 状态、最多 25 格，本次不对恢复收益作新判断。

**证据限度**　公开记录支持 36 个有冷启动标记的已检验分配格，无缺格、无保护终止。零补跑、原机全部留档和原始轨迹二次复算来自执行者报告。主审环境不能访问原机 WSL 封存，未逐帧重评、重积分或新启仿真。以下物理量均来自公开投影或由其复算。

## 2　B3.1 的配对结论

| F1 每层 3 对 | 物理交付 R0 → R1 | 按时可信声明 | 完整验收 | 收端 busy | R1 竞争撤回 / 严格替代 |
|---|---|---|---|---|---|
| Direct 0 ms | 3 → 3 | 3 → 3 | 3 → 3 | 0 → 0 | 0 / 0 |
| Direct +40 ms | 3 → 3 | 3 → 3 | 3 → 3 | 0 → 0 | 0 / 0 |
| XR 0 ms | 3 → 3 | 3 → 3 | 3 → 3 | 0 → 0 | 0 / 0 |
| XR +40 ms | 3 → 3 | 3 → 3 | 0 → 3 | 10 → 0 | 10 / 8 |

- [配对账本](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/reports/r35b/physics_b3/pairs.csv)中全流程 3 胜、9 平、0 负、0 不可判，等权 9/12 → 12/12，增加 25 个百分点。物理与声明各 12 平。两种 +40 ms 的 R1 各项合计 6/6，0 ms 无新增失败，故 `endpoints_met=true`。Direct +40 ms 没有基线冲突，原规则要求的第二条通路缺见证。固定 seed 0 下仅三对不一致，即便假设配对独立、方向可交换，双侧精确符号检验也只有 2/8 = 0.25。只作量级说明，不能把 115 条指令当 115 次独立试验。
- [2143 条事件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/reports/r35b/physics_b3/events.jsonl)有 441 条 drive、1681 条 inferred、10 条明确拒绝、11 条本地撤回。额外一条来自 Direct +40 ms R0 站姿门。XR +40 ms 的 R0 按重复次序拒绝 4、4、2 次，R1 撤回 2、5、3 次。10 次撤回均未发出、回滚后重决策。8 次同阶段同持有者同代次的新动作有 drive，另两次转入 DESCEND_PLACE 和 CLOSE_GRIP。重新决策耗 6–7 拍，8 次严格替代的新提议距原提议 45–128 拍。
- 三对首次 ARM 投票分歧的 R0 / R1 拍号分别为 439 / 1609、540 / 498、489 / 592。首对甚至分属 DESCEND_GRASP 和 PRE_PLACE。三对均有[同对见证](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/reports/r35b/physics_b3/witnesses.json)，并未逐条配对挽救 10 个相同动作。R1 未发送提议的实际收端结局未知。
- [原判据](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r35b/async31/judge.py#L482-L530)把无收端拒绝和有效回执写进完整验收条件。冲突和验收是相关终点。三次 R0 最终 unknown 有明确 busy，属于可判的完整验收失败，不含未决指令。不能把消除拒绝和验收改善累计成两份独立的物理收益。

### 结算时钟

[公共 API](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/src/rua/harness/mobile.py#L310-L344) 在流结束时先保留待结算状态。[驱动](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r35b/driver13.py#L91-L104)在 finish 前记录 online，随后核对最终任务和持久化终态。B3 的 24 格与 G3 的 8 个公共格，32/32 的 online 均为 unknown / eof_pending_evidence。结算后 B3 有 21 个 verified、3 个 unknown，G3 有 4 个 verified、4 个 refused。研究直连无公共结算。

按时声明按 H1 的仿真拍和声明前物理窗判断。XR +40 ms 的声明时间分别增加 0.98、0.97、0.41 s，均值 0.787 s。首个双垫悬空抬升分别晚 0.470、0.542、0.470 s，均值 0.494 s。首对 R1 闭爪在第 637 拍，首次撤回在第 1609 拍。不能把所有延迟归给撤回或计算开销。公开数据也不足以证明上层调用方在 42 s 内已取得最终 verified。

## 3　事件级新发现，均为事后分析

### 第 7 拍恰好重叠

[29 行时序表](audit_r35/B3_ARM_TRANSITIONS.csv)覆盖两类不同证据。24 个回合有 438 个 ARM 提议，按回合连接出 414 个相邻 ARM 对。20 对间隔恰为 7 拍，全部对应 10 次 R0 busy 或 10 次 R1 arm_busy 撤回。其余 394 对均没有这两类事件。20 对共同满足以下顺序。

1. 上一条 ARM 于拍 t 提议，在 t+7 收到并有同物理步 drive。反馈在该拍收包前生成，携带旧 ID 和空闲位。新 ARM 使用了这一帧。
2. 前条收端时间戳实际早于这帧在上游的到达时间 0.044–0.182 ms。首见前条被选用在 t+8。新提议写前可见的反馈均已显示忙。
3. [H1](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r34/policies34.py#L335-L344)的最短再提议间隔为 7 拍。[仿真端](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r34/testbed/plant34.cpp#L661-L716)先发反馈，再[收包和求解](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r34/testbed/plant34.cpp#L822-L867)。这个顺序能解释同拍旧观察。7 拍是 70 ms 仿真时间，不能等同于额外注入的 40 ms 墙钟延迟。

**反例**　在存在后继 ARM 的相邻对中，前条 submit 于 +7 拍接收共 23 次。另 3 次下一条 ARM 分别隔 52、52、118 拍，没有上述冲突。是否恰好再提议是关键。7 拍关系来自这一批数据，尚无跨任务的充分或必要条件证明。

### 忙位、活动 ID、历史锁存

| +40 ms R0 实发 ARM | 命中 / 10 次拒绝 | 标记 / 105 条接纳 | 性质 |
|---|---:|---:|---|
| 墙钟 ≥53.510196 ms | 6 | 53 | 预先指定 |
| 写前忙位 | 10 | 0 | 预先指定 |
| 活动 ID 改变 | 10 | 0 | 预先指定 |
| 完整 R1 在原 R0 前缀上的影子票 | 10 | 9 | 追加诊断 |

[原始逐条分析](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/reports/r35b/physics_b3/R0_arm.csv)的两项状态规则在 115 条上完全重合，扩大到所有 438 个 ARM 提议仍重合。撤回项不进入收端准确性分母。[完整 R1](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/src/rua/backends/admission.py#L96-L104)还检查同代次前一 ARM 是否[曾在合格反馈中被选用](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/src/rua/backends/admission.py#L22-L35)。新增 9 条 selection_unobserved 各有 drive，前一 ARM 均被明确拒绝，按 XR 重复为 3、4、2。拒绝信息来自事后账本，不能假定在线当时可知。9 条都在路径分歧之后，不能算作 R1 实跑误拦。R1 实跑该理由触发 0 次，独立收益尚未检验。

### 夹爪与机械臂有不同的准入语义

[24 次闭爪](audit_r35/B3_CLOSE.csv)中，XR +40 ms 的 R0 第 2、3 次运行出现相同事件链。最后一条下降 ARM 1010 在 585 拍提议、592 拍接收并首次驱动。闭爪 1011 在 593 拍提议、598 拍写前检查，两帧均显示 1010 忙，599 拍收到夹爪命令。两条指令的接收只隔 70 ms，其余 22 次间隔 470–530 ms。两例均按时交付。

[下降阶段](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r34/policies34.py#L609-L624)允许最多 6 次迭代，计数在提议时递增，进入 CLOSE_GRIP 后直接提议闭爪。[GRIP](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/267bfecf630bbee1e6d2a045ba163d82a5bf3aad/research/r34/testbed/plant34.cpp#L772-L780)与 MOVE_ARM 的收端语义不同。两次闭爪均为 inferred，两种调度票均放行。公开证据能确认忙时提出和准入，不能确认双指接触时仍在运动、存在碰撞或应当禁止并行。下一步要查拒绝是否耗尽下降迭代，以及接触时剩余的物理误差。

## 4　G3 的同步保真

[12 格](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f4f7237a238a7fd54d9a99a630b29cca3beb33fe/reports/r35b/physics_g3/episodes.csv)分配目标 12/12，公共 8/8，双窗口交付 6/6，触地拒绝 3/3，时间拒绝 3/3。两类拒绝的 42 s 物理窗均记 NA。[1077 条动作](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f4f7237a238a7fd54d9a99a630b29cca3beb33fe/reports/r35b/physics_g3/events.jsonl)有 276 条 drive、801 条 inferred。

- [12 对 × 7 流](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f4f7237a238a7fd54d9a99a630b29cca3beb33fe/reports/r35b/physics_g3/pairs.csv)规范化摘要相同 84/84，报告最大差为 0。未经掩码逐字节相同 24/84，仅 policy.bin 和 markers.csv。按 A 的原字符串重建 126 条 F7 事件摘要，三路相同，公共事件中的拍、物理步、类型、ID、代次逐行一致。[三段](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f4f7237a238a7fd54d9a99a630b29cca3beb33fe/reports/r35b/physics_g3/segments.csv)与 A 的 [原承诺](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/86633723fa9094428cf144719dab541d23bc6d63/reports/r35a/g3_v2_1/trace_hashes.csv)匹配 9/9。三路重复的是同一参考工况。
- F1 / F2 分别于 21.45 / 35.57 s 声明。F2 的公开 lift_step=10026 早于 2409 拍重抓决定。可核对 19890 步再次闭爪、20100 与 20740 步提臂、22245 步放手、撤臂和最终双窗。欲证明重抓后再次悬空，需要另提取这段的同帧物体与接触证据。此项补证不更改原注册结果。
- F8 在 11110 步取消行走，11212 步首次触地，11535 步交权。646 ms 是触地至交权间隔，首个取消已提前 204 ms。F7 的时间拒绝只支持原 H1 规则和通路一致。F8 / F7 交权后只观察 120 步即 0.24 s，TCP 最大位移 38.33 / 41.06 mm。不能推导长期静止、持物保高或普遍不可恢复。

**下一步优先把反馈时序连到抓取接触与任务结果。** 先从原始轨迹验证跨动作时序及 F2 再次抓起，再检验改变一条 ARM 的收包相位是否改变抓取质量。独立记录控制生效、物理结果、声明、结算。执行范围见[任务书](../docs/plans/R35B_TIMING.md)。
