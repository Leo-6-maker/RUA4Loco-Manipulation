# 当前状态 · 2027-01-01

[研究交接](../HANDOFF.md) · [C01 独立审计](../reports/SYS0_R34_AUDIT.md) · [历史记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/docs/CURRENT_STATUS.md)

main 已整合 R35–R42-B 研究树和无动作语言接口，保留 R34 CPU 回归。[版本索引](history/R35_R42_REFS.md)可定位每条旧分支。R33 已在专用仿真中完成跨工位携物。R34 原协议 404 条已复核。相同 G1 技能下，平行真值 B1 与 H1 均交付 48/48。带噪严格截止 30/36 对 25/36。H1 避开了一些无效路线，尚未证明所有被拒状态物理不可恢复。未验证安装版完整双桌任务、通用 Runtime 跨场景可靠性或真机。

## R36–R42

[R36 J1 复审](../reports/SYS0_R36_J1_REVIEW.md)确认 160 格中 22 格启动，21 格安全交付，1 格触发保护，138 格未启动。许可已消费，永久停批。尚无联合方案提高物理交付率的证据。

[R37 主审复核](../reports/SYS0_R37_REVIEW.md)确认 49 次启动，32 已证交付、16 未知、1 次首抓保护。D 开发组 C2 为 6/8，C3 为 5/8。V 前四区组中 C3 没有额外干预，第 17 格保护停批。剩余 79 格不再启动。

[R38 主审复核](../reports/SYS0_R38_REVIEW.md)确认 22 格启动、21 格完整、19 次安全交付。已知救回和退化均为 0。NR03 在首次抓取前技术中断，整格未知，STOP 维持。

[R39](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/bbeffdefffb93abc5ad9198b2e4c23d9a751e219/reports/r39/REPORT.md) 在 G0 第五格原生保护后停批。2 次交付，103 格未启动。主比较没有运行。

[R40 复审](../reports/SYS0_R40_REVIEW.md)核对 agy 的 130 格账本。40H2 从 15/20 到 18/20。H2 与 A1 探索合并从 21/28 到 26/28，6 胜 1 负，配对 p=0.125。安全性显著结论不成立。仍需原机逐案复核。

[R41 主审复核](../reports/SYS0_R41_REVIEW.md)确认 A 在第 5 格保护，B 的 C 在第 102 格保护。已知 51 对交付 39→46，p=0.0654。SL 15 对交付 5→13，其余 36 对 34→33。SL 40 ms 的实退与验收仍均为 1/6 对 1/6。旧批关闭，Q 仅作探索。

[R42-A](../reports/r42a/REPORT.md) 和 [R42-B](../reports/r42b/REPORT.md) 均已停批。B 的 C 组 64 对 SL 安全交付 25→39，实退并交付 17→29，联合验收 14→21。物理交付配对 p=0.00258，联合终点 p=0.0923。第 251 格发生截止竞态，后续未运行。

## R43、R44 已关闭，R45 夜间接手

[R43 勘误](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/REPORT.md)记录 240 格正式实验和 1 次启动中断。修订后 C 的 SL 交付为 B 21/64、R2 36/64。另一个 M 组的 V 与 R2 交付为 18/32、17/32，联合验收为 12/32、16/32。原 X 未开。R2 仍为候选，禁止续跑。

[R44 结果](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/REPORT.md)报告高难 SL 新样本中，V 相对 B 的 42 秒安全交付从 51/144 提升至 88/144。R2 与 V 的 143 个已知对各交付 87 次，联合验收从 51 增至 75。未达到预设物理非劣门槛，V 仍为正式基线。R44 在同步诊断首格技术中断后停批，原件和 STOP 保留。

[R45 预锁](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/reports/r45/PRELOCK_AUDIT.md)已提交，P 不得直接执行。[夜间任务书](plans/R45_AGY_OVERNIGHT.md)授权 agy 修复运行器、离线验收、锁定执行 SHA 及回执后，在原机隔离仿真中对照 V、两次封顶和进展感知早闭。M 288 格、T 60 格、D 诊断至多 64 格，均为上限。2027 年 1 月 2 日 09:00 JST 结束。[语言决策试点](../reports/rua_llm/REPORT.md)仍限离线。

## R35 结项与 R36 G1

[主审核验](../reports/SYS0_R35_RESULTS_R36_G0.md) · [当前分工与权限](../NEXT.md) · [联合协议](plans/R36_JOINT.md)

[A2-CF](../reports/SYS0_R35_A2_RESULTS.md)域内 4 态 ARM 与 BASE 按时物理交付 4/4 对 3/4，可信交付 3/4 对 2/4。A3 两个临界域内状态均已由 H1 放行，ARM 和 BASE 物理各 2/2，可信 1/2 对 0/2。两态未检验域外拒绝。

[B3、G3](../reports/SYS0_R35_B_RESULTS.md)的同步保真和异步 XR 验收结果保留。B4.3 六对完整验收 2/6 对 6/6，物理均 6/6。两项末轮许可均已消费。R36-A 真实选择器与 B 公共执行器已分别交付。原 J1 历史任务见[旧任务书](plans/R36_NIGHT.md)。

## 早期 E003 基线记录

**主线为原生 Go2-X5 非 VLA 参数化运动技能。** [路线图](../ROADMAP.md) · [架构](ARCHITECTURE.md) · [复现步骤](START_HERE.md) · [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

- [Expert 复用审计](research/EXPERT_REUSE_AUDIT.md)核对两份历史提交。原专家原生抓持、抬升、保持 8/8，综合移动成功 7/8。历史执行版本与本机原生三件套摘要不同。未复现历史 Teacher。
- **P2C** 已在本机核对 MJCF、关节名、机身、IMU、安装座及 TCP。Windows [Studio](STUDIO.md) 已测试独立模型预览、在线仿真状态、求解器目标与实测轨迹、回放和简化 Playground。仅 WSL 原生进程负责物理积分。
- **P3A / [E003](../reports/E003.md)** 共五次本机纯仿真运行。A 启动和 B 短时保持通过。C 绝对跟踪 RMS 29.49 mm，未达到 10 mm。D 无可动夹爪。E 取消与末秒关节保持通过，世界 TCP 未锁定。F 冷启动对比通过，进程内原子复位未验证。G 已匹配显式底座参考，方向进度未过线，上层速度命令未验证。
- **P3B / [E004](protocols/E004_PLAN.md)** 尚未执行。先核查世界参考首点绑定和静态偏差、HOLD 的世界系运动，核实可用的原生夹爪与独立接收器。保留所有失败、停止条件和阈值。
- P0–P2B 保留为回归。[E001](../reports/E001.md) 45 对共 90 回合回放一致。[E002](../reports/E002.md) 10 个简化触达均过 15 mm 阈值。[P2A](../reports/P2A.md) 保留下落接触与可选渲染自检。简化抓放演示仍仅供调试。
- 不涉及真机、外部 LLM、VLA 训练或大型模型安装。外部实验室源码、控制资产和完整运行记录仅留本机。代码授权范围尚未确定。
