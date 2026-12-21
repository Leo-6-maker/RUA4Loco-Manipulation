# 旧系统只读审计

目标是确定未来适配器的边界。本次只读查看公开仓库和独立的本机工作区。没有复制实验室代码、模型、私有配置或原始实验数据，也没有运行 SHIFT7、WBC 或真机。

## 1. 先区分三个版本

| 证据 | 定位与用途 |
| --- | --- |
| [旧项目首页](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla) · [AGENTS](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/main/AGENTS.md) · [START_HERE](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/main/START_HERE.md) · [代码地图](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/main/docs/CODE_MAP.md) | 主分支索引与通用执行快照分开。通用快照 [f0e19c8](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/f0e19c8812896f98053e74b165d6c52e85327b69/src/go2arx5_vla/world_model/target_gr00t_native_loop_v1.py) 可查 GR00T 原生闭环。 |
| [项目总览](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/main/docs/PROJECT_OVERVIEW.md) · [SHIFT7 运行记录](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/dbf222b41cb666bff4dd5412b864d023aec69399/reports/WM02/sla-sim-only-v51-20261117/FINAL_RESULT.md) | 报告提交 `dbf222b` 记录的实际执行源码是 `c2b245cb6da251833cfc9cf9813f4e01e9da2d85`。历史结果为七个有效尝试中三次成功，另一次技术中断，成功集中在 F1。该结果属于旧项目。 |
| 本机独立的 Go2-X5 最小工作区 | 可以查到 ROS 2、OCS2、仿真器和腿策略。此副本没有 Git 元数据，不能证明与历史冻结二进制一致。 |

## 2. 可追溯的执行链

[启动分派](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/wm02/sim_only_bootstrap_v51.py)
选择 [实验调度](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/wm02/sim_only_campaign_v51.py)
或 [单次执行](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/wm02/mobile_boundary_runner_v1.py)。
[常驻推理进程](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/wm02/mobile_sla_resident_v1.py)
输出 H40。[参考构造与检查](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_wbc_reference_v1.py)
处理 40 × 10 动作，每点包含三维位置、六维旋转行表示与归一化夹爪标量，间隔 0.05 s。
`M_FREE` 明确省略底座参考。夹爪由单独的接收通道处理。参考的速度、加速度检查与原生保护必须保留。
H40 的时间步不能用来宣称策略推理频率或严格连续实时性。

历史路径依赖冻结的仿真器、求解器、控制器、保护库、场景、SHIFT7 模型包与统计量以及 JAX 推理环境。
公开脚本和运行报告足以追溯调用关系，尚未证实单独克隆仓库能取得这些依赖或完整重建运行。未验证 SHIFT7 纯 CPU 推理。

## 3. 本地控制工作区核验

下表描述本机源码和默认配置。频率是设定值，未做实时测量。仅公开接口摘要。

| 项目 | 观察 | 接入前仍需验证 |
| --- | --- | --- |
| 源码与平台 | 控制节点和桥接在 `go2_x5_ocs2`，执行器在 `rl_sar`，规划节点在 `go2_x5_planning`。目标平台为 Ubuntu 24.04、ROS 2 Jazzy、x86_64。 | 与历史执行版本逐件比对，确认授权和构建边界。 |
| 资源 | 本机有 MJCF、网格、URDF、腿策略、CPU LibTorch、MuJoCo 3.2.7 和 OCS2。最小链路可独立于 GR00T，源码未要求腿策略使用 CUDA。 | 缺少本次 CPU-only 闭环实测。未证明 ONNX 等价性或历史夹爪执行器可用。 |
| 末端 | 规划节点支持版本 1 的 JSON 路点，使用秒、米、`quaternion_xyzw`。`world`、`world_offset`、`ee_start` 的绑定方式不同。 | 显式核实 TCP、机械臂安装点、夹爪标定和首次参考的时间原点。H40 需先转换。 |
| 时钟 | 规划节点默认 10 Hz 发布，2 s 窗口，0.05 s 采样。配置中 MPC / MRT 目标 100 / 400 Hz，控制间隔 0.005 s，腿策略降采样 4 倍即标称 50 Hz。 | 检查实际延迟、观测新鲜度、暂停恢复和时钟重置。 |
| 底盘 | 有底座目标和控制桥内部的底盘命令。历史 M_FREE 省略底盘目标。 | 未证明上层能直接、独占地控制速度。默认不声明直接速度能力。 |
| 复位与观测 | 能定位仿真复位逻辑、里程计、机械臂状态与末端反馈。 | 未核实能原子复位控制器、策略历史、夹爪与场景，也未验证独立物体真值。 |
| 安全 | 存在命令超时回到保持状态、关节和底盘限幅、自碰撞约束。 | 不假定已覆盖桌面碰撞、物体滑落或真机急停。禁止绕开原生检查。 |

建议把已有控制链保留为独立进程。首个适配实验先做只读时间戳和坐标核验，再在单一仿真环境完成有时限的脚本末端参考、取消、停止与复位测试。
按实测能力开放技能。当前 RUA 没有链接 ROS、控制器或训练框架。

## 4. 另外两个参考项目

- [Command Your Robot Dog](https://github.com/Leo-6-maker/Command-Your-Robot-Dog-An-LLM-YOLO-Powered-Quadruped/blob/main/task3/task4_integration.py) 的平台接口区分相机新鲜度、目标定位和动作调用。可借鉴其观测超时和技能封装，暂不引入视觉和语言模型依赖。
- [Task-Authorized Selective Execution](https://github.com/Leo-6-maker/Task-Authorized-Selective-Execution-for-GR00T-N1.7/blob/main/docs/EXPERIMENT_PROTOCOL.md) 区分独立事件标签、误拒与任务完成。该协议面向 LIBERO/Panda，不能直接作为 Go2 的安全认证。
