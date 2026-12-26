# Research roadmap

[Final R34 handoff](HANDOFF.md) · [Next research question](NEXT.md)

**[SYS0-R34](reports/SYS0_R34.md)**　完成 R32/R33 独立对抗审计（证伪侧翻高度假说，定位 R33 滑落失败真因为各向同性增益 4.2×J_-x=1.79 失稳）、同等技能 2×2 因子对照（256 集真值 + 96 集噪声/30ms/5% 丢帧可部署观测：技能升级 G1-G0 主导可恢复交付 +50.0~+54.7pp [p_holm<1e-9]；真值下 H1 100% vs B1 87.5% [+12.5pp, p_holm=0.0156] 全部来自 F7 限时拒止与 -11.1% 路径节省，可恢复交付双方 48/48 持平，而弱技能 H0 引发 32 次误拒与 2 次停机；可部署观测下暴露关键有效性边界：B1 77.1% 略胜 H1 75.0% [p=1.0, 0 FS]，可恢复交付 B1 86.1% 优于 H1 69.4% [-16.7pp]，D3 限时拒止仍保持 91.7% vs 50.0%）、留出 90° L 型工位零重调泛化（40 集：H1 20/20 vs B1 15/20 [+25pp, p=0.0625]，真 +90° 偏航携物，路径 -26.5%，40/40 安全）与真实上游 XR-Harness (6865484ca) 同脚本托管配对（12 集独占全通过：同步 3/3 物理逐位等价、异步 +0/+40ms 交付等价、携物中途撤销 PERMISSION_DENIED→停步四足稳态→HOLD）。纯标准库独立复算 404/404 零偏差。下一项（R35）聚焦观测不确定度感知的自适应边界决策（H_unc）。

**[SYS0-R33](reports/SYS0_R33.md)**　完成冻结 Go2-X5 真实四足主动行进跨工位移动抓放确认（400 次冷启动，6,922,128 步：H_full 26/35=74.3% 可恢复 + 5/5 坠地拒绝、0 FS、0 安全停机，对比 F/V/K/T 11/35=31.4% 提升 +42.9pp [Holm p=0.00291]，综合 +50.0pp [Holm p=0.00014]；新增底盘-机械臂恢复仲裁消融 H_no_base_replan 跌至 18/35 [-22.9pp] 且 7 次安全停机）、核心 `src/rua/` 五原语与纯标准库 `Go2X5SocketBackend` 统一（726 pytest + 实机仿真冒烟通过）、真实异步壁钟 XR-Harness 延迟曲线（ASYNC_REALTIME=1，15/15，P50 12.1→95.5 ms，0 不安全命令）及安装版 ROS 2 管理器 N=12 统计扩张（P3_joint_R 6/12 vs P0 0/12，McNemar p=0.03125）。下一项（R34）聚焦侧翻刚体 6-DoF 姿态自适应重抓与多物体长程移动操作。

**[SYS0-R32](reports/SYS0_R32.md)**　完成安装版 ROS 管理器联合预留 `P×S`（0/4→3/4，0.281–0.354 mm）、直连 vs 真实上游 XR-Harness 托管等价与权限矩阵（6/6，0.000000 mm，P50=11.49 ms）及 486 次冻结 Go2-X5 3D 扰动交接与真实桌面物理抓放确认（S1 +56–64pp，S2 +45–55pp，四项单因子消融均定位到对应机制）。下一项聚焦四足主动行进下跨工作台长程交接与真实异步壁钟 XR 托管延迟研究。

**[SYS0-R31](reports/SYS0_R31.md)**　隔离 Go2-X5 主确认 F/V/R/K 分别完成 4/4/10/11 条，各 12 次。复核挡住 5 次业务误放，按残差与按等待时长在独立追加组同为 6/6。安装版管理器 0/10，原生整机启动与写入均为 0。

**[SYS0-R30](reports/SYS0_R30.md)**　隔离物理副本完成 2,279 个切换分支，403 对几何在受限域内有正净空。原生 N 一次在 B 前因臂反馈超龄触发保护，HOLD 后仍有运动。主动写入 0，I14 未准入。

**[SYS0-R29](reports/SYS0_R29.md)**　隔离副本的单次 I14 把首次世界位置 RMS 从 43.60 降到 29.70 mm。三次同状态提前 HOLD 在 26–30 ms 采到越界。脚本 Agent 在活动会话内推进三次合法后继。原生启动与参考写入为 0，任意中断的全身停止净空仍缺证。

**[SYS0-R28](reports/SYS0_R28.md)**　原生整机自然保持 1 次，主动参考 0，首次位置 RMS 43.59 mm。安装版唯一所有者接隔离仿真副本，三对 +Z 10 mm 平均净抬升 7.37 mm。偏航辅助返回在末次 HOLD 前整秒位置达标 4/4，停止后全部离开。 下一项验证整机代次隔离的单次 I14 静态交接。

**[SYS0-R27](reports/SYS0_R27.md)**　同会话技能、脚本反馈、XR 托管及实测重算已有隔离物理证据。下一项聚焦原生静态初始化能否消除绝对端点偏差，保留原有验收。

**[SYS0-R26](reports/SYS0_R26.md)**　完成原生历史扫掠分解、隔离停止与后继配对、异步连续交接和反向复验。下一项只验证原生唯一所有者能否连续交接已选用参考，保留独立保护和原绝对任务。

**[SYS0-R25](reports/SYS0_R25.md)**　一次原生自然保持与 HOLD 全链通过，尾段出现约 50 mm 沉降。提前静力估算在该次预测到风险，跨工况仍有底座误差。下一项验证请求至稳定全过程的扫掠范围。

**[SYS0-R24](reports/SYS0_R24.md)**　隔离副本已建立多段技能与交接对照。原生入口因手部历史帧超龄闭锁。下一项只复验逐帧监督下的 OCS2 自然保持与完整 HOLD 确认。

**[SYS0-R23](reports/SYS0_R23.md)**　同步副本已获得相对位移和撤销后的物理对照。下一项优先做仅控臂两段相对触达的原生无硬件迁移配对，锁定离线标定，保留绝对误差和中途实测判定。原生资格尚未获得。

**[SYS0-R22](reports/SYS0_R22.md)**　共享停止后已封存。优先在无执行器环境配对测量原预热负载下从读钟到停止回执的完整延迟，验证延迟是否转移到外层调用。独占原生交付与新增动作的扫掠正界仍未获证。

**[SYS0-R21](reports/SYS0_R21.md)**　已定位首次校时导致的双路负源龄停机。下一项优先验证无执行器环境下的双时钟准入，保留共享保护。原生单点交付仍缺原所有者末检和停止净空证明。

**[SYS0-R20](reports/SYS0_R20.md)**　原生自然保持与 E002-Handoff 已完成。下一项实验只验证单点 I7 在双路监督提前生效时，能否获得覆盖交付和停止的合格机会。

**[SYS0-R19](reports/SYS0_R19.md)**　15 个历史预检点的共同入口为空。先只读核实原所有者初始化静态保持接口的同代许可与原几何交集，冻结控制器和原保护不变。

**[SYS0-R18 v2](reports/SYS0_R18_XR.md)**　已完成隔离技能交接研究。

The required path runs without a VLA or an external language model.

**Robot-Use Agent → Execution Harness → Parameterized Motion Skills → EEF / Base / Gripper References → Frozen MPC / WBC / RL Locomotion → Native Go2-X5 MuJoCo**

The research questions are motion feasibility, physical execution monitoring, verification of
effects, failure diagnosis, local motion recovery and high-level replanning. Keep the low-level
controller fixed when comparing these mechanisms. Preserve the original safety response.

| Phase | Status | Evidence or exit criterion |
| --- | --- | --- |
| P0 · Foundations | Complete | Environment, versioned protocols, tests and CI |
| P1 · Execution logic | Regression | [E001](reports/E001.md) matched mock cases, eight skills and bounded recovery |
| P2A · Headless physics | Regression | [Box drop](reports/P2A.md), gravity and contact |
| P2B · Simplified mobile arm | Regression | [E002](reports/E002.md) repeatable reach and the independent Studio sandbox |
| P2C · Native visualization | Local integration tested | [Studio](docs/STUDIO.md) displays a named native scene, telemetry and replay with source, simulation clock, TCP, base and policy reference |
| P3A · Native WBC qualification | **Partial** | [E003](reports/E003.md) startup and short hold pass. [R1](reports/E003_R1.md) found a missing HOLD acknowledgement, persistent tracking error and variable cold starts. [R2](reports/E003_R2.md) confirms that a key can be cleared before consumption and that bidirectional tracking remains unqualified. [S1](reports/E003_S1.md) retains batch for confirmation. [R3](reports/E003_R3.md) qualified the isolated candidate for static H0 only. [R4](reports/E003_R4.md) isolates the first-point overwrite offline. Retaining the previous reference removes geometric deviation in three replays. Restart semantics and the measured-origin limit still fail. RR diagnostics paused. World waiting, active cancellation and the rebinding matrix remain gated. Keep base and grasp skills gated |
| P3B · Non-VLA expert | **Blocked** | [E004 prerequisites](docs/protocols/E004_PLAN.md) known-pose pregrasp, approach, close, lift and continuous hold. Score directional movement separately |
| P3C · Parameterized skill library | Planned | [Evidence scopes](src/rua/harness/capabilities.py) tested with two synthetic adapters. Expose only qualified outcomes |
| P4A · Motion feasibility assessment | Planned | Predict feasibility from kinematics, contacts, dynamics and valid reference limits. Measure both false acceptance and false rejection |
| P4B · Physical execution monitoring | Active | [E005](reports/E005.md) simplified physics and read-only R3 HOLD evidence. Link live references to motion, slip, drift, stale feedback, tracking error and stop latency |
| P4C · Failure diagnosis and recovery | Active | [E002B replication and E005](reports/E005_reproduction.md) six paired policies in 18 simulated conditions. Separate perception, reference, execution and contact failures. Evaluate bounded local repairs and escalation |
| P5A · Multi-level agent interfaces | Planned | Compare goal, skill and trajectory requests under the same budgets. Replan from current observations |
| P5B · LLM / VLM integration | Later | Replace only the high-level planner or perception component with independent evaluation of each |
| P6 · Matched benchmark and ablations | Later | Predeclare paired seeds, perturbations, holdout layouts, cost, failures and single-factor ablations |
| Optional · Cross-policy evaluation | Independent | GR00T, SLA, other VLA and WAM providers can propose references through the same checks. No required model packages or training |

## Immediate decision

[SYS0-R17B](reports/SYS0_R17B.md) confirmed a stale JSON can arm while
disabled and reach the private solver on re-enable. Require the original
owner to reject old generations and confirm drain before reconsidering
native dispatch. Keep the native queue closed. Independent preview
and worker-exit checks cover private fixtures only.

## Earlier R17 decision

[SYS0-R17](reports/SYS0_R17.md) measured native protection in two cold starts.
One passed, the other stopped on stale feedback during synchronous preview.
The installed MPC carried an initial and renewed reference in isolation.
Validate independent preview and reception under the same safeguards,
then require an exclusive early lease, selected policy evidence and
confirmed cancellation before motion. Both native groups are closed.

## Earlier R16 decision

[SYS0-R16](reports/SYS0_R16.md) verified the existing receiver in an isolated
graph and traced the initial solver target to the first enabled EE sample.
Both recorded entry screens failed, so no native motion was sent.
Confirm the [handoff contract](docs/research/SYS0_R16_HANDOFF.md), source
freshness, initial ownership and stop receipts before qualifying continuous
reach and active cancellation. Keep contact tasks gated.

## Earlier R15 decision

[SYS0-R15](reports/SYS0_R15.md) restored a stale request to one native
unloaded gripper macro in P2-B. Both stale comparisons were ineligible.
In a separate cohort P3-B received one macro and stopped on feedback age
before any finger command. Both cohorts are closed. Leave P4 unused.
Prioritize [continuous WBC reference ownership and receipts](reports/SYS0_R15_reference.md)
before a bounded noncontact reach and active cancellation. Retain all safety
limits. Object handling remains gated.

## Earlier R14 decision

[SYS0-R14.2](reports/SYS0_R14.md) passed the development gate, two native
cold starts and a paired veto and release of the existing unloaded gripper
macro. Q-D suppressed the original call. Q-A invoked it once. All three
physical effects passed the 150 ms contract and every exit was clean.
Preserve the two earlier interrupted cohorts. Keep the 100 ms protection.
Next compare rejection of stale observations with one bounded reread.
Qualify pause compatibility independently. Reaching and object grasp remain gated.

## Earlier R13 decision

[SYS0-R13](reports/SYS0_R13.md) ran native X1 with the designated lifecycle.
The locomotion key was read 18 cycles before estimated GetUp completion.
Startup timed out before WBC. X2 and both macro trials are closed under the
original stop rule. Only a recording endpoint received the gated macro.
For a new campaign, verify a same-session GetUp completion receipt within the
original deadline before attempting standing qualification. Separately, retain
wall watchdog coverage during a pause and verify exclusive reference
installation, cancellation and stop on that build.
[Protocol](docs/protocols/SYS0_R13.md) · [Studio](docs/STUDIO.md)

## Earlier startup qualification

[SYS0-R12](reports/SYS0_R12.md) found paired states before the first measured
limit crossing in all four recorded startups. Three isolated sessions exercised
both subscriptions in WBC marker wait. The post-HOLD publication path is still
unqualified. Establish supported shutdown for that activity before two native
standing trials. Macro veto and admission then remain independent of the
paused reference interface. No online dual hold or grasp evidence is available.
[Protocol](docs/protocols/SYS0_R12.md) · [Studio](docs/STUDIO.md)

## Earlier handoff study

[SYS0-R11](reports/SYS0_R11.md) located the initial drop at or before the first
applied WBC arm command in four recorded startups. The later positive offset
remains above the 10 mm admission limit. Four private observation streams exercised
the installed manager with zero control publications. Verify shutdown with representative
EE activity and formal authority for a fixed dual reference during initialization.
Keep X2 and reach gated until their respective prerequisites hold.
[Protocol](docs/protocols/SYS0_R11.md) · [Studio](docs/STUDIO.md)

## Previous Expert evidence

[SYS0-R10](reports/SYS0_R10.md) ran the pinned Expert numerical methods through 131
synthetic decisions. Across four recorded WBC prefixes the old binding reduced the first
interval to 0.0059 mm while the initial measured gap remained over 32 mm. All eight
shadow proposals failed the unchanged 10 mm check. Two isolated measurement clients
shut down cleanly. The installed planner can publish holds even before reference enable.
Verify output isolation and same-provider teardown independently of initial reference
alignment and consumption. Keep motion and loaded testing closed.
[Offline verification](docs/protocols/SYS0_R10.md) · [Studio](docs/STUDIO.md)

## Previous dispatch evidence

[SYS0-R9](reports/SYS0_R9.md) recorded zero native macro calls. The original outer
dispatch delivered one request to an isolated recorder with a valid permit and zero
after revocation. A crash after intent left one request undelivered. Three measured
subscription runs covered real message takes. X1 still lacks evidence of a supported
teardown path that isolates the suspect step on the installed provider under active
traffic. Keep X2, Q0 and P0 closed until that evidence and the shared guards are verified.
[Protocol](docs/protocols/SYS0_R9.md) · [Evidence request](reports/SYS0_R9/maintenance.md) · [Studio](docs/STUDIO.md)

## Previous permit evidence

[SYS0-R8](reports/SYS0_R8.md) verified one-use external permits at a recording-only
receiver. The installed batch owns its internal open, close and reopen. Four isolated
lifecycle diagnostics did not reproduce the historical subscription fault. X0 remains
blocked, with no full simulations or native interventions. Request a supported,
independently verified shutdown path before qualifying a whole-macro entry and
pre-dispatch veto. Keep receipt uncertainty and common-source sensor errors explicit.
[Protocol](docs/protocols/SYS0_R8.md) · [Boundary](reports/SYS0_R8/boundary.md) · [Incident](reports/SYS0_R8/exit_diagnosis.md)

## Previous handoff evidence

[SYS0-R7](reports/SYS0_R7.md) is closed for offline review. Three historical
WBC-supported starts completed the original unloaded finger sequence. All three
closes were cut short by the next command before the 200 ms research window.
Only the final reopen permits a paired comparison. Neither judge reported an
out-of-range aperture on those three declarations. The current composite API
controls the intermediate actions internally. New native starts remain blocked
by a shutdown exception inside a mandatory trajectory node. Preserve the
original safety result. Require a verified exit path before a new X0 and Q0.
[Protocol](docs/protocols/SYS0_R7.md) · [Incident](reports/SYS0_R7/maintenance.md) · [Replay](docs/STUDIO.md)

## Previous WBC baseline

[SYS0-R6 v2](reports/SYS0_R6_WBC.md) uses the existing frozen WBC service as the only
online motion provider. The previous IK queue is retired. Across 22 isolated starts
the harness rejected four invalid reach requests before dispatch. Nine unloaded finger
events settled. Ten held-out runs delivered a fresh stance observation. The reread
group closed after an exit error, leaving no qualified stale pair. Check provider
reference continuity, cold-start geometry and clean shutdown before admitting motion.
Active cancellation, table work and load handling remain blocked.
[Admission](docs/protocols/SYS0_R6_WBC.md) · [Confirmation](docs/protocols/SYS0_R6_CONFIRM.md) · [Studio](docs/STUDIO.md)

## Earlier experiments

[SYS0-R5](reports/SYS0_R5.md) demonstrated exclusive arm handoff under native
RL stance in isolated MuJoCo. B v2 passed Q0. All three endpoint pairs were
within tolerance, but one control interval spanned 22 ms of simulated time
against the 20 ms limit. This cohort is closed. Its timing and HOME clearance issues remain recorded. The terminal-only A candidate failed offline. No Q2
motion, station reach, dry run or grasp was admitted.
[Replay](docs/STUDIO.md) · [Admission](docs/protocols/SYS0_R5.md)

[SYS0-R4](reports/SYS0_R4.md) completed one isolated stationary pilot with twice
the running position weight. It held for four seconds. The measured first point
remained 19.04 mm from the previous reference, over 10 mm, with 9.35 degrees of
rotation error. The pilot is closed. Keep original A. Offline station 1 passed
the three geometric paths after a 4 mm wrist retreat. Detached squeeze remained
supported. No native reach, grasp, loaded waiting or placement was attempted.
The separate terminal position comparison is documented in R5.
[Replay](docs/STUDIO.md) · [Admission](docs/protocols/SYS0_R4.md)

[SYS0-R2](reports/SYS0_R2.md) completed two unloaded preflights and three scheduled
cold-start pairs. Retaining the last HOME target preserved the support effort lost
in [R1](reports/SYS0_R1.md). Descent before adoption fell, but descent immediately
after adoption grew. The final error remains near 33 mm. One pair exceeded the
pre-treatment position limit and each arm passed only one of three restart comparisons.
Keep A as the default, the controller and R3 mailbox frozen, and RR paused.
[SYS0-R3](reports/SYS0_R3.md) exercised feedback reach offline and evaluated the installed
OCS2 objective at two recorded snapshots. Continuous first points exceeded 10 mm in all
three A confirmations. The planner rewrites the first point and violates the envelope at
50 ms. C and F remain unqualified. Preserve the current entry policy and keep the skill
unregistered. Any single-factor cost intervention requires separate authorization.
Do not advance to loaded grasp, placement, ten cold starts or H0–H2 trials until the
[qualification requirements](docs/protocols/NATIVE_SYS0.md) hold. Directed motion needs
separate G evidence. The future-aware handoff study remains at design stage.

E005-R1 is auxiliary. The separate research/e005-r1-ablation worktree records paired
terminal verification and one shared repair on simplified physics. No native performance
claim follows from that comparison. Preserve historical results, assets and daily launchers.
