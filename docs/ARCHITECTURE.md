# RUA 技术架构

> [R10 研究边界](plans/SYS0_R10_LOCAL_EXPERT.md)　历史 Expert 通过只读适配器提出运动参考并离线评分。进程管理、参考绑定和控制器执行分别验证。在线阶段继承 [R9 研究边界](plans/SYS0_R9_MACRO_DISPATCH.md)　下图的 Sys0 与既有技能提供者冻结。RUA 只通过已经支持的技能或参考接口调用，运行配置在组间一致。新的研究代码位于适配、证据、监测、核验、恢复与 Agent 反馈层。下列“当前实现”描述公开基线。R9 仅对已有完整双指复合技能的外部调用核发许可。内部三步属于原提供者。分开记录进程启动、许可、调用、实收、效果和退出。原生安全退出始终独立于研究许可。

当前主线使用参数化运动技能。Agent 可以是脚本。P2C / E003 已经接入原生数据和有限测试，通用原生技能适配器仍需资格验证。

```mermaid
flowchart TD
  A[Robot-Use Agent] -->|SkillRequest| H[Execution Harness]
  H --> P[Parameterized Motion Skills]
  O[Optional Skill Provider] -.-> R
  P --> R[EEF / Base / Gripper References]
  R --> G[Feasibility and native guards]
  G --> C[Frozen MPC / WBC / RL locomotion]
  C --> S[Go2-X5 MuJoCo]
  S -->|observations| H
  H -->|verified effects or failure evidence| A
  S -->|independent state| E[Physical evaluator]
  S -->|read-only snapshots| D[Live and Replay]
  H --> T[Events and budgets]
  E --> T
```

## 当前实现及边界

- [核心类型](../src/rua/core/types.py)、[后端协议](../src/rua/backends/base.py)与[执行层](../src/rua/harness/runtime.py)不导入 ROS、MuJoCo 或模型包。每个实例只接收一个在途命令。已有 E001 Mock 与 E002 简化模型保留。Studio 独立测试只操作简化实例。
- [E003 启动器](../scripts/run_e003.py)使用独立进程和固定的试验轨迹，未把未通过的原生能力注册为通用技能。WSL 原生仿真器独占积分与控制，Windows 不发原生命令。原工作区的 WBC、MPC 和 RL 参数保留。
- 后续参数化技能声明目标、单位、坐标系、参考起点、速度、加速度、容差、超时、前置条件与控制权。Provider 只能提议参考。检查和评分独立。GR00T、SLA、VLA、WAM 和外部大模型均可缺席。
- 当前调用链在脚本内同步编排，原生控制进程独立运行。高层重规划不能阻塞底层更新。启动、重试、取消和停止共用预算。原生安全停机立即结束回合。已有 Mock 的脚本重规划从观测开始，不复位环境。

## 状态与时钟

公开位姿为世界系米、右手坐标、xyzw 四元数。原始 MuJoCo qpos 保持自由关节 wxyz。MuJoCo 的 base_link、IMU 站点、安装座 x5_base_link 和末端 x5_ee 分别记录。MPC 的 base 是安装座，不能用里程计消息的 child_frame_id 猜测坐标原点。映射与实际测量见 [E003](../reports/E003.md)。

[观测构建](../scripts/native/build_probe.py)在外部目录生成仿真器观测副本，使用原构建选项和依赖。只在已有控制锁内记录 qpos、仿真时间、单调时刻与计数器。官方二进制及本机控制源码不写回。仿真进程在 Xvfb 中使用原图形循环，桌面无须显示该窗口。

[状态适配](../src/rua/studio/native_stream.py)按单调时间合并已收到的 ROS 消息。用求解器策略携带的目标窗口和当时最近的控制器时钟插值得到 desired。超过新鲜度限制或离开 WBC 时不画目标。actual 来自同一场景快照的 FK。控制器 FK 另存，避免混淆。时钟包括仿真秒、控制器秒和本机单调秒。不能用渲染帧率代替任一控制频率。

模型预览使用 WSL 提供的 MJCF 初始姿态，明确标记 MODEL。Windows 校验场景摘要、关节顺序和 TCP 一致性，只对显示副本执行 FK。Live 丢弃过时显示帧，Replay 读取本机轨迹，不重新积分。原始日志独立于显示采样。该路径仅覆盖带观测适配的 E003 进程。

## 证据和恢复

| 层次 | 可以据此声明的内容 |
| --- | --- |
| 请求、接受、执行结束 | 只描述程序或接口状态 |
| 规划器收件与发布 | 已看到原生接收记录或目标窗口 |
| 策略与应用计数 | 窗口进入求解器输出，有仿真器使用命令的证据。缺少唯一策略 ID 时不做逐周期归因 |
| Physical outcome | 从实测接触、位姿变化、连续保持和独立阈值评分。E003 无可动手指 |
| Recovery / replan | 根据首个失败、剩余预算和实际状态决定有界修复或上报，不以复位替代恢复 |

Oracle 物体位姿、接触与物体真值只向声明的 Oracle 实验或独立评分器开放。E001、
E002、原生仿真和历史 Expert 证据分开归档。不得把理想状态结果外推到感知或真机。
