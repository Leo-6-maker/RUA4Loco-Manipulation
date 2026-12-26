# R35 G2 双路线独立审计与 G3 决定

2026-12-26 · GPT-Chat · [共同规则与关口](../NEXT.md) · [agy 修订计划](../docs/plans/R35A_FOLLOWUP.md) · [Codex 修订计划](../docs/plans/R35B_FOLLOWUP.md) · [独立复算](audit_r35/RECOUNT.md)

**结论**　A 的反事实结果限定通过，公开封存与联合夹具退修。B 的同步接入限定通过，公共结算与异步写入须修订。G3 只保留冻结 H1 同步联调资格，尚未通过。两路结果保留在各自提交，暂不合入 main。无获准部署的新策略。

| 证据 | 核查对象 | 已核验内容 |
|---|---|---|
| [共同基线](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f56f27d4dbbbdd56c860f34ba8a39629f308632b/NEXT.md) | `f56f27d4dbbbdd56c860f34ba8a39629f308632b` | 共享时钟、分区、评分与合并规则 |
| [A 报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/reports/r35a/REPORT.md) | `63e3165356f6c0236a58b0e4326d15a4e66d7e21` | 在共同基线之上 3 次提交，22 个新增文件。[CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51910973307) 733 通过、11 跳过 |
| [B 报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/REPORT.md) | `3e1ef948f1b02eaeb658642f348551ee163fccc4` | 在共同基线之上 7 次提交，55 个文件。[CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51911983470) 808 通过、8 跳过 |

两边文件集合不重叠。A 的 G0 到 G2 未改实验执行逻辑，B 的首 3 格在 `a81af6a`、后 12 格在 `1388e31`，其间增加核查和证据。两边最终 CI 均核 R34 的 404 条和 E001 的 90 个 mock 回合。执行者原机 737/7、810/6 是各自本地的通过/跳过数。最终 CI 成功不保证独立复算入口可用。早期 B 的红灯不作为物理失败计数。

本次通过 GitHub 读取并核对固定版本，在独立临时目录复核原始 Git blob、运行公开工具、另写跨表复算并做 CPU 负例。G1 已完成的 A 35 行、42 行前缀、326 条事件和 B 3 行、300 帧、303 条事件在 G2 对应表内保留。**原机 WSL 在此次审核环境不可访问**，未重新读取二进制轨迹、还原热启动状态或运行 OCS2、XR 和 MuJoCo。冷启动次数、无额外重跑、进程隔离及原机资产实载情况由执行者报告。所有物理结论限定于专用仿真。

## A　D3 时间否决究竟节省了什么

[协议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/research/r35a/PROTOCOL.md) · [实验表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/reports/r35a/episodes.csv) · [原始决策事件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/reports/r35a/events.jsonl) · [主审逐状态差值](audit_r35/decisions.csv)

15 个匹配状态、67 个已执行单元与 8 个不可用 ARM 的 ID 和分配相合，已执行的证据摘要无重复。635 条事件的时钟与摘要索引可对齐。30 个锚点、37 个干预不能当成 67 个独立状态。原 H1 的 15 个短 HOLD 没有完整 42 s 窗，按缺测处理，未获交付信用。延长 HOLD 才提供同截止对照。

以每个状态的 `R35A_fork.meta.natural_route` 确定解除一次 D3 否决后沿用 H1 的路线，用分叉后至 42 s 的底盘里程减去延长 HOLD 的里程。数值来自各行已舍入的 `post_fork_path_m`。

| 对照 | 配对状态 | 恢复交付 | 相对 HOLD 多走的总路程 | 每状态均值 |
|---|---:|---:|---:|---:|
| 自然选 ARM | 7 | 0/7 | 0.0178 m | 2.54 mm |
| 自然选 BASE | 8 | 0/8 | 2.7669 m | 345.86 mm |
| 仅放开本次 D3，按自然路线合计 | 15 | 0/15 | **2.7847 m** | **185.65 mm** |
| 强制所有状态以 BASE 开始 | 15 | 0/15 | 4.3899 m | 292.66 mm |

最后一行复用了 8 个自然 BASE，加上 7 个改路线的 BASE。**在这批状态中，时间否决避免无交付的再次抓起，底盘里程收益主要来自需重定位的 8 个状态。** 没测节能，也没有计算真机风险。15 个延长 HOLD 均报告桌面支撑、指垫脱离和四足接触维持到 42、44 s，42 s 末帧水平误差 115.549–239.275 mm，交付 0/15。22 个主动分支均记录双垫抬升，截止末帧仍双垫夹持且无支撑。即使中心投影已接近目标也不能计为放稳。

六个平行真值状态 ARM 首次双垫接触比 BASE 早 0.896–2.214 s，均值 1.909 s。L 形 s0 反晚 0.688 s。只支持单例反转，未隔离几何、航向与伸展裕度各自的贡献。[评分源码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/research/r35a/scoring35a.py) 中 `dt_fork_to_close_s` 取首次双垫接触，15 个 B1 锚比 [R34 闭爪指令](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f56f27d4dbbbdd56c860f34ba8a39629f308632b/reports/audit_r34/forks.csv) 晚 186–242 ms。

### A 须修订

1. **可复现性。** [清单](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/reports/r35a/manifest.json) 的 12 个 G0 锁文件通过。原样运行 [校验器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/research/r35a/verify_r35a.py) 在 episodes.csv 摘要处失败。三个 CSV 在 Git 内是 LF，按 CRLF 重新编码后均精确匹配所报散列，其他三件产物原字节匹配。仅在临时副本恢复行尾后校验通过。未发现需改动实验数值的依据。
2. **断言不足。** 在临时副本把一条锚点前缀改为 False 并重算该文件摘要，校验器显示 29/30 后仍输出 PASSED。独立检查当前 [前缀表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/reports/r35a/prefix_checks.csv) 的 82 行是 30 个历史锚、37 个干预对 H1、15 个 B1 对 H1。前 120 步 HOLD 是 37 内的 15 个子检查。仅 37 行给出两类隐藏状态的匹配布尔量。源码用数值差比较状态，未独立验证全部原始字节与所有内部状态。
3. **评分边界。** 当前用行数推断完整窗口，保护时间与声明缺窗需要直接用步号校验。HOLD 的日志核验只检查速度列，位移只统计至 42 s 的水平值并舍入。44 s 的支撑判据未证明整机静止或全程三维零漂移。主动恢复要同时核实重抓、抬升、再释放和连续达标。
4. **报告勘误。** 六个 BASE 相对 B1 末帧更接近槽位的改善是 3.688–75.714 mm。平行真值两批 B1 分叉后均值为 0.26575 和 0.3894 m。平行首批 BASE 相对 ARM 多走 0.2336–0.2571 m。额外需要 1–1.5 s 尚无继续执行的实验支持。
5. **夹具退修。** [导出器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/63e3165356f6c0236a58b0e4326d15a4e66d7e21/research/r35a/build_codex_fixture35a.py) 保留源 ID、分支和结局，六位小数，最多 160 条。7 条轨迹均未交付，两条 BASE 记录止于 tick 4014、3859，后续决策分别到 4060、4072。缺逐帧物理窗。部分事件 epoch 反映执行后代次。L 工位超出 B 当前目标域。仅作诊断，禁止用于盲测或向策略喂入未来动作。

## B　公共接口已验证到哪一步

[协议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/research/r35b/PROTOCOL.md) · [末窗](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/windows.csv) · [事件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/events.jsonl) · [主审逐格复核](audit_r35/transports.csv)

`recount.py --full` 与 `verify_public.py` 在固定版本通过。独立检查了 1,362 条事件、10 个完整末窗的 1,000 帧及其步号、支撑、指垫、误差和速度。先前悬空抬升与整段保护结论取自公开的物理摘要。依 B 原协议分组如下。

| 交付通路 | 完整物理末窗 | 原协议端到端 | 解释 |
|---|---:|---:|---|
| 研究直连 | 2/2 | 2/2 | 参照组，离线结算 |
| 公共 Direct | 4/4 | 3/4 | +40 ms 为 unknown |
| 公共 XR | 4/4 | 3/4 | +40 ms 为 unknown |
| **仅公共接口** | **8/8** | **6/8** | 同步 4/4，异步 +0 为 2/2，+40 为 0/2 |

总表 10/10、8/10 包含参照。F8 为 3/3，其中公共 2/2。XR 撤权 2/2 验证顺序及短时交权。9 对同步的物理摘要、有序命令摘要、相位、接收步和应用步相合。逐位对照原文件和 3 对 R34 历史轨迹相同的结论来自[执行者比较表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/archive_parity.csv)证据。B 自带 full 仅强制 6 对，主审另验全部 9 对。

全部提议 1,132，肯定接收并有应用证据 1,128。公共部分 **895/899**，含 223 条驱动证据、672 条间接证据。Direct 408/409，XR 487/490。RPC 成功与 plant 接纳分别判断。上游固定版本的 18 个 Git blob 标识可与[清单](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/xr_provenance.json)对照，未重验原机进程加载。

### B 须修订

1. **证据归属。** [MobileTask.reconcile](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/src/rua/harness/mobile.py) 接收外部评分字典及 receipts_ok。用无物理写入的 CPU 假会话，run-X 在一帧悬空观测后 EOF，传入 run-Y、错误目标摘要、post_cutoff_actions=1 及几个真值标志，竟返回 verified。[运行器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/research/r35b/run.py) 使用同目录数据和额外核对，未发现 15 格发生串单。这是公共边界的负例，阻断对外可信发布。
2. **时序竞争。** [270 条手臂记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/arm_receipts.csv)中，Direct 1008、XR 1008/1013/1086 都在前一条手臂命令收到的同一 tick 提议，距前次提议恰好 7 tick。提议时空闲、写前忙碌。离线检查标记 4/4 拒绝、0/266 正常接纳。四条是明确拒绝，不是丢失应答，保留两次 unknown。+40 ms 的 180 条运动与夹爪提议，原帧到写前最新帧已过 40–110 ms 仿真时间。零 stale 指同帧采集差。不可把 25 ms 当作原提议总寿命直接拦截全部命令。
3. **在途风险。** [最终写入点](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/src/rua/backends/system0.py) 的假通道分别给最新帧忙、失足、行走、采集落后 40 ms，均仍调用一次 send。保护、代次错误和截止则被拦截。仅证明最终写入点的检查范围。两次撤权当时的在途集合都是空集，尚无写入竞态的物理证明。
4. **成功声明与保持。** B 验声明 tick 和 42 s 末窗，缺声明前 100 帧逐帧验证，不能直接套用 A 的声明口径。[Lift](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3e1ef948f1b02eaeb658642f348551ee163fccc4/reports/r35b/lift_regression.md) 在技能返回时误差 7.337 mm，交权后 40 ms 再超限，238 ms 下沉 45.68 mm。两次携物撤权时同一跨度分别下沉 37.07、31.94 mm。A 是物体已受桌面支撑，B 则是悬空承载，两者不能合并成 HOLD 稳定率。

## 新问题与联合裁决

从 [R34 的 131 条恢复记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f56f27d4dbbbdd56c860f34ba8a39629f308632b/reports/audit_r34/recoveries.csv) 按余时筛选 `10.8 ≤ t < 15.5 s`，得到 5 条带噪尝试，均有严格物理交付，仅 2 条有严格按时声明。4 条来自 B1、1 条来自 H1。这是事后挑出的已执行恢复记录，缺少被拒分母，不能估计放行成功率。特别是 F3 s5 B1 余时 15.12 s、横差 168 mm，走 BASE 后达到物理目标，42.33 s 才报告。H1 该种子决策剩余 16.44 s，不能冒作同状态对照。

**下一步先补证与修订，再验旧 H1。** 联合试验含 F1、F2、F8 和 C34 F7 s0，同一 testbed34 三路同步冷启动，12 格、12 对。A 只交可核验的输入与参照，B 拥有唯一公共调度和联合执行写入权。跨路线候选、异步新门和承载控制分开。详见 [G3 共同验收](../NEXT.md#joint-g3)。
