# SYS0-R3 · 从 WBC 参考入口到 OCS2 求值的源码审阅

**用途**　找出最短的原生闭环验证路径。执行步骤见 [SYS0-R3 计划](../plans/SYS0_R3_CLOSED_LOOP_REACH.md)。本文记录静态审阅和一个独立数值检查，未执行本机原生控制器。

## 证据适用范围

直接阅读的源码包括本仓库 E003 参考发布、观测与评分代码，历史 WBC 接入、轨迹生成、参考传输与接触判定，以及上游 leggedrobotics/ocs2 的移动机械臂、MRT、DDP 实现。下列链接按提交固定。当前本机私有 WbcBridgeCore、规划节点和定制 OCS2 的源码、构建产物及 R2 轨迹尚未取得。涉及它们的结论须在本地以实际加载版本复核。不得把公共上游、历史交付和本地三个版本混为一体。

## 1. 先看目标在链路中是否仍然是同一个量

- [公开 E003 请求端](../../scripts/native/ros_probe.py#L164-L184) 取最近策略所带目标窗口最后一点的前七维，并在世界系叠加位移。这个量可以是未来端点；仅当旧参考在验证窗内静止且有效时，才可与交接时刻的目标等同。[观测端](../../src/rua/studio/native_stream.py#L12-L55) 按反馈时间插值最近收到的窗口，窗外返回端点。[评分器](../../src/rua/evaluation/native.py#L42-L100) 匹配窗口，没有借此证明控制线程逐周期选用了该策略。R2 的新探针若有实选 ID，应以其为准。
- [原版运行脚本](../../scripts/native/ros_probe.py#L201-L255) 在进入 B_hold 之前等待，且 track 路径会继续下发反向动作做取消。新实验必须使用本地可逐阶段停下的入口，不能直接把旧 track 当成单次正向测试。接管窗口和 B_hold 分开计分。
- [历史 WBC 接口核查](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/a718abb5a18a299e116326af59ead3ccb1db4e9a/docs/interfaces/EEF13_BASE_SOFT_REFERENCE_V1.md#L7-L15)记录了安装座与 IMU 原点的区别，以及 EEF-only 和 EEF+BASE 两类消息。历史 [M_FREE 路径](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_wbc_reference_v1.py#L72-L84) 省略底座目标，显式锁定底座会引入不同的优化任务。历史[启动程序](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/pi0294/night_r1_startup.py#L158-L189)还有独立时钟和暂停切换。历史成功不能证明当前版本可复现。
- 上游 [EndEffectorConstraint](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_robotic_examples/ocs2_mobile_manipulator/src/constraint/EndEffectorConstraint.cpp#L107-L133) 从目标开头取位置、末尾取四元数。若定制 14 维消息按 EEF 后接 BASE 拼接并整条送进这段未修改逻辑，末四维会落在 BASE 姿态。**这是需要排除的条件风险，未确认本机存在。** 用 EEF 和 BASE 不同的已知旋转测单点及插值。若本轮仅 7 维且正确，不为此扩展研究。另核对配置文件、URDF 与缓存实际来源，公开 [E003 清单](../../scripts/run_e003.py#L42-L76) 记录了安装目录，不能只看源码目录同名文件。

## 2. 优化器输出能解释什么

| 直接查到的实现 | 对本轮的约束 |
|---|---|
| [FullyActuatedFloatingArmManipulatorDynamics](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_robotic_examples/ocs2_mobile_manipulator/src/dynamics/FullyActuatedFloatingArmManipulatorDynamics.cpp#L49-L52) 的状态导数等于输入 | 若本机使用该类，首先检查速度指令到关节 PD 和机身命令的映射。这个预测模型本身不能给出 J4 实际支撑力矩 |
| [MobileManipulatorInterface](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_robotic_examples/ocs2_mobile_manipulator/src/MobileManipulatorInterface.cpp#L156-L200) 注册输入代价、关节边界软约束、阶段与终端末端软约束及可选自碰撞；[末端惩罚](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_robotic_examples/ocs2_mobile_manipulator/src/MobileManipulatorInterface.cpp#L254-L291) 按位置和姿态分配 | 目标恒定不保证名义解严格贴合。应查本机真正启用的项、残差、梯度和约束余量，不能用代价绝对值判根因 |
| [QuadraticInputCost](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_robotic_examples/ocs2_mobile_manipulator/include/ocs2_mobile_manipulator/cost/QuadraticInputCost.h#L37-L51) 使用零状态权重和输入偏差 | 这个项不提供关节回 HOME 的偏好。只有发现定制姿态项并检查其实际生效，才将其列为原因 |
| [MRT_BASE](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_mpc/src/MRT_BASE.cpp#L104-L118) 分别求输入和插值名义状态，[更新](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_mpc/src/MRT_BASE.cpp#L156-L177)切换活动策略 | 记录实选策略及其时间戳、当前状态、插值状态与实际输入。150 ms 预测不能直接解释当周期采用的命令 |
| [LinearController](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_core/src/control/LinearController.cpp#L79-L86) 对偏置和增益插值后计算输入 | 若确实使用该类型，用同一时刻和同一策略分别求实测状态及名义状态的输入，差值才对应这两种状态下的反馈影响。先查是否为前馈控制器 |
| [GaussNewtonDDP](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_ddp/src/GaussNewtonDDP.cpp#L832-L856) 可从已有控制器或解轨迹初始化 | 只有观测和目标的冷启动重算只能作灵敏度分析。无原始热启动时，先对现有节点直接算残差，不为完整复现阻塞技能开发 |

历史 [SDK 约束读取](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/a718abb5a18a299e116326af59ead3ccb1db4e9a/scripts/pi0294/dec1/target_sdk_constraints.hpp#L45-L83) 区分关节软惩罚和带符号碰撞残差。关节软代价含偏移，不能用其正负判可行性。所有保护以本机现行机制为准。

## 3. 历史 Expert 实际闭合了哪条回路

[ContinuousTeacher](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_continuous_teacher_v2.py#L66-L147) 在每个真实决策边界用实测 TCP 和物体计算目标误差，用两级滤波器生成预览。[FiftyMsProgram](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/task_learning_grasp_v1.py#L235-L275) 分开保存任务期望和发送参考。令 M 是实测 TCP 位置，R 是该边界参考，D[k] 是期望物理位置，候选参考为 R + (D[k] − M)。旋转用相对旋转传输。首点 D[0]=M 时发送首点仍是 R。

[历史执行器](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/mobile_expert_episode_v3.py#L19-L58) 在 40 点预览中按实际执行的 10 个 50 ms 单元更新进度，在第 0 和 7 单元安装或续接。[时钟契约](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/src/go2arx5_vla/world_model/target_reference.py#L13-L36) 单独检查来源时间及截止时间。[消费证据](https://github.com/Leo-6-maker/go2-arx5-hierarchical-vla/blob/c2b245cb6da251833cfc9cf9813f4e01e9da2d85/scripts/wm02/mobile_boundary_runner_v1.py#L70-L108) 区分目标匹配、命令和实际积分。历史 0.5 s 边界和续接频率仅用于复核，不直接移植到实时版本。

### 合成数值检查

在隔离 Python 环境提取历史版本的 ContinuousTeacher.decide、FiftyMsProgram 和相关数学函数，省略模块级运行依赖。仅计算一次 PREGRASP 预览。单位姿态、零滤波初态、M 的 z=300 mm，令物体位置使预抓目标相对 M 仅沿 z 变化 ±10 mm，R−M 取 0 或 ±33 mm，合计六组。未运行 ROS、求解器、物理积分或下一轮反馈。表中第 10 点指从 0 开始的索引 10。

| 参考初差 R−M (mm) | 期望目标增量 (mm) | 第 0 点相对 R (mm) | 第 10 点相对 R (mm) | 40 点相对 M 的最大距离 (mm) |
|---:|---:|---:|---:|---:|
| 0 | +10 | 0 | +1.714 | 10.433 |
| 0 | −10 | 0 | −1.714 | 10.433 |
| +33 | +10 | 0 | +1.714 | 43.433 |
| +33 | −10 | 0 | −1.714 | 33.000 |
| −33 | +10 | 0 | +1.714 | 33.000 |
| −33 | −10 | 0 | −1.714 | 43.433 |

这六组验证了参考增量与期望增量一致，也暴露了两条边界。若首点初差超过围绕 M 的整段限值，连续接续旧参考必然无法通过该预检。即使初差为零，滤波预览也可能略过目标，必须检查全段。表中是人为构造的轴向初差和采样点距离，不能拿真实三维 RMS 当作有符号初差，也不能把预览当作实际运动。历史办法可复用的是闭环更新与连续接续，不能靠复制它消除现有静差。
