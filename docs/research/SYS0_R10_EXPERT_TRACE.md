# SYS0-R10 · 从历史成功回合追到实际参考和关闭入口

本次查的是本地仿真可复用的执行机制。未运行原活动、ROS、WBC、训练或硬件。先读[下一轮工作单](../plans/SYS0_R10_LOCAL_EXPERT.md)。旧库仅作只读证据和现有资源来源，不要求恢复原训练环境。

## 1. 先以回合为单位定位版本

从 [V5.1 机读结果](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/dbf222b41cb666bff4dd5412b864d023aec69399/reports/WM02/sla-sim-only-v51-20261117/FINAL_RESULT.json) 逐条筛选 role=EXPERT。八个记录的 source_sha 都是 `be742f62e744b9322dbd1a6c2b86a86af83b10f7`。全局 running_source_sha 是 `c2b245cb6da251833cfc9cf9813f4e01e9da2d85`，报告提交是 `dbf222b41cb666bff4dd5412b864d023aec69399`。交叉核对下列 13 个相对路径，两份源码提交的 GitHub 文件内容逐一相同。它们仅证明所审阅代码一致，不能替代运行中动态加载与父环境的证据。

- [mobile_expert_episode_v3.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_expert_episode_v3.py)
- [mobile_continuous_teacher_v2.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py)
- [task_learning_grasp_v1.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/task_learning_grasp_v1.py)
- [fusion_trajectory_adapter.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/fusion_trajectory_adapter.py)
- [mobile_wbc_reference_v1.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_wbc_reference_v1.py)
- [mobile_boundary_runner_v1.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/wm02/mobile_boundary_runner_v1.py)
- [mobile_grasp_budget_v3.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_grasp_budget_v3.py)
- [task_state.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/pi0294/task_state.py)
- [sim_only_mobile_v51.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/sim_only_mobile_v51.py)
- [receiver_lifecycle.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/wm02/receiver_lifecycle.py)
- [native_receiver.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/pi0294/native_receiver.py)
- [target_sequential.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/target_sequential.py)
- [mfree_unattended_adapter_v1.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mfree_unattended_adapter_v1.py)

[最终源清单](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/dbf222b41cb666bff4dd5412b864d023aec69399/reports/WM02/sla-sim-only-v51-20261117/SOURCE_FILES.json)中可直接核对 teacher、episode、budget、runner、receiver、target_sequential 等成员。receiver_lifecycle.py、task_learning_grasp_v1.py 等未单列。旧 [bootstrap](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/wm02/mobile_boundary_bootstrap_v1.py)还会组装已封存父环境。不得由文件未单列推断代码未运行，也不能由仓库内存在推断本机已加载。

| 历史指标 | 逐条汇总 |
|---|---|
| 模式及模型查询 | 8 条 M_FREE，model_queries_confirmed 均为 0 |
| task_success | 8/8，最大物体抬升 24.16–25.08 mm |
| task_and_mobile_success | 7/8，唯一未通过的 F2 方向位移 79.519 mm，门槛 80 mm |
| 时间 | 每条 task_ticks 为 16,750–19,000，按 2 ms 折算 33.5–38 s 仿真时间，初始化另计 |
| 证据限度 | hold_s 为空，持续抓持依据是原代码和原任务判定。未重新积分，不宣称真实墙钟或当前系统复现 |

以往[本机审计](EXPERT_REUSE_AUDIT.md)记录过编译产物的摘要差异和早期场景。构建、路径、依赖及配置都可能造成产物差异。不能据此声称用户换了 WBC 源码，也不能沿用早期固定指模型的判断覆盖本地 R6 之后的双指场景。当前源码谱系、二进制、配置、接收器和时钟需分列。

## 2. 历史系统怎样处理不完美的 WBC 跟踪

### 两个参考原点

[连续 Teacher](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py#L91-L147)以当次实测 TCP 和任务目标计算剩余误差。每轮预览由上一有效参考继续。预览内以“本次实测 + 参考相对本次起点的变化”估计 TCP，下一轮重新获取实测。没有假设下一刻一定到位。[运输层](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/task_learning_grasp_v1.py#L244-L284)在同一世界坐标下使用

- 平移：p_inst(k) = p_ref + [p_des(k) − p_actual]。
- 姿态：R_inst(k) = R_ref × R_actualᵀ × R_des(k)。
- 当第一个期望点等于本轮实测，安装点 0 等于上一参考。期望路径和安装路径分别以各自原点检查完整预览的速度、加速度等约束。

示例：实测相对旧参考高 32 mm，希望从实测再上移 5 mm。旧方法的目标参考增量是 +5 mm，实际是否上移仍要下一轮测量。它保留当前偏移并用反馈重规划，不是固定扣除 32 mm。无法从参考连续推导绝对误差合格。

### 慢速、连续、按真实进度提交

[参数和滤波](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py#L13-L35)使用 50 ms 间隔、7.5 mm/s 平移限速、0.02 rad/s 角速度上限、双级滤波，平移与旋转时间常数分别 0.15、0.3 s。H40 是 40 个采样点，第 39 点为 1.95 s，线上 41 点延至 2.0 s。每轮 P10 为 250 个 2 ms 物理步，500 ms 后提交第 10 点及对应滤波状态。第 9 点是 450 ms。缺一个物理步也不提交。并非向实时 WBC 每隔 500 ms 发一条孤立目标。

[执行循环](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_expert_episode_v3.py#L19-L58)在测得安装座的初始阶段使用 M_ASSIST，128 个 50 ms 原子后核对第 5703 步，任务段按条件切换到 M_FREE。第 0、7 个原子安装或续接。M_FREE 无显式底座偏好，不代表底座被固定或有独立速度控制权。[消费证据](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/wm02/mobile_boundary_runner_v1.py#L41-L111)区分控制时钟和手指新序号时钟。每个 25 步原子的起点和结束点不能混用。策略携带目标不等于已获取控制器唯一策略 ID。

### 参考接收端也不同

[启动适配器](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/target_sequential.py#L214-L239)在对应阶段启动 [native_receiver.py](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/pi0294/native_receiver.py#L27-L48)。接收器要求世界系、明确的 41 点、序号、来源时间、有效期等。绑定之后取消由实测覆盖第一个世界参考点的行为。旧接收器还有自己的一套过期与取消机制，不能只提取首点处理就认为等价。旧会话可暂停，本机当前 ROS 入口和实际加载文件需要单独验证。

### 几何目标与结果反馈

[阶段逻辑](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py#L66-L89)按实测 TCP 与当时的物体位置判断 4 mm 接近条件。夹爪用约 2 s 五次曲线闭合，抓持成立才记录实测抬升起点。工具目标上移 26 mm，物体上移至少 20 mm 且持续抓持至少 1 s 才计成功。[F2 专项处理](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/mobile_grasp_budget_v3.py#L16-L34)仅对 F2/M_FREE 抬高抓取目标 8 mm。不可将其泛化为 WBC 通用修正。[双指和物体状态](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/pi0294/task_state.py#L53-L79)使用接触、对向法线和相对速度等特权信号。这不是空载夹爪的原合同。

注意区分任务状态 HOLD 和原生控制模式 HOLD。前者在持续跟踪抬升目标时计时，后者在现有记录中有明显世界系位移。不能互相替代。

## 3. 本机已有副本上的离线复算

使用已提供的 ee_trajectory.py 源码副本及上面两个提交内容一致的 bind_packet 纯函数。采用静止世界参考 z=0、相同单位四元数，实测 z 分别取 R6 报告的四个差值标量，构造 41 点同值参考。只比较绑定和采样，无 rclpy、发布、控制或物理积分。不是完整的 R6 三维轨迹回放。

| 合成实测偏差 mm | 默认绑定首段跳变 mm | 历史接收器首段跳变 mm | 两组相对固定实测的最大距离 mm |
|---:|---:|---:|---:|
| 32.811 | 32.811 | 0 | 32.811 |
| 32.838 | 32.838 | 0 | 32.838 |
| 32.742 | 32.742 | 0 | 32.742 |
| 32.494 | 32.494 | 0 | 32.494 |

默认路径的零时刻回实测，下一点回旧参考。历史路径从第一个点起就保留旧参考。两者都无法单独使最大距离低于 10 mm。错序、来源过期、40 点缺末端、TTL 不匹配四个负例均被历史函数拒绝。探针见[固定输入](../plans/SYS0_R10_FIXTURES.json)。不得据此放宽实际准入。

## 4. ROS 是本机进程间通信，存在已有的生命周期实现

当前可见源码副本的常规入口在 rclpy.spin 后做节点清理。[旧接收器末端](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/pi0294/native_receiver.py#L112-L125)明确调用 [receiver_lifecycle.run](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/scripts/wm02/receiver_lifecycle.py#L5-L42)。该函数由进程自己记录关闭请求，单线程显式推进回调，退出回调循环后先关闭执行器，再移除并销毁节点，最后关闭上下文并恢复信号处理。回调异常保留。[旧外层清理](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/be742f62e744b9322dbd1a6c2b86a86af83b10f7/src/go2arx5_vla/world_model/target_sequential.py#L881-L911)另有进程归属和逐个退出记录。

本次只在无 ROS 的纯函数替身上验证两件事：置位停止后循环结束，模拟回调 RuntimeError 继续向外传播。没有验证实际 ROS 信号、订阅转换或子进程清洁退出。a995d665 的根因仍未证实。生命周期、参考协议、暂停时钟分开做实验，禁止把旧接收器整体换上再将变化归因于生命周期。
