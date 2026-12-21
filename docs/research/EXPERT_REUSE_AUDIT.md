# 非 VLA Expert 复用审计

## 结论

当前可复用的是连续参考生成方法、阶段判据、分通道的控制接口和原生执行证据设计。本机已运行原有 CPU 腿策略、OCS2 和 WBC 的闭环。原生仿真器、求解器、控制器与旧实验固定的三个文件摘要均不同，夹爪机构和任务场景也不同。**历史 Teacher 尚未在本机复现。** 本地 E003 的跟踪失败与夹爪缺失都阻止了 E004。

本次只读调查固定的[执行源码](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_expert_episode_v3.py)和[报告提交](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/dbf222b41cb666bff4dd5412b864d023aec69399/reports/WM02/sla-sim-only-v51-20261117/FINAL_RESULT.md)。未将旧项目源码、二进制、权重或网格导入本仓库。旧系统中学生的 3/7 有效科学结果与 Expert 无关。旧报告的适用范围是已知布局、可暂停的原生仿真。

## 逐项复核历史记录

从[机读结果](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/dbf222b41cb666bff4dd5412b864d023aec69399/reports/WM02/sla-sim-only-v51-20261117/FINAL_RESULT.json)的 records 中筛选 role=EXPERT，八条都是 M_FREE，确认的模型查询均为 0。按 task_success 计抓持、抬升与保持 8/8，按 task_and_mobile_success 计综合移动抓取 7/8。原报告合计 183,124 个原生 tick。不能用汇总键 expert_task_success 单独解释抓取。逐条 hold_s 为空，连续保持判断依据是运行代码和原指标，未以独立原始轨迹重新积分复算。

| 条件 | 轴 | 方向位移 mm | 最大抬升 mm | 综合结果 |
| --- | --- | ---: | ---: | --- |
| 01 F1 | +X | 102.698 | 24.782 | 通过 |
| 02 F1 | +X | 103.468 | 24.731 | 通过 |
| 03 F1 | +X | 103.458 | 24.709 | 通过 |
| 04 F1 | +X | 101.708 | 24.833 | 通过 |
| 05 F2 | +Y | 82.945 | 24.806 | 通过 |
| 06 F2 | +Y | 79.519 | 24.859 | 失败 |
| 07 F2 | +Y | 83.795 | 24.162 | 通过 |
| 08 F2 | +Y | 82.888 | 25.082 | 通过 |

第 06 条未跨过 80 mm。方向位移与累计路程、三维距离不等价。比较时必须冻结轴向、原点、时间窗和安装座坐标。

## 1. 连续 EEF 轨迹

[ContinuousTeacher](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py#L12-L147) 在真实决策边界读取实测 TCP、物体和当前参考，继承上下两级速度滤波状态与阶段进度。位置误差按 0.5 s 换算速度并限幅至 7.5 mm/s，角速度上限 0.02 rad/s。平移与旋转滤波时间常数分别 0.15 s 和 0.30 s。通过恒定速度指令的解析步进和旋转向量增量保持连续性。预览只沿用当前跟踪偏差，不读未来真实状态。40 点首尾平移限 15 mm。

[参考传输](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/task_learning_grasp_v1.py#L235-L295) 将相对实测 TCP 的期望位移加到已有世界系参考上，并传递相对旋转。H40 每点 50 ms，三维位置、旋转矩阵前两行的六维表示、归一化单指开度。线上文档使用米、秒和 xyzw，补齐第 41 个端点。检查整段期望和参考包络。原[通用上限](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/fusion_trajectory_adapter.py#L29-L41) 和 [移动检查](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_wbc_reference_v1.py#L56-L129) 包括平移 50 mm/s、角速度 0.25 rad/s、手指 40 mm/s、平移加速度 0.25 m/s²、角加速度 1 rad/s²。进入移动阶段的固定根 IK 仅是影子检查，保留原生保护。

[Episode](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_expert_episode_v3.py#L9-L75) 在初始保持后核对第 5703 步。每轮执行前 10 个原子，在第 0 和 7 个原子安装或续接。每个原子消耗 25 个 2 ms 物理步。只有确认完整 250 步后才把第 10 点及其滤波状态交给下轮。第 9 点对应 450 ms，不能用来代替下一次 500 ms 边界。历史[消费端](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/wm02/mobile_boundary_runner_v1.py#L33-L117)区分提交、目标匹配、策略、机械臂请求、底盘命令和已积分步。暂停时钟下的采样周期不代表实时推理频率。

## 2. 分阶段运动机制

[目标几何](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/task_learning_grasp_v1.py#L285-L301)、[状态机](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py#L66-L89)和[分阶段预算](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_grasp_budget_v3.py#L10-L52)可拆分为以下技能。各步共享真实进度、上一参考与滤波状态。阶段超时终止，不强行推进。全局 60 s 或 120 次决策。

| 阶段 | 参数与目标 | 切换依据 | 预算 |
| --- | --- | --- | ---: |
| PREGRASP | 当前物体中心加世界系 (0, −1.7, 80) mm，保持初始工具姿态 | 实测 TCP 距离 ≤4 mm | 20 s |
| APPROACH，旧名 DESCEND | 物体中心加世界系 (0, −1.7, 12) mm 和初始工具系 (−12, 0, 0) mm。仅 F2/M_FREE 再加世界 Z 8 mm | 实测距离 ≤4 mm | 20 s |
| CLOSE | 按原生起始 tick 在 2 s 内用五次曲线减小开度，保持抓取目标并更新物体位置 | native_grasp 成立，记录实测抬升起点 | 6 s |
| LIFT | 从抓住时的工具位置沿世界 Z 上抬 26 mm | 方块相对初始高度增加 ≥20 mm | 10 s |
| HOLD | 继续保持同一抬升目标 | 每个实际原子复核抓持和高度，连续 ≥1 s，任一失效清零计时 | 3 s |

[原生任务状态读数](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/pi0294/task_state.py#L27-L83)还要求双侧垫与物体接触，每侧法向力至少 0.05 N，存在对向法线点积 ≤−0.5，物体相对 TCP 线速度 ≤0.02 m/s，两个滑动关节在 0 至 44 mm。夹爪接收器单独接收带序号、来源时刻和有效期的开度。物体和接触时间分开，接触包比当前姿态早一个积分步。

## 3. 观测和依赖边界

- **Oracle** 使用精确物体世界位姿、初始高度、物体速度、几何体身份、接触力和对向法线。仿真真值可以用于独立评估。除明确标为 Oracle 的实验外，不得将其作为 Agent 可用传感器。
- **本机可观测** 包括 ROS 里程计、六臂关节、末端 FK、求解器目标窗口、控制请求和模式。额外仿真采样器读取积分时钟、广义坐标和实际应用计数。它们是诊断证据，不能冒充硬件反馈。
- **历史依赖**。非学习 Teacher 的数值规划使用 NumPy 和 SO(3) 运算。[分派器](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/sim_only_mobile_v51.py#L207-L216)区分专家、接口和学生。学生依赖的推理服务与权重不参与专家的数值决策。但[旧活动资格校验](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/sim_only_scope_v51.py#L15-L57)绑定历史运行授权、截止时间、包摘要、固定原生文件和暂停时钟。不能直接重启旧活动或将 CPU 几何规划等同于完整环境可用。当前本机的冻结 RL 腿策略仍需要原有 CPU LibTorch 和随附策略。

## 4. 版本与可复用性

以下为 SHA-256 前 12 位，完整本机摘要保存在每次运行的 manifest。历史摘要见[机读报告](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/dbf222b41cb666bff4dd5412b864d023aec69399/reports/WM02/sla-sim-only-v51-20261117/FINAL_RESULT.json)。本机工作区没有可用于一一对齐的 Git 版本。新生成的观测副本另有摘要。

| 组件 | 历史固定 | 本机原文件 | 判断 |
| --- | --- | --- | --- |
| 模拟器 | 39e5136603f5 | 353f99eba139 | 本机实时循环，历史有离散原子推进与夹爪接收通道 |
| MPC | 4a5f5aa6e0b9 | 865fde62f2c1 | 保持本机 native DDP 配置，不能宣称同版 |
| 控制器 | 9e8ce46837d0 | f1b3dff3fc67 | 观察目标和策略，未取到 MRT 选择的唯一策略 ID |

可直接使用本机原始 MJCF 与网格、ROS 规划节点、腿策略、求解器和 WBC。M_FREE 的目标只有世界系 EEF 7 维，不附带底座保持。M_ASSIST 另加 7 维安装座轨迹。历史 M0 提供平移或偏航位置曲线。两者均不同于显式速度接口。手柄或内部下发的六维底盘指令不等于已授权上层控制权。见[原始参考定义](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_wbc_reference_v1.py#L32-L84)。

本地 scene 只有地面与机器人，x5_link7 和 x5_link8 是固定视觉体，18 个执行器覆盖 12 条腿关节与 6 个臂关节。没有历史 task_cube、手指滑动自由度、接触垫和独立开度接收器。本机首点绑定与历史参考连续性也不同，见 [E003](../../reports/E003.md)。

## 5. 后续实现选择

1. 保留冻结底层，先查清零时刻首点覆盖、静态偏差、HOLD 时世界系 TCP 漂移。重测 C、E。保留失败样本和原阈值。
2. 寻找获准使用的历史夹爪场景、接收器和保护配置。若取不到，在独立场景和新协议中实现真实双指接触、被动物体、受限驱动与停止检查，单独完成 D。
3. 用具名参数描述 approach、close、lift、hold 的距离、方向、时间预算和阶段退出证据。Provider 仅提议参考，Harness 检查可行性、记录消费和物理结果。缺少历史运行边界时将其标为新几何 Expert，禁止宣称 Teacher 复现。
4. 先做已知目标的固定布局测试，再分开报告具备方向位移的移动抓取。不得绑定物体、回写机器人状态、放宽评价或用回放替代执行。
