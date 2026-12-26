# SYS0-R35 · A1、B1 修订复核与下一轮裁决

2026-12-26 · [上轮 G2](SYS0_R35_G2_AUDIT.md) · [主审反例与复算方法](audit_r35/FOLLOWUP_PROBES.md) · [agy 任务](../docs/plans/R35A_SCREEN.md) · [Codex 任务](../docs/plans/R35B_EXECUTION.md) · [联合条件](../NEXT.md#joint-g3)

**两条历史结论限定通过。** 冻结 G1/H1 的 15 个晚期状态下，保持桌面支撑避免了无效重抓。公共 Direct/XR 的 8 次交付均有物理证据，6 次达到完整验收。两类问题分别是“是否值得恢复”和“动作及结果能否归属到获准任务”。前者需要观察原 H1 也会放行的新状态，后者需要让失败证据、调度行为与公共返回一致。目前均不足以证明新策略提高可靠性。

| 关口 | 裁决 | 下一次审核对象 |
|---|---|---|
| A1 | 历史结果通过，坐标解释、快照与评分需修 | F7 四文件，勘误和严格恢复链 |
| A2 | 设计限定通过，按 [A-PRE](../docs/plans/R35A_SCREEN.md) 条件开放最多 36 条前缀 | 六层实际覆盖，最多 12 状态。42 格未放行 |
| B1.1 / B1.2 | 历史复核、既有负例和固定反馈判别通过。新运行链需修 | B1.3 同一终态、有效策略及逐次写前证据 |
| G3 | 通过 12 格、12 对设计，开放 CPU 整合。真实数据尚不兼容 | A 的四个文件与摘要、映射、B 的整合 SHA。0/12 物理 |
| B3.1 | 通过 24 格、12 对预登记，独立开发异步执行器 | 共同基线、执行和配置 SHA、重放反例。0/24 物理 |

**版本范围**　主审起点 [e2156d9f](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e2156d9f18ea5fc6740f3489d0185a31cc163cec/NEXT.md)。从两份 G2 原件分别检查增量，A 共 2 次提交 28 个文件，B 共 6 次提交 67 个文件，均在各自责任区。保留两个工作分支和 G2 版本。main 仅发布审计与计划。

| 线 | 核定提交 | 远端 CI |
|---|---|---|
| agy A1 | [f18644a1f6cb82f2377184848b3207d2732866f6](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/f18644a1f6cb82f2377184848b3207d2732866f6) | [748 通过，11 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51917758031) |
| agy A2 提案 | [7dd82090c3b2f60eaffe75afd3d980e63d745fce](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/research/r35a/PROTOCOL_A2.md) | [749 通过，11 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51918197330) |
| Codex B 最终交接 | [dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/reports/r35b/FOLLOWUP.md) | [995 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51919212105) |

## A · 何时值得继续恢复

### 可保留的结果

重新执行 A 的两个验证器，并独立按分叉状态、分支和测量量复算 [67 格](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/reports/r35a/rescore_v2.csv)。另 8 条 ARM 预登记为不可用。旧 67 条没有成功声明或新增成功。原 H1 的 15 个短 HOLD 未覆盖 42 秒，物理末窗为 NA。不能当作 15 次实测交付失败。

| 同状态干预 | 42 秒达标 | 额外底盘里程合计，相对延长 HOLD |
|---|---:|---:|
| 解除一次时间否决，自然 ARM | 0/7 | 0.017857 m |
| 解除一次时间否决，自然 BASE | 0/8 | 2.766968 m |
| 按 H1 自然路线合计 | 0/15 | 2.784825 m |
| 全部强制 BASE | 0/15 | 4.389823 m |

自然合计为每状态 185.655 mm，约 99.36% 来自八个自然 BASE。强制 BASE 与自然 BASE 有重复，不能把两种汇总叠加。22 条主动分支均有抬升记录，截止仍为双垫夹持、无支撑。15 条延长 HOLD 在 42/44 秒均保持桌面安全，目标交付为零。只支持这些状态下已测策略的结论。不能断言所有拒绝正确、10.8 秒为物理下界，或将桌面 HOLD 解释为悬空保高。

[前缀表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/reports/r35a/prefix_audit_v2.csv) 的 82 对规范化物理前缀或短段摘要一致，含 30 个锚点、37 个分叉、15 个重叠短 HOLD 检查。不是 82 个独立状态。[隐态表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/reports/r35a/hidden_state_audit.csv) 555 项中 522 对为相同的 64 位十六进制摘要，33 项为真值模式无滤波器。30 份锁存目标与速度检查通过。已公布摘要相同与在原机从原始字节复算是两个证据等级。

### 必须修正的解释与程序

1. **F3 s5 的噪声解释不成立。** [导出器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/research/r35a/build_a1_evidence.py#L1356-L1366) 取世界系，控制器用[机身系](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/research/r34/policies34.py#L139-L145)。代入世界差 (397.52,157.70) mm 和偏航 −0.02614 rad，机身横向约 168.036 mm，记录观测 168.0 mm。两者均在 165 mm 之外。B1 还使用 95 mm。现有证据不能支持“噪声加了 10.3 mm 导致跨界”。[六行复算](audit_r35/A1_body_frame.csv) 是舍入后的几何诊断，仍需原始观测时标对齐。
2. **历史开发集仍有价值。** 区间内五条物理达标 5/5，按时可信声明 2/5。F3 s5 首个合格窗结束 40.222 s，撤臂 41.734 s，声明 42.330 s。另有区间外 F7 s0。六条均不具备同状态配对条件。F2 s5 的 CSV 原点及决策步为 5800/19425，文字表为 5790/19415。以底表重生报告，区分首个窗口和 42 秒末窗。
3. **FSM 快照会随运行改变。** [捕获函数](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/research/r35a/policies35a.py#L175-L225) 保留可变 trace 引用。CPU 复现捕获时摘要相同，切换一次阶段后重算不同。15/15 状态均见同一 FSM 摘要对应不同长度，例如 C34 s0 的 HOLD/ARM/BASE 为 1218/1403/1399 字节。说明后写对象不能直接证明捕获字节，尚无证据证明真实分叉不一致。
4. **当前评分器会使用声明后才出现的证据。** [v2 评分](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/research/r35a/scoring35a_v2.py#L553-L628) 对双指、高度和申报的时序限制不充分。[四条合成反例](audit_r35/FOLLOWUP_PROBES.md) 均被判 verified_delivery_42，包括先声明后抬升、抓持与高度分离、窗外缺一步，以及已识别滑脱且主动链未完成。没有据此重写旧物理结果。
5. **截止及量纲。** D34 F7 s2 BASE 有一次 tick 4200 的 submit，另 3 个 BASE 有 4201 拍停走记录，旧 orig_B1 的 9 格共有 44 条 4200 后主动记录。与末窗分开审计。末端 52.16–53.47 mm 是三维最大位移，不能直接给出竖直下沉。原勘误未舍入里程与逐行之和不同，上表采用原列直接相减。

### A2 的关键风险

36 个候选中 16 个安排中途切换目标。对这 16 条的构造帧，冻结 [R34 D4](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/research/r34/policies34.py#L446-L500) 全部执行切换，原 A 控制器均保留旧目标，两槽相距 220–460 mm。原评分入口也有初始目标假设。A2 目前只有提案，未出现 16 次真实任务失败。新入口必须验证更新、取消、放行与拒绝两侧的分叉点。

按**设计层**分组，域内 18/18 为偶数 phase，域外 18/18 为奇数。release_b 的名义横向冲量绝对值分别为 0.14500–0.15624 和 0.21888–0.22940 N·s，按脚本力 × 步数 × 0.002 计算。实际触发和接触冲量另核。原次序可保留用于同状态配对，不能据此识别跨层独立几何效应。D3 用位置判断预算，D1 另看航向。仅航向越界不得冒充 D3 时间拒绝。

## B · 执行结果能否被正确验收

### 旧实验与仲裁诊断

从 [公开物理见证](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/reports/r35b/b1/history/frames.csv) 逐步检查 15 条抬升见证和 2,000 个窗内步。10 个交付格均在声明窗前已有同帧双垫悬空抬升。两窗连续，误差与速度达标。[主审逐格表](audit_r35/B1_windows.csv) 保留完整验收字段。

| 交付分母 | 声明前物理窗 | 42 秒末窗 | 原完整验收 |
|---|---:|---:|---:|
| 研究参照 | 2/2 | 2/2 | 2/2 |
| Direct | 4/4 | 4/4 | 3/4 |
| XR | 4/4 | 4/4 | 3/4 |
| 仅公共 | 8/8 | 8/8 | 6/8 |
| 含参照 | 10/10 | 10/10 | 8/10 |

3 次 F8 和 2 次撤权另计。[时序明细](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/reports/r35b/b1/timing/all_commands.csv) 有 1,132 个唯一运行与请求组合，逐条对上历史时钟的结果和接收步。270 条 ARM 包含四条 busy，均为提议时闲、写前忙，266 条接纳均写前闲。R1 在冻结输入识别 4/4，误拦 0/266。上一 ARM 未见选用的检查尚无真实触发样本。

| +40 ms 条件 | ID | 提议 tick | 写前最新 tick | 接收 tick |
|---|---:|---:|---:|---:|
| Direct | 1008 | 486 | 492 | 493 |
| XR | 1008 | 490 | 495 | 496 |
| XR | 1013 | 645 | 650 | 651 |
| XR | 1086 | 1685 | 1690 | 1691 |

四条在写前已经过 50–60 ms 仿真时间。固定注入 40 ms 不等于实际经过时间。写前反馈与接收又差一拍，不能保证真实闭环无拒绝。两格保持 unknown。B3 中撤回会改变随后的动作和反馈，需要新的成对运行。

[旧比较器输出](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/reports/r35b/followup/legacy_parity.json) 的 9 对 × 7 流有 63/63 规范化摘要一致，原始摘要仅 18/63 相同。须写明掩码。同步三条回放合计 9,701 帧、233 次非空提议，归档与回放摘要匹配。旧三路未包含 F7 或新结算链。真实 SDK 回环报告保留首次端点失效，修订后仅 ID 2、4 到达内存。五类并发顺序的 CPU 证据不代表实时失联也可撤销。[三段承载 HOLD](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/reports/r35b/b3/HOLD.md) 的 360 帧与 144 驱动点支持物体随末端下行，238 ms 内世界 z 降低 31.94–45.68 mm。未证明长期保高。

### 新运行器的准入问题

- B1.1 以可信进程预绑定取代调用者提交评分，原跨任务负例的修复成立。未发现旧 15 格串单。原 G2 [run.py](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/research/r35b/run.py#L209-L239) 不能直接承担新结算和 B3。需先接入一次性监督器。
- [policy_digest](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/research/r35b/settle.py#L58-L78) 在保留 arm=H1、skill=G1 时，将 decision 从 H 改为 B 仍给相同摘要。另在 I/O 失败和子进程非零退出的合成样本，文件写 failed/plant_exit，[接口发布](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/src/rua/harness/mobile.py#L298-L308) 保留 unknown/OSError。共同修订需核有效配置并统一终态。
- [公共入口](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/src/rua/harness/mobile.py#L186-L198) 在 4200 直接空动作。CPU 单帧 4199 有声明，4200 和 4201 均无。冻结参考与验收规则允许 4200 只读声明，须统一边界。B2 [二次检查](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77/research/r35b/b2/audit.py#L333-L350) 漏核 final.task_id。隔离检查时只换顶层 ID 仍通过，改状态则拒绝。未推断外部签封失效。
- B2 已独立区分实际触地和时间拒绝，保留此项。二次站姿审计在 armed 后会跳过部分条件，未覆盖 RELEASE。B3 还需从当时可见反馈重建每次投票和回滚。同步逐拍对账与旧无缺帧回放不足以覆盖异步。
- 原 [F7 包](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/7dd82090c3b2f60eaffe75afd3d980e63d745fce/reports/r35a/g3_v2/README.md) 有四行脚本和 126 条事件，关键时刻一致，但缺少 B 接收器要求的类型、字段、半开区间和 6,274 行控制流摘要。主审用 [映射](audit_r35/G3_selectors.json) 调用原 inspect_bundle，原包在选择器处失败，只加字段则表头失败。合成三段后格式通过。合成结果没有真实内容证明力，映射不含运行许可或伪造参考值。

## 审核范围与复算

- 直接读取固定 GitHub 对象、差异、公开账本、源码及 Actions 日志。在隔离临时目录核对 Git 对象，执行 A 的 verify_r35a.py、verify_a2_proposal.py 和 B 的 b1_verify.py、b1_timing.py、b2/check.py、b3/verify.py、b3/hold.py，全部通过。B 交接清单 66/66 匹配。另用独立公式复算两表并实跑 CPU 反例。
- Windows 补充测试使用按需提取的源码。A 为 23 通过、3 跳过、1 失败，合成夹具写出 CRLF 而声明 LF。B 为 196 通过、62 失败、12 错误，72 项缺 AF_UNIX，另有符号链接权限与 C++ 编译失败各一项。故本地不宣称全绿，固定 SHA 的 Linux CI 单列如上。
- 本次无法进入原机 WSL。192 份原件可数到公开摘要，原机逐文件重哈希、完整轨迹与控制隐态、SDK 回环及硬件级时序均未由主审重跑。未启动新物理、未改执行者工作树、未合入实验实现。新关口按两份任务书分开提交。
