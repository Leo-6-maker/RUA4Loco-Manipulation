# 当前状态 · 2026-12-26

[研究交接](../HANDOFF.md) · [C01 独立审计](../reports/SYS0_R34_AUDIT.md) · [历史记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/docs/CURRENT_STATUS.md)

main 包含 R34 的完整公开研究树和历史 CPU 回归。R33 已在专用仿真中完成跨工位携物。R34 原协议 404 条已复核。相同 G1 技能下，平行真值 B1 与 H1 均交付 48/48。带噪严格截止 30/36 对 25/36。H1 避开了一些无效路线，尚未证明所有被拒状态物理不可恢复。未验证安装版完整双桌任务、通用 Runtime 跨场景可靠性或真机。

## R35 收尾与 R36 联合计划

[末轮裁决](../reports/SYS0_R35_CLOSEOUT_REVIEW.md) · [有效任务书和权限](../NEXT.md) · [联合试点](plans/R36_JOINT.md)

[A2-CF](../reports/SYS0_R35_A2_RESULTS.md) 的 4 个域内状态 ARM 与 BASE 按时物理交付 4/4 对 3/4，可信交付 3/4 对 2/4。A0/A1 的 25 格补核未翻转主结论。T1-S2 筛查已结束，14 条 T1_in，0 条 T1_out。[A3](plans/R35A_CLOSEOUT.md)仅对 03、05 共 8 格有条件一次启动。

[B3、G3](../reports/SYS0_R35_B_RESULTS.md)的同步公共通路验收通过，异步收益限于 XR +40 ms 的完整验收。B4.1/4.2 的三对物理首差均早于首次竞争提议。[B4.3](plans/R35B_CLOSEOUT.md)固定 12 格已获单次许可。A3 与 B4.3 均无补跑，授权不等于实验完成。R36 先做五组离线接口和决策，试点尚无物理许可。

## 早期 E003 基线记录

**主线为原生 Go2-X5 非 VLA 参数化运动技能。** [路线图](../ROADMAP.md) · [架构](ARCHITECTURE.md) · [复现步骤](START_HERE.md) · [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

- [Expert 复用审计](research/EXPERT_REUSE_AUDIT.md)核对两份历史提交。原专家原生抓持、抬升、保持 8/8，综合移动成功 7/8。历史执行版本与本机原生三件套摘要不同。未复现历史 Teacher。
- **P2C** 已在本机核对 MJCF、关节名、机身、IMU、安装座及 TCP。Windows [Studio](STUDIO.md) 已测试独立模型预览、在线仿真状态、求解器目标与实测轨迹、回放和简化 Playground。仅 WSL 原生进程负责物理积分。
- **P3A / [E003](../reports/E003.md)** 共五次本机纯仿真运行。A 启动和 B 短时保持通过。C 绝对跟踪 RMS 29.49 mm，未达到 10 mm。D 无可动夹爪。E 取消与末秒关节保持通过，世界 TCP 未锁定。F 冷启动对比通过，进程内原子复位未验证。G 已匹配显式底座参考，方向进度未过线，上层速度命令未验证。
- **P3B / [E004](protocols/E004_PLAN.md)** 尚未执行。先核查世界参考首点绑定和静态偏差、HOLD 的世界系运动，核实可用的原生夹爪与独立接收器。保留所有失败、停止条件和阈值。
- P0–P2B 保留为回归。[E001](../reports/E001.md) 45 对共 90 回合回放一致。[E002](../reports/E002.md) 10 个简化触达均过 15 mm 阈值。[P2A](../reports/P2A.md) 保留下落接触与可选渲染自检。简化抓放演示仍仅供调试。
- 不涉及真机、外部 LLM、VLA 训练或大型模型安装。外部实验室源码、控制资产和完整运行记录仅留本机。代码授权范围尚未确定。
