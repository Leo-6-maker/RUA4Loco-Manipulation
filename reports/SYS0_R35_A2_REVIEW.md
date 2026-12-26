# R35-A 主审复核 · 哪些拒绝错过了可交付的机会

2026-12-26 · [下一步任务书](../docs/plans/R35A_COUNTERFACTUAL.md) · [锁定 25 格](audit_r35/A2_CF_MATRIX.json) · [36 行复算](audit_r35/A2_screen_recount.csv) · [可执行复算和反例](audit_r35/A2_PROBES.md)

**裁决**　接受 A2-S 的部分覆盖结果。按新的补充计划有条件批准 7 个状态、最多 25 次独立冷启动。必须先满足任务书的同态、判分与原机运行条件。满足后可直接执行，不需再申请相同范围。保持 T1 两层和 T3_out 的空缺，不新增筛查、不移动时间窗、不启动原定 42 格全表。发布时尚无本轮反事实结果。

最有辨别力的试验在 A2C_01、07、22。三例原 H1 都以 15.5 秒预算拒绝。若同起态的 BASE 仍能在 42 秒前完成主动恢复和交付，就找到了这个拒绝规则的反例。若物理放稳却迟报，需分别修正对物理时间和报告时间的解释。其余四例检验允许 ARM 是否足够，以及选择 BASE 能否避免部分失败。A2 不足以确定 10.8 秒的临界值。

## 审核对象与证据等级

相对 [7dd82090](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/7dd82090c3b2f60eaffe75afd3d980e63d745fce) 的五次提交只改动 A 的 35 个文件。检验作用域包括公开源码、预登记、逐行数据、Git 对象及工作流日志。R35-B 的异步和同步报告提交分别为 [b122587c](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/b122587c5c5f9b92cd8b8b24df2767556345be03)、[4e14ead2](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/4e14ead23efc8da2c536c1c7d7aa564683cef90c)，其两项独立许可不变。

| 交付 | GitHub 日志通过 / 跳过 | 主审结论 |
|---|---|---|
| [G3 v2.1](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/86633723fa9094428cf144719dab541d23bc6d63) | [751 / 11](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51922212941) | 通过四文件接收。LF、版本、场景、脚本、126 事件与三段摘要一致。G3 新物理保真单独判定 |
| [Errata v2 和 v3](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/b78796169bc1774bc322add61b70daf04f564dd4) | [754 / 11](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51922658736) | 历史勘误限定通过。v3 不得直接作为新回合唯一裁判 |
| [A-PRE 初版](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/57d8204d2d4467cf43ac91147e5868236f0ffae4) | [907 / 14](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924967531) | 已由修订版替代 |
| [A-PRE 修订](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/fcc0a317958cc7c9dd819b96e0663c3927c7cc31) | [908 / 14](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51925419641) | 认可筛查所需的双侧决策钩子。原机快照、独占锁及运行资产仍需按任务书处理 |
| [A2-S](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc) | [908 / 14](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51926985797) | 接受覆盖缺口和入选顺序，必须更正分母与因果解释 |

在主审独立目录核过 G0、A2、A-PRE 各 12、7、10 项锁。实际执行提交方五条离线复算命令，含 R34 的 404 条记录。另跑三份专项测试，158 通过、4 跳过，其中三项需原机历史档案，一项需 Linux 套接字。agy 报告的 915 通过、7 跳过属于其本机全库口径。当前主审 Windows 会话无 WSL 权限，未重跑 MuJoCo、未读取原始快照、未查原机二进制及缓存。v1/v2 启动均为零物理步、v3 独占运行及无额外试跑依赖执行者报告，前两项不能仅凭缺失 states.bin 独立认定。完整保留失败尝试。

## 重算覆盖和物理机制

从[冻结候选](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2_candidates.json)出发，按 rank 逐行核原点、实际激活目标、整数拍、余时、支撑、足端、指垫、高度、恢复次数、机身坐标、策略选择、先到先取及清单中的三类摘要。实际世界坐标、可停靠性、事件顺序及隐状态内容需用原机证据最终核验。

| 实际层 | 可见合格数 | 取用 | 已满未取 | 入选编号 |
|---|---:|---:|---:|---|
| T1_in | 0 | 0 | 0 | — |
| T1_out | 0 | 0 | 0 | — |
| T2_in | 4 | 2 | 2 | 13、21 |
| T2_out | 4 | 2 | 2 | 07、22 |
| T3_in | 12 | 2 | 10 | 03、04 |
| T3_out | 1 | 1 | 0 | 01 |

- [逐候选表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/reports/r35a/a2_screen/a2_prefix_screen.csv)有 36 行。30 个 B 桌待恢复决策中，9 个余时至少 15.5 秒，21 个落入目标范围，其中 14 个配额已满，7 个入选。另 5 个策略报掉落，1 个无需恢复。21 个目标范围候选只有 8 个落在设计层，分层必须依据实际分叉。
- [报告第 72–76 行](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/reports/r35a/a2_screen/A2_SCREEN_REPORT.md#L72-L76)的分母需修正。22 个 far_a 中有 21 个到达待恢复分叉，另 1 个正常放置。14 个 carry_slip 仅 9 个到达，另 5 个已触发 release_b，随后在 D3 前报掉落。14 个都记录了 1 次先前恢复。“零恢复”只指本次 B 桌分叉后的动作。5 例不能直接等同于 5 次已证实的地面接触，[检测条件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/policy_a2.py#L959-L964)还允许按高度触发。需从原机分开报低高度、地面支撑、双垫与无支撑。
- T1 首拍为 3001。最接近的 31 在 2959 拍进入 T2_out，距离首个合格拍 42 拍即 0.42 秒。该例配额已满。与 12.00 秒开边界的差为 0.41 秒。7 个入选状态只覆盖 13.22–15.34 秒，横向偏移均为正，3 个域外状态均经历过前序恢复。D4 目标切换 16 个、未切换 20 个，不能用不同候选之间的差异估计切换节时。
- 在 carry_slip 内部，高释放冲量 0.21888–0.22792 N·s 的 7 条均对应奇数相位，5 条报掉落。低冲量 0.14880–0.15624 N·s 的 7 条均对应偶数相位，0 条报掉落。相位奇偶与强弱分组完全重合，不能独立归因。31、32 的机制名称含 zero_wrench，但计划和实测都有 −0.042 N·s 的携物扰动。
- [84 条遥测](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/reports/r35a/a2_screen/a2_disturbance_telemetry.csv)按触发、对象、首末步、持续和三轴冲量复核一致。14 个零偏移 GRIP_SLIP 有效步数均少 1，22 个 walk_stop_b 全由 cancel_walk 触发。7 个入选状态最后有效扰动步距分叉 709–796 步，即 1.418–1.592 秒。没有已登记的外力持续跨过分叉。接触与控制状态仍可能保留过去的影响。

## 历史复核

[勘误数据](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/reports/r35a/errata_v2/ERRATA_V2.md)中，6 条世界位移按机身偏航重算一致。F3 s5 横向真值为 +168.0412 mm，报告首段 +168.036 mm 为旧近似值。两者均在 165 mm 外，撤回噪声跨界解释成立。F2 s5 用原点 5800 和恢复步 19425。历史 G2 的 75 行含 8 个禁用 ARM。67 个执行行的物理、声明、虚假声明、安全、终态和证据字段逐键一致。15 个原 H1 的短 HOLD 末窗是 NA，不能把布尔占位 False 计作物理失败。

52/52 个 FSM 的公开重建摘要与捕获摘要匹配，原存储快照重算列 52 个均为 False。状态须保留 reconstructed。555 项隐态中 522 项有相同摘要，33 项为真值模式无滤波器。不能把 555 全部称为实测逐字节匹配。15 状态相对延长 HOLD 的额外路程，放开一次 D3 并走自然路线为 2.784825 m，统一强制 BASE 为 4.389823 m。两组有重叠，不能相加。

## 下一轮必须消除的歧义

| 项目 | 证据与影响 |
|---|---|
| 同一物理状态 | [执行缓冲](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/plant35a_a2.cpp#L798-L806)存 used_ids.size()。[默认筛查路径](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/plant35a_a2.cpp#L841-L895)先插入 RELEASE ID，再采集，按已知拍采集则发生在插入前。[环境](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/screen_a2.py#L235-L251)有继承，原始计数差须由原机检验。不能预设所有摘要已经可比 |
| 独占与资产 | [旧锁检查](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/screen_a2.py#L162-L183)只能证明锁被占用。CSV 所列资产摘要来自清单，下一批由运行进程实际持锁并核验原件 |
| 评分与身份 | [分支判定](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/scoring35a_v3.py#L636-L659)按名称决定主动链，漏掉域内自然放行的 orig_H1。合成缺链样本只改为 orig_H1 或 HOLD 就得到完整验收 |
| 因果与时钟 | [v3 验收](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/scoring35a_v3.py#L773-L857)让 42 秒结果反向影响声明。相同声明前输入，只改声明后位置即可翻转 false_claim。一次 4200 拍 submit 仍可通过。矛盾 tick 与 step 能借用分叉前抬升。首个反例要求拆分时间，其余要求合规检查 |
| 名单 | [旧复算器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/verify_a2_screen.py#L119-L204)在临时副本分别把 01 的 BASE 换成禁用 ARM，或把横向字段改为 0.12 m，更新副本文件校验值后依然通过。原公开名单没有这些错误。新入口须从固定对象重建完整分配 |

若 4199 拍收到 WALK，[速度更新](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/plant35a_a2.cpp#L679-L705)已发生，[当前拍的写入](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/plant35a_a2.cpp#L948-L976)须等后续周期才可能进入 RL。按 [RL 调度](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/plant35a_a2.cpp#L1048-L1058)，令 d=2300+shift+2×4199，取大于 d 且模 4 等于 phase 的首个周期 d′。按 01、03、04、07、13、21、22 的顺序，floor(5d′/2)−origin 分别是 21000、21005、20997、21000、21005、21005、21002 步。6/7 不早于截止。此为假设边界推导，不能当成实测越界，也不能用接收代替首次作用。
