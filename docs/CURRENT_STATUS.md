# 当前状态

**主线为原生 Go2-X5 非 VLA 参数化运动技能。** [路线图](../ROADMAP.md) · [架构](ARCHITECTURE.md) · [复现步骤](START_HERE.md) · [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

- **P3A / [E003-R2](../reports/E003_R2.md)** 15 次确认，14 次完整，1 次 B 超限。H0 和 E2 各 3 次达到条件，M0、Z+、Z− 无完整跟踪通过。HOLD 后仍有 54–61 mm 世界位移，冷启动仅 50/91 对通过。禁止把末秒稳定用作携物锁定。下一步先以 H0 单因素验证输入交接修复。
- **桌面入口** [原生观察](STUDIO.md) 空闲显示 Go2-X5。DEMO 单次播放经过验证的 WBC 记录，默认回放分类仅显示原生记录。简化小车需要手动选择。
- **[Studio S0 / S1](../reports/E003_S1.md)** Windows 可空闲、固定来源、定位原生事件、对照 TCP、标注和单独回放。正式采集默认 batch。S1 的 b7256cda 直接记录到 HOLD 键在消费前被清除，禁止将其解释为 Windows 因果效应。[D3](research/E003_D3.md) 仅合成格式验证。G2、正式交接与 E004 继续阻塞。
- [Expert 复用审计](research/EXPERT_REUSE_AUDIT.md)核对两份历史提交。原专家原生抓持、抬升、保持 8/8，综合移动成功 7/8。历史执行版本与本机原生三件套摘要不同。未复现历史 Teacher。
- **P2C** 已在本机核对 MJCF、关节名、机身、IMU、安装座及 TCP。Windows [Studio](STUDIO.md) 已测试独立模型预览、在线仿真状态、求解器目标与实测轨迹、回放和简化 Playground。仅 WSL 原生进程负责物理积分。
- **P3A / [E003-R1](../reports/E003_R1.md)** 旧记录 40/40 摘要一致。新试验 5 次预检尝试、12 次确认尝试。实测锚定的 C2 三次绝对 RMS 10.62–10.75 mm，均超 10 mm。H0 / E2 切换后 TCP 净移均值 56.31 / 55.55 mm。一次确认组 M0 未收到 HOLD 且应用仍继续，冷启动一致性也未普遍通过。优先确认切换请求和实际应用，再查关节偏差。G2 和 [D2](research/E003_D2.md) 阻塞。[无接触交接](protocols/FUTURE_AWARE_HANDOFF.md) 仅为候选。
- **P3A / [E003](../reports/E003.md)** 共五次本机纯仿真运行。A 启动和 B 短时保持通过。C 绝对跟踪 RMS 29.49 mm，未达到 10 mm。D 无可动夹爪。E 取消与末秒关节保持通过，世界 TCP 未锁定。F 冷启动对比通过，进程内原子复位未验证。G 已匹配显式底座参考，方向进度未过线，上层速度命令未验证。
- **P3B / [E004](protocols/E004_PLAN.md)** 尚未执行。先核查世界参考首点绑定和静态偏差、HOLD 的世界系运动，核实可用的原生夹爪与独立接收器。保留所有失败、停止条件和阈值。
- P0–P2B 保留为回归。[E001](../reports/E001.md) 45 对共 90 回合回放一致。[E002](../reports/E002.md) 10 个简化触达均过 15 mm 阈值。[P2A](../reports/P2A.md) 保留下落接触与可选渲染自检。简化抓放演示仍仅供调试。
- 不涉及真机、外部 LLM、VLA 训练或大型模型安装。外部实验室源码、控制资产和完整运行记录仅留本机。代码授权范围尚未确定。
