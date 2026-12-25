# RUA 技术架构

> [R29 自主执行 SOP](plans/SYS0_R29_WORK_ORDER.md) · [物理审核](research/SYS0_R29_R28_PHYSICS_REVIEW.md) · [任务判据](protocols/SYS0_R29_METRICS.md)

R29 提议将目标位置、允许的方向自由度、工具几何、维持条件和释放要求写入任务合同。执行端区分原所有者交付、策略实际选用、驱动应用与世界系物理效果。每次后继独立核对代次、在途和当前物理资格。会话终止使依赖该会话的后继资格失效，已经完成的历史动作仍保留。

> [R27 自主执行 SOP](plans/SYS0_R27_WORK_ORDER.md) · [会话与任务指标](protocols/SYS0_R27_METRICS.md)

R27 目标架构让 Agent 通过统一的技能接口读取能力和状态、提交请求并核实物理效果。正常连续动作可在同一有效控制会话中完成，每项新技能仍须独立授权和消费前复核。等待期间由本地监督负责反馈与停止。意图变更时核实已释放的旧动作，真正释放控制权后重新观测和准入。脚本、XR 托管和在线模型的证据分开记录。

> [R22 自主任务书](plans/SYS0_R22_WORK_ORDER.md) · [双时钟与交接判据](protocols/SYS0_R22_GATES.md)

业务启动前核对当前实例的同步证据。运行期两路源龄和独立保护持续有效，时钟资格失效可否决任务。原唯一所有者在首次和续发的最终交付点重新核实本代许可与观测。启动预算先记账，未决操作先核对。任务队列没有控制权限，不能替代实装判据。

> [R21 任务书](plans/SYS0_R21_WORK_ORDER.md) · [提前监督与单点目标](protocols/SYS0_R21_EARLY_GUARD.md)

独立监督先于业务决策工作，按本代有效臂与底座信号签发准入。原生参考所有者对首次及刷新交付核对来源、撤销、缓存、观测和实际维度。N 与 I7 使用相同监督；评分器分别计算对原 reset 锚与实际安装目标的误差。原生能力以真实记录为准。

> [R20 任务书](plans/SYS0_R20_WORK_ORDER.md) · [静态交接协议](protocols/SYS0_R20_SIMULATION.md)

R20 固定脚本、XC 撤销核心、XD 必需的在途证据、原唯一参考所有者和冻结 WBC/MPC/RL。静态初始化与运动申请分开授权。新仿真先观测实际目标和应用，再按原标准评分。R19 判断器继续做独立影子比较。简化物理对照复用相同意图逻辑，单独记分。

> [R19 任务书](plans/SYS0_R19_WORK_ORDER.md) · [准入实验协议](protocols/SYS0_R19_ADMISSION.md)

R19 在本机 R18 应用旁增加只读判断与独立评分。XR 管理上层任务，XC 保留所有者撤销。共同前提检查授权与在途证据，S0–S3 在同一可见前缀上评估状态。评分器独立读取来源与合同。裁剪组无控制输出，实验 ID、后续帧和评分标签不能输入判断器。R19 当轮不接通整机。

> [R18 v2 系统边界](research/XR_RUA_SKILL_HANDOFF_ROADMAP.md) · [对照协议](protocols/SYS0_R18_XR_COMPARISON.md) · [历史执行入口](plans/SYS0_R18_XR_HANDOFF.md)

### 拟验证的调用路径

```mermaid
flowchart TD
    A["脚本 Agent，后续可接 XR Brain"] --> B["XR Worker / IPC / Gateway"]
    B --> C["RAP 技能适配器"]
    C --> D["RUA Execution Harness"]
    A -.->|分试次直连对照| D
    D --> E["唯一参考所有者"]
    E --> F["冻结 MPC"]
    F -.->|条件式原生仿真| G["WBC / RL 与 Go2-X5"]
    G -.-> H["独立效果评分"]
    F --> I["在线证据与反馈保护"]
    G -.-> I
    I --> D
```

XR 持有任务与设备租约，本方管理技能请求与后继条件，最终参考所有者串行处理绑定、提交与撤销。实际保护独立于 Agent 和业务阻塞。事后标签不得回流。R18 本机摘要报告托管合成与隔离求解器子集已接通。真实策略选用及物理作用仍待核实。

> [原 R18 设计任务](plans/SYS0_R18_REFERENCE_REVOCATION.md)　核心 Harness 管理请求、取消、结果和后继许可。适配器核对来源、代次和反馈时效。原参考所有者才可确认旧意图已失效。求解器目标、实选、应用和物理停止各有独立证据。[审核](research/SYS0_R18_R17B_REVIEW.md)列出已知缺口。这是待验证的设计，不能据此登记原生能力。

> [R16 研究边界](plans/SYS0_R16_NATIVE_REACH.md)　核心 Harness 处理资格、许可、反馈、撤销和结果。运行适配器负责原生时钟、所有权、消息证据和连续参考。原生保护独立于技能调用，业务阻塞不能阻止停止。分开记录上层快照、两路控制反馈和反向命令应用。仅允许经过资格验证的空载仿真入口，冻结 Sys0 和全部保护。下列已实现能力描述公开基线，本地 R15 摘要见[复核](research/SYS0_R16_R15_REVIEW.md)。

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
