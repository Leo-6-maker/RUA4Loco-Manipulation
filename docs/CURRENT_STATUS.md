# 当前状态

> **当前交办 · SYS0-R18**　[本机 Codex 入口](plans/SYS0_R18_REFERENCE_REVOCATION.md) · [R17B 审核与源码探针](research/SYS0_R18_R17B_REVIEW.md) · [验收协议](protocols/SYS0_R18_VALIDATION.md) · [队列](plans/SYS0_R18_QUEUE.json) · [判别用例](plans/SYS0_R18_CASES.json)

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
