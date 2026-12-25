# 当前状态

> **当前交办 · R29**　[自主执行 SOP](plans/SYS0_R29_WORK_ORDER.md) · [R28 物理审核](research/SYS0_R29_R28_PHYSICS_REVIEW.md) · [实验与判决](protocols/SYS0_R29_METRICS.md) · [回调探针](plans/probe_r29_i14.py) · [离线评分](plans/score_r29_pose.py)

2026-12-25　R28 本机摘要报告原生自然保持 RMS 43.59 mm，原生任务写入 0。安装版控制链与隔离物理副本的偏航辅助返回末秒位置合格 4/4，平均末帧误差 7.74 mm，姿态仍偏约 30°，HOLD 后 22–30 ms 离开范围。应用 4fe6c29e 与测量包待本机复核。

R29 优先验证原生单次静态交接，独立量化预测与实测安装座运动的差异、偏航代价和 Agent 对任务失效的处理。本次只发布审核、计划和离线工具。

> **历史交办 · R27**　[自主执行 SOP](plans/SYS0_R27_WORK_ORDER.md) · [量化指标与对照](protocols/SYS0_R27_METRICS.md) · [离线几何评分](plans/score_r27_pair.py)

2026-12-25　R26 本机封存摘要报告，隔离异步 OCS2 连续后继合格 8/8，末秒峰值最高 0.392 mm，等时静默组命中 0/4。原生 A1 在第一条按键前因时钟异常闭锁，新增原生任务参考写入 0。两层证据分开报告，应用与原始记录待本机复核。

R27 从本机应用 6ee7b314 继续原生连续交接、多段技能和 Agent 反馈闭环研究。本次发布仅含执行方案、评分口径及合成自测工具。研究目标不改变原有运行保护。

> **历史交办 · R26**　[自主研究任务书](plans/SYS0_R26_WORK_ORDER.md) · [R25 审核与历史复算](research/SYS0_R26_R25_REVIEW.md)

2026-12-25　R25 本机摘要报告原生 OCS2 完整自然保持与停止一次，独立复验未通过。V1 在 HOLD 回执后仍记录到约 51 mm 的 TCP 位移。没有原生任务参考写入。已在远端历史 WBC 记录中复核末秒关节合格与厘米级 TCP 变化可同时存在。两组证据分开报告。

R26 研究停止扫掠与后继技能的实际准入收益，同时保留原生运动入口的独立调查。远端计划基于 R23 文档，本机应用从 R25 封存对象继续。此次更新不含本机应用、原始轨迹或 R26 实验结果。

> **历史交办 · R23**　[本机自主研究任务书](plans/SYS0_R23_WORK_ORDER.md) · [研究与评分参考（选读）](research/SYS0_R23_MEASUREMENT_NOTES.md)

2026-12-24　R22 本机摘要报告 STOPPED。HOME 阶段读钟跨度 1.209924 ms，超过本机冻结的 1 ms 上限。未报告本次发生回拨。未进入 WBC，没有新增任务参考，未获得 B 段或 I7 物理结果。旧批已封存。

R23 聚焦 Go2-X5 运动能力和 Harness 任务级物理对照。两条线独立推进，技术路线由本机 Codex 选择。R22 记录只作为历史依据。本次发布仅含研究计划。

> **历史交办 · R22**　[自主执行任务书](plans/SYS0_R22_WORK_ORDER.md) · [验收协议](protocols/SYS0_R22_GATES.md) · [R21 复核](research/SYS0_R22_R21_REVIEW.md) · [矩阵](plans/SYS0_R22_MATRIX.json) · [队列](plans/SYS0_R22_QUEUE.json)

2026-12-24　R21 本机摘要报告 STOPPED。N1 在 B 后触发负源龄保护，新增任务写入为零。8 个局部候选尚不足以证明可交付。旧槽位封存。本机须核实应用 ec0061a9、运行构建 0a797888 与原档。

R22 为新计划。先验证原回拨拒绝和当前启动正例，并行核查所有者与停止净空。通过后连续做有证据支持的静态和条件式运动对照。发布计划不启动仿真。

> **历史交办 · R21**　[长程任务书](plans/SYS0_R21_WORK_ORDER.md) · [验收协议](protocols/SYS0_R21_EARLY_GUARD.md) · [深度复核](research/SYS0_R21_R20_AUDIT.md) · [矩阵](plans/SYS0_R21_MATRIX.json) · [队列](plans/SYS0_R21_QUEUE.json)

2026-12-24　R20 本机摘要报告 NO_TREATMENT。一次自然保持通过，B 段 RMS 32.178 mm，没有新任务写入。末次已观测几何合格点和监督生效相差约 1.29 s。简化 E002 故障对旧请求消费 20→0，两组终点均 30/30。原档及应用 7deccf4b 仍由本机复核。

R21 计划先验证提前保护与单点 I7 的末次复核及刷新，再做同版配对。原锚和新目标分别评分。附带快照方法级测试不代表原生运行。本轮未在此启动原生仿真。旧队列和槽位不继承。

> **历史交办 · R20**　[长程任务书](plans/SYS0_R20_WORK_ORDER.md) · [实验协议](protocols/SYS0_R20_SIMULATION.md) · [复核与取舍](research/SYS0_R20_R19_REVIEW.md) · [矩阵](plans/SYS0_R20_MATRIX.json) · [任务队列](plans/SYS0_R20_QUEUE.json)

2026-12-24　R19 本机封存摘要报告 EMPTY。已审计的 15 次 DIRECT 在旧端点、第一跳和整窗上失格，绑定后第 0 点可为零。B 前有几何合格记录，缺历史静态许可。S3 的软件增量不能外推原生。应用 f6574860 与原始数据尚待本机核实。

R20 仅发布计划。新范围允许限额空载原生 MuJoCo，对比默认保持和一个有辨识力的静态交接，合格后验证原 C。另设独立 E002 物理对照。保留控制器、实际保护和原评分。以下为旧批次说明，旧零预算与旧槽位均不继承。

> **历史交办 · R19**　[本机任务书](plans/SYS0_R19_WORK_ORDER.md) · [研究决策](research/SYS0_R19_DECISION.md) · [准入协议](protocols/SYS0_R19_ADMISSION.md) · [矩阵](plans/SYS0_R19_MATRIX.json) · [队列](plans/SYS0_R19_QUEUE.json)

2026-12-24　R18 本机报告已封存至 82427b22。报告称隔离 MPC 上 XB 的 2/2 旧意图重现降至 XC 的 0/2，两组均保留 3/3 新请求推进。X11 表明已交付的旧窗仍可能迟到。此处未复算本机原档。隔离结果不授予原生资格。

R19 仅发布计划。先核实 DIRECT 的共同有效区间和 INIT 的授权范围，再比较完整参考窗 S2 与全身判据 S3。对照需同时寻找真实 P 与 N3。数据为空、缺证、无增量均可独立报告。旧版队列、开工命令和所有原生槽位不沿用。

> **历史交办 · R18 v2**　[本机 Codex 任务书](plans/SYS0_R18_XR_HANDOFF.md) · [XR 复用与 R19–R23 路线](research/XR_RUA_SKILL_HANDOFF_ROADMAP.md) · [新对照协议](protocols/SYS0_R18_XR_COMPARISON.md) · [新版队列](plans/SYS0_R18_XR_QUEUE.json) · [矩阵](plans/SYS0_R18_XR_MATRIX.json)

保留原协议和全部变体。增加真实托管合成对照与条件式隔离求解对照。完整适配器清理是主基线，追踪其后是否仍有旧意图、有效后继能否推进。新版替代旧启动步骤和调度，本批原生启动与参考试写均为零。以下为原版依据，未报告 R18 新实验。

> **原 R18 资料**　[本机 Codex 入口](plans/SYS0_R18_REFERENCE_REVOCATION.md) · [R17B 审核与源码探针](research/SYS0_R18_R17B_REVIEW.md) · [验收协议](protocols/SYS0_R18_VALIDATION.md) · [队列](plans/SYS0_R18_QUEUE.json) · [判别用例](plans/SYS0_R18_CASES.json)

本机 R17B（`dea773b`）报告了禁用期迟到的旧 14D 轨迹重回冻结 MPC 的隔离反例。整机启动 0 次。新监督仅隔离验证，原生触达、活动取消和抓持没有新增资格。R18 先交付可撤销参考请求及合法新请求的成对验证，并行准备站立与运动准入。计划本身不开放原生启动。此分支只更新任务和研究资料，不含本地应用与数据。以下旧计划仅供追溯。

> **历史计划 · SYS0-R16**　[本地 Codex 入口](plans/SYS0_R16_NATIVE_REACH.md) · [R15 复核](research/SYS0_R16_R15_REVIEW.md) · [实验协议](protocols/SYS0_R16_VALIDATION.md) · [队列](plans/SYS0_R16_QUEUE.json) · [离线判定案例](plans/SYS0_R16_CASES.json)

按本机摘要，R14.2 完成原生空载夹爪宏否决及放行。R15 正式 P2-B 在重读后完成一次真实物理宏，P2-A 资格不完整，P3-B 进入宏后因反馈超时停止，手指指令为零。尚无合格的过期条件配对。封存该组。R16 优先验证完整反馈保护和连续 WBC 无接触触达与活动取消，条件不足不派发。此分支仅交付计划，R15 代码与原始数据仍在本机。旧计划不重新启动。

## 以下为远端已发布的历史基线

**主线为原生 Go2-X5 非 VLA 参数化运动技能。** [路线图](../ROADMAP.md) · [架构](ARCHITECTURE.md) · [复现步骤](START_HERE.md) · [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

- [Expert 复用审计](research/EXPERT_REUSE_AUDIT.md)核对两份历史提交。原专家原生抓持、抬升、保持 8/8，综合移动成功 7/8。历史执行版本与本机原生三件套摘要不同。未复现历史 Teacher。
- **P2C** 已在本机核对 MJCF、关节名、机身、IMU、安装座及 TCP。Windows [Studio](STUDIO.md) 已测试独立模型预览、在线仿真状态、求解器目标与实测轨迹、回放和简化 Playground。仅 WSL 原生进程负责物理积分。
- **P3A / [E003](../reports/E003.md)** 共五次本机纯仿真运行。A 启动和 B 短时保持通过。C 绝对跟踪 RMS 29.49 mm，未达到 10 mm。D 无可动夹爪。E 取消与末秒关节保持通过，世界 TCP 未锁定。F 冷启动对比通过，进程内原子复位未验证。G 已匹配显式底座参考，方向进度未过线，上层速度命令未验证。
- **P3B / [E004](protocols/E004_PLAN.md)** 尚未执行。先核查世界参考首点绑定和静态偏差、HOLD 的世界系运动，核实可用的原生夹爪与独立接收器。保留所有失败、停止条件和阈值。
- P0–P2B 保留为回归。[E001](../reports/E001.md) 45 对共 90 回合回放一致。[E002](../reports/E002.md) 10 个简化触达均过 15 mm 阈值。[P2A](../reports/P2A.md) 保留下落接触与可选渲染自检。简化抓放演示仍仅供调试。
- 不涉及真机、外部 LLM、VLA 训练或大型模型安装。外部实验室源码、控制资产和完整运行记录仅留本机。代码授权范围尚未确定。
