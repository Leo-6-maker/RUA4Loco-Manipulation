# 当前状态 · 2026-12-26

[研究交接](../HANDOFF.md) · [C01 独立审计](../reports/SYS0_R34_AUDIT.md) · [历史记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/docs/CURRENT_STATUS.md)

main 包含 R34 的完整公开研究树和历史 CPU 回归。R33 已在专用仿真中完成跨工位携物。R34 原协议 404 条已复核。相同 G1 技能下，平行真值 B1 与 H1 均交付 48/48。带噪严格截止 30/36 对 25/36。H1 避开了一些无效路线，尚未证明所有被拒状态物理不可恢复。未验证安装版完整双桌任务、通用 Runtime 跨场景可靠性或真机。

## R35 结果复核与下一步

[B3 和 G3 独立复算](../reports/SYS0_R35_B_RESULTS.md) · [联合条件](../NEXT.md#joint-g3) · [agy](plans/R35A_T1_REVIEWED.md) · [Codex](plans/R35B_CONTACT.md)

A 的自然恢复 0/15，桌面 HOLD 保持支撑 15/15，平均少走 0.186 m。F3 s5 的机身系真值横向偏移为 +168.0412 mm，已撤回噪声跨界解释。[最新 A2 筛查](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/reports/r35a/a2_screen/A2_SCREEN_REPORT.md)提交了 36 条前缀，入选 7/12，T1 两层均为空。后续 [A2-CF 25 格复审](../reports/SYS0_R35_A2_RESULTS.md)限定通过。3 例域外 BASE 均未达标，4 例域内 ARM 和 BASE 分别物理达标 4/4 与 3/4、按时可信交付 3/4 与 2/4。原始事件、截止应用与声明还需补核。修订版 T1-S2 仅有条件放行 16 条前缀。

B 的[历史公共接口](../reports/SYS0_R35_FOLLOWUP_REVIEW.md)双窗达标 8/8，完整验收 6/8，原始分数不变。B3.1 新实验物理交付和按时可信声明均为两组 12/12，完整验收从 9/12 到 12/12，改善仅在 XR +40 ms。Direct 未出现基线冲突。G3 的 12 项分配目标、8 个公共格和 84 项规范化比较均通过。旧许可均已消费。B4 从 24 次闭爪与 F2 重抓的原始轨迹开始，暂不启动新仿真。各技术分支未合并。

## 早期 E003 基线记录

**主线为原生 Go2-X5 非 VLA 参数化运动技能。** [路线图](../ROADMAP.md) · [架构](ARCHITECTURE.md) · [复现步骤](START_HERE.md) · [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

- [Expert 复用审计](research/EXPERT_REUSE_AUDIT.md)核对两份历史提交。原专家原生抓持、抬升、保持 8/8，综合移动成功 7/8。历史执行版本与本机原生三件套摘要不同。未复现历史 Teacher。
- **P2C** 已在本机核对 MJCF、关节名、机身、IMU、安装座及 TCP。Windows [Studio](STUDIO.md) 已测试独立模型预览、在线仿真状态、求解器目标与实测轨迹、回放和简化 Playground。仅 WSL 原生进程负责物理积分。
- **P3A / [E003](../reports/E003.md)** 共五次本机纯仿真运行。A 启动和 B 短时保持通过。C 绝对跟踪 RMS 29.49 mm，未达到 10 mm。D 无可动夹爪。E 取消与末秒关节保持通过，世界 TCP 未锁定。F 冷启动对比通过，进程内原子复位未验证。G 已匹配显式底座参考，方向进度未过线，上层速度命令未验证。
- **P3B / [E004](protocols/E004_PLAN.md)** 尚未执行。先核查世界参考首点绑定和静态偏差、HOLD 的世界系运动，核实可用的原生夹爪与独立接收器。保留所有失败、停止条件和阈值。
- P0–P2B 保留为回归。[E001](../reports/E001.md) 45 对共 90 回合回放一致。[E002](../reports/E002.md) 10 个简化触达均过 15 mm 阈值。[P2A](../reports/P2A.md) 保留下落接触与可选渲染自检。简化抓放演示仍仅供调试。
- 不涉及真机、外部 LLM、VLA 训练或大型模型安装。外部实验室源码、控制资产和完整运行记录仅留本机。代码授权范围尚未确定。
