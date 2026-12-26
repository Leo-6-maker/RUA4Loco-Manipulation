# R35 收尾裁决与 R36 双路线独立复核

2026-12-26 · [分工](../NEXT.md) · [复核脚本和限制](audit_r36/G0_PROBES.md) · [机器可读裁决](audit_r36/G1_GATE.json) · [原五臂设计](../docs/plans/R36_JOINT.md)

**R35 两批结束，零补跑。R36 允许立即联合做离线实验，物理启动数为 0。** 目前有证据支持特定仿真任务可完成、恢复路径会改变耗时、写前仲裁能减少验收损失。对冻结 System0 的物理交付净增益仍待检验。

| 审核对象 | 固定结果与报告 | GitHub push CI | 裁决 |
|---|---|---|---|
| agy A3 | [18a96c3b](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/18a96c3b30bb6414b680cab144f81f42b4324f35/reports/r35a/a3/A3_REPORT.md) | [通过 51952132974](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51952132974) | 两态描述性结果接收。否决误拒推论，原件补核只读 |
| Codex B4.3 | [66535bf8](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/66535bf893020c097ef88bd358cf08e5e0f4ebc1/reports/r35b/b43/REPORT.md) | [通过 51953179081](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51953179081) | 接收相位与验收观察，独立物理效应未识别 |
| agy R36-A | [ccff4b01](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/reports/r36a/R36A_METHOD_AND_ANALYSIS.md) | [通过 51952127115](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51952127115) | 接收探索性诊断。策略与历史首差需修订 |
| Codex R36-B | [5c7bd5f6](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/reports/r36b/REPORT.md) | [通过 51953972491](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51953972491) | 接收离线执行基础。真 H2、异常证据与结算未通过联合关口 |

A3 执行版 [16bd249f](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/16bd249fe1731d9f055b414cc6d33dd229ad19da) 的 CI [通过 51950934991](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51950934991)。B4.3 执行版 [2c52ee9c](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/2c52ee9cc497a9d0621127186257e615303c8f1a) 的 CI [通过 51941572590](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941572590)。公开许可来自 [1062d79f](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/1062d79f5798dec73450c3deec13bd92ff2090ca/reports/audit_r35)。A3 用原字节、B4.3 用键排序紧凑 JSON，按各自规则重算与结果清单相符。A 的 R36 源自当时 main，B 的 R36 从 e7181168 开发，不包含后续 B4.3 封存提交。R34 的 common34.py、policies34.py 在这两条 R36 路线上与该 main 内容一致。

本轮独立核过远端提交、CI 结论、程序分支、公开逐格文件及 CPU 合成反例。没有在本次复核中重跑原机 WSL 轨迹、整机求解、XR SDK 或控制器。原始档完整性、冷启动次数与机器执行过程仍依赖原机记录。下文区分真实采集的公开投影、执行者原机复算和合成探针。

## 1　A3 回答了哪一个反事实

按[逐格表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/18a96c3b30bb6414b680cab144f81f42b4324f35/reports/r35a/a3/episodes_a3.csv)和[前缀表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/18a96c3b30bb6414b680cab144f81f42b4324f35/reports/r35a/a3/homology_and_parity_a3.csv)重计。8 格只有 2 个独立分叉状态、6 个状态动作组合。原 H1 在两态都已选择 ARM，重复臂只作一致性对照。各态的 prefix、FSM、plant 摘要组内相同。全程 FEED 与提议摘要含分叉后行为。

| 状态 | 余时 | ARM 首个合格窗完成 | BASE 首个合格窗完成 | ARM / BASE 可信按时声明 | ARM / BASE 相对 HOLD 多走 |
|---|---:|---:|---:|---|---:|
| T1S2_03 | 11.72 s | 9.306 s | 10.000 s | 是 / 否 | 3.740 / 75.305 mm |
| T1S2_05 | 11.78 s | 10.174 s | 10.838 s | 否 / 否 | 3.687 / 109.984 mm |

ARM 和 BASE 的严格末窗交付均为 2/2，HOLD 为 0/2。纯臂分别早 0.694 和 0.664 秒达标。03 的 ARM 于 11.410 秒声明，仅余 310 ms。HOLD 的物体位移记录为 0，末端仍漂移约 53 mm。交权、物体放稳、撤臂、声明和整机静止需分列。

**更正汇报中的误拒表述。** [冻结规则](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1062d79f5798dec73450c3deec13bd92ff2090ca/research/r34/policies34.py#L792-L812)在这两态取 10.8 秒，H1 均已放行。强制 BASE 也能在 11 秒内放稳，说明 15.5 秒不能当作所有几何下 BASE 的物理耗时下界。没有观察到这里的 H1 拒绝，更没有识别域外误拒。两例 BASE 也都没有按时可信声明。A2-CF 的三个域外失败仍独立保留，不能据此整体下调门槛。

**证据保留项。** [原始流核验](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/18a96c3b30bb6414b680cab144f81f42b4324f35/research/r35a/a3/scoring_a3_v6.py#L387-L454)对同步删去空拍、只反转提议参考增量、空提议保留收包三个合成样例均给 pass。[历史比较](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/18a96c3b30bb6414b680cab144f81f42b4324f35/research/r35a/a3/run_a3.py#L719-L801)部分缺件有默认一致路径，[批处理](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/18a96c3b30bb6414b680cab144f81f42b4324f35/research/r35a/a3/run_a3.py#L951-L1009)的若干前缀和计分检查延至批后。没有证据表明真实 8 格发生了这些异常。保留原始审计结论的限定范围，要求只读补证，禁止重采。

## 2　B4.3 改善的量是完整验收

核对[12 格](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/66535bf893020c097ef88bd358cf08e5e0f4ebc1/reports/r35b/b43/episodes.csv)、[配对表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/66535bf893020c097ef88bd358cf08e5e0f4ebc1/reports/r35b/b43/pairs.csv)与[1,058 条非空提议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/66535bf893020c097ef88bd358cf08e5e0f4ebc1/reports/r35b/b43/events.jsonl)。只取 6 个 scheduler 对，另外 12 个 phase 对复用回合。R0 与 R1 的实际抓持抬升、末窗交付、可信按时声明均 6/6，首次双垫误差均值 1.50872 与 1.50624 mm。每格都有 5 次有效下降。四个 R0 忙拒后仍能完成，物理交付无改善空间。

- 完整验收从 2/6 到 6/6，胜平负为 4/2/0。在线 EOF 均待证，8 次完整通过来自后续结算。实收 1,052 条，217 条有驱动证据、831 条为间接证据、4 条明确拒绝。6 次本地撤回含 4 次忙碌和 2 次站姿，严格替代证据 2 次。
- 加 7 拍出现竞争，加 8 拍时竞争可后移。六对中仅一对达到严格同前缀，位于加 6 拍且没有冲突。其余五对前缀最早物理差异在状态列 39。不能把组间差异全归于干预。即使暂当六对独立，验收的双侧精确检验也只有 p=0.125。共同的 F1 s0 不能支持总体推断。

## 3　五臂矩阵可复用，策略输入和动作仍不等价

逐行比较[A 展开](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/reports/r36a/pilot32_expansion_audit.csv)、[B 展开](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/reports/r36b/inputs/allocation.json)与[主表](audit_r36/PILOT32.csv)。32 块共 160 格，四层各 8，五臂各占每个执行位置 6 或 7 次。区组、目标及变更拍、相位、种子、顺序与各脚本逐词数值匹配。F2/F3/F4/F6 合计 100 格的力值文本如 0 和 0.0 有差别，原始散列分开验证。执行统一锁定一份字节。SL 保留原配置 210，按当前事件处理顺序预计实际 209 步，必须实测，不得暗补。

A [v1 样例](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/reports/r36a/fixtures/r36a_cross_interface_fixtures.json)与 B 副本原字节一致。五个时间戳均不满足原机起点和任务拍关系。按可用时钟在冻结控制器重算，下一阶段相同 9/10，同拍原语相同 6/10，13 个非空预期编号均小于前序编号。若把视觉源时间当成本体时间，10/10 转入陈旧等待。夹具差异不能直接归为实际 XR 越权。

| 样例 | 冻结 B1 | 冻结 H1 | 要区分的语义 |
|---|---|---|---|
| FX01 | MOVE_ARM 1005 | MOVE_ARM 1005 | 参考增量 (14, −2.65, −21.46) mm，0.45 s，原语相同仍可能载荷不同 |
| FX02 | MOVE_ARM 1003 | 空拍进 RELEASE | B1 联合误差仍超 7 mm |
| FX03 | 空拍进 RELEASE | 空拍进 RELEASE | 后续开爪要重新观测 |
| FX04 | 空拍进 WALK_EXEC | 空拍进 REGRASP_B_OPEN | 切状态不能提前发送 WALK 或 GRIP |
| FX05 | 空拍进 WALK_EXEC | OP_RELEASE 1013 | 后者交还控制权，未指令开爪 |

### A 候选的可复现风险

1. [历史首差](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/research/r36a/build_r36a_analysis_and_fixtures.py#L259-L365)读取选取的真值帧，填入年龄和忙闲标记，对照为局部重写。没有逐拍复原当时的可见噪声、丢帧、完整 H1 或 D3。F6 s5 在 2049 拍的不同理由可以同向进入 RELEASE。原表保留作探索线索。
2. [D2](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/research/r36a/policy_h2.py#L403-L478)在首个支撑、物速 0.20 m/s、稳定计数零时进入放手，下一拍 GRIP。另一合成流每九拍一次更新，视觉与触桌等待叠加，162 拍才退出，超过宣称的 18。双垫悬空时也可能因迭代到顶进入放手。均为压力反例，没有估计这些事件在 5% 随机丢帧下的出现率。
3. [D3](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/research/r36a/policy_h2.py#L528-L652)可将无支撑的悬空夹持态判为重抓。A 自写 B1 增设时间拒绝。H2 的声明预算只改变理由。用旧 A2 几何合成静止观测，年龄参数从 0 变 3 时，04、13 从 ARM 变 BASE，13 在 4 拍变 HOLD。旧 13 实测 ARM 能交付、BASE 失败。这个探针揭示了损失机会，未产生新的物理输赢。
4. [A 事务](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ccff4b01fd915f930f1a6473ce95b8f4941cc1c0/research/r36a/policy_h2.py#L194-L247)撤销后跨代可重用 1001，旧代 busy 回调可提交新提议。测试对象仅为 A 独立会话，未发现同样事件发生在公共运行时。

### B 候选的验收风险

[B 原机报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/reports/r36b/REPORT.md)提供 17 个 XR 回环、4,260 帧观测比对、13 份历史原件复核。H2 仍是接口夹具。历史 F2 的 76 ms 回触和随后 1.968 s 双垫悬空应分别报告。跨 OpenBLAS 的 1 ULP 差异需锁数值环境，不能放宽真实分支判据。

- [决策视图](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/research/r36b/policy.py#L283-L331)与[历史缓冲](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/research/r36b/policy.py#L457-L463)缺少连续支持所需的历史速度和上一条有效下降的完整起点。20 条选帧可能覆盖不了一次 45 拍动作。
- [证据汇合](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/research/r36b/evidence.py#L251-L293)依赖完整 record、EOF 与无保护链。异常可能令独立物理分数无法通过统一入口返回。[汇总校验](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/research/r36b/aggregate.py#L28-L46)接收 missing、at42 真、安全字段全空的合成输入。可结算、已结算和调用方已收到需分别证明。
- [物理绑定](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/research/r36b/evidence.py#L152-L173)需补核 yaw、活动编号、忙位与站稳计数。[回触搜索](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef/research/r36b/allocation.py#L268-L274)无下一闭爪边界。若只在 800 步主动闭爪后的 810 步触垫，当前搜索也会返回 810。必须分开记录被动回触与主动重抓。

## 4　下一项科学判断

[agy](../docs/plans/R36A_G1.md)检验 H2 是否会在失败前真正改变动作，以及会损失哪些原有成功。[Codex](../docs/plans/R36B_G1.md)把同一策略接到同一公共时钟，保证异常回合也进入分母。成功条件是可解释且可证伪的差异、可靠的独立测量，允许预期收益为零。联合版通过后仅按原计划进入开发试点。任何显著性或泛化主张留给独立确认批。
