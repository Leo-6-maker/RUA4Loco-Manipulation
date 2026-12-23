# 当前状态

> **当前交办 · SYS0-R10**　[本地开发计划](plans/SYS0_R10_LOCAL_EXPERT.md) · [历史源码和结果](research/SYS0_R10_EXPERT_TRACE.md) · [验证协议](protocols/SYS0_R10_VALIDATION.md) · [队列](plans/SYS0_R10_QUEUE.json) · [固定探针](plans/SYS0_R10_FIXTURES.json)。本分支发布研究计划与离线核对结果，未运行本机 R10 原生活动。

按本机 R9 摘要，实际外层调用位置已接入许可，八项无执行器对照已做，三次有效流量退出诊断未复现历史异常。新增原生宏调用零次。R9 代码及原始记录保留在本机。先用已有资源复算历史 Expert，并单独验证退出路径。当前在线上限仍是通过资格后调用既有完整空载双指宏。旧队列不重启。

## 以下为远端已发布的历史基线

**主线为原生 Go2-X5 非 VLA 参数化运动技能。** [路线图](../ROADMAP.md) · [架构](ARCHITECTURE.md) · [复现步骤](START_HERE.md) · [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml)

- [Expert 复用审计](research/EXPERT_REUSE_AUDIT.md)核对两份历史提交。原专家原生抓持、抬升、保持 8/8，综合移动成功 7/8。历史执行版本与本机原生三件套摘要不同。未复现历史 Teacher。
- **P2C** 已在本机核对 MJCF、关节名、机身、IMU、安装座及 TCP。Windows [Studio](STUDIO.md) 已测试独立模型预览、在线仿真状态、求解器目标与实测轨迹、回放和简化 Playground。仅 WSL 原生进程负责物理积分。
- **P3A / [E003](../reports/E003.md)** 共五次本机纯仿真运行。A 启动和 B 短时保持通过。C 绝对跟踪 RMS 29.49 mm，未达到 10 mm。D 无可动夹爪。E 取消与末秒关节保持通过，世界 TCP 未锁定。F 冷启动对比通过，进程内原子复位未验证。G 已匹配显式底座参考，方向进度未过线，上层速度命令未验证。
- **P3B / [E004](protocols/E004_PLAN.md)** 尚未执行。先核查世界参考首点绑定和静态偏差、HOLD 的世界系运动，核实可用的原生夹爪与独立接收器。保留所有失败、停止条件和阈值。
- P0–P2B 保留为回归。[E001](../reports/E001.md) 45 对共 90 回合回放一致。[E002](../reports/E002.md) 10 个简化触达均过 15 mm 阈值。[P2A](../reports/P2A.md) 保留下落接触与可选渲染自检。简化抓放演示仍仅供调试。
- 不涉及真机、外部 LLM、VLA 训练或大型模型安装。外部实验室源码、控制资产和完整运行记录仅留本机。代码授权范围尚未确定。
