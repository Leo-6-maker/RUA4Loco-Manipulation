# R9 维护者复核单 ｜ 活动订阅下的清洁退出

**所需证据**　请提供当前安装版 `ee_trajectory_node` 在有效订阅流量下，使用已支持、能隔离可疑取消息中断步骤的管理入口完成清洁退出的一份可核验记录。请同时指出该入口与当前 launch 转发 SIGINT 的具体区别。此单仅本地留存，尚未向维护者发出。

## 最小已知条件

历史 `R0-08 / a995d665` 在冻结 WBC 的空载 batch 中进入 HOLD，未决动作与晚到采用均为 0。随后原主管向每个仍存活的直接子进程发一次 SIGINT。launch 向三个必需进程各转发一次。首个可见异常在轨迹节点取消息，未见第二条清理异常。节点 11807 退出 1，两个必需控制进程和两层父级均为 0。原有 SAFETY_STOP 保留。

`wbc.log` 第 556–577 行的核心报错原文为

```text
RuntimeError: Unable to convert call argument '0' to Python object (#define PYBIND11_DETAILED_ERROR_MESSAGES or compile in debug mode for details)
```

系统入口 33 → ee_trajectory_node.py 333 → rclpy.__init__ 247 → executors.py 934、926 → task.py 286 → executors.py 592、478。当前单线程实现先取等待集的就绪订阅，构造 handler，随后执行 `sub.handle.take_message(sub.msg_type, sub.raw)`，取回消息及元数据后才构造回调。异常在调用表达式内抛出，无法定位到底层的某个字段或转换方向。没有证据证明进入应用回调、数据损坏、ABI 不兼容、重复关闭或上下文关闭竞态。不同的异常栈或退出码 1 不能判为匹配。

| 历史事件，单调秒 | 正常 3f327f96 | 异常 a995d665 |
| --- | ---: | ---: |
| 最后 WBC 采用 | 1526.100508 | 1590.758142 |
| key 2 请求 | 1526.104079 | 1590.759508 |
| HOLD 确认 | 1526.107260 | 1590.763811 |
| 旁路最后一条 MPC observation | 1526.105266 | 1590.760561 |
| 旁路最后一条 EE | 1527.711601 | 1592.364181 |
| 末次物理样本 | 1527.711497 | 1592.364856 |
| end | 1527.711718 | 1592.365148 |
| launch 收到 SIGINT | 1527.712406 | 1592.366084 |
| launch 日志转发至 manager | 1527.714659 | 1592.369383 |
| manager 结束 | 1527.882525 | 1592.582755 |
| 主管记录第二个子进程退出 | 1527.926728 | 1592.644646 |
| 包装器返回 | 1529.095235 | 1593.869995 |

末次仿真时间分别 20.198 和 20.200 秒。launch 墙钟用各自末次时钟对映射，首尾差绝对值分别 0.72、1.19 µs，不含排队误差。历史的 OS 级信号发送者、收件时刻、管理节点最后一次取样、等待集、未决回调、上下文状态和刷盘时刻未记录。观察器与管理节点独立。HOLD 只证明模式与停止证据。不能用观察器时间推断故障主题或世界系保持。

## 覆盖和差异

系统 Python 3.12.3、Jazzy rclpy 7.1.13、launch 3.4.13、launch_ros 0.26.13、rmw_fastrtps_cpp 8.4.5、tracetools 8.2.6。当前本机 install 在 /opt/ros/jazzy 前。原 r2_probe 启动时另在 AMENT_PREFIX_PATH 前插入 R2 overlay，launch 与本机安装文件同摘要。R9 测试端使用相同系统解释器、全局单线程 executor、SHM 和原消息支持。三个实例实际加载的 30 项文件摘要一致，包括 _rclpy_pybind11、MpcObservation 生成模块、C 和 Fast RTPS 类型支持、RMW 与 Fast DDS 相关库。历史没有轨迹进程的完整动态映射，不能将当前清单倒填为历史实测。

R8 D1 为空 executor、D2 为空节点、D3 为原安装节点、D4 为单独 launch 原节点。没有一个应用消息被取出。原节点有 8 个候选输入，涉及 observation、EE 状态、marker、两个 goal、清除、开始和 JSON。两条状态订阅使用 MpcObservation。R9 仅覆盖在测试名上接收此类型的机制，无法缩小到出错的那一条。未向原节点播放任何状态，也没有发布控制消息。

D2-A 单次测量流按 200 Hz 发布，最后一次回调在主管退出请求打点后 0.325 ms，处于 Python 捕获中断前 0.961 ms。请求打点在发送系统调用之前，不能推断回调和信号处理并发。中断处理处 rclpy.ok() 已为假。未能复现历史故障。禁止将此序列当作确定性触发器。

## 候选退出入口核查

- `run.sh` 直接 exec ros2 launch。`run_tmux.sh` 仅编排终端。`smoke_test.py`、`local_mujoco/live.py` 仍向子进程发 SIGINT，超时升级规则不同，均未隔离本次取消息环节。
- `VALIDATION.md`、`validation/wbc.log` 和本地 smoke 日志有正常结束记录。仍走同类 launch 转发路径。支持一般 SIGINT 与在特定活跃流量下消除触发是不同命题。
- 安装版 `go2_x5_planning/launch/ee_reference.launch.py` 仍启动同一个节点，未提供独立生命周期管理。摘要 `3d8e83f7d8d7693fe4c84fd60771885a22798b9f9e9da912bd2819aacab375f2`。本机执行器、原生入口与项目说明均未显示另一个已验证的关闭合同。

## 验收与只读复核

合格示例应含完整安装指纹和入口说明、实际接收的代表性消息、最后一次成功取出与回调、关闭触发者和顺序、退出期间订阅与上下文状态、所有必需进程的正常退出、日志完整性、控制停止、未决请求及锁释放。不得修改保护、删节点或忽略异常。若发现确切的外层顺序错误，改走原触发条件下的失败回归和单点修复路径。若提供者改变，按新身份单独登记。

```bash
uv run --locked python scripts/r9_finish.py verify
uv run --locked python -c "import sys; sys.path.insert(0,'scripts'); from r9_gate import judge; print(judge()[1]['ONLINE_GATE'])"
```

上面两条命令重新核查证据，不启动任何节点。原始栈和实际诊断命令见[执行索引](../../docs/protocols/SYS0_R9.md)。
