# SYS0-R8 ｜ 必需轨迹节点的退出复核

**X0 BLOCKED，未匹配同栈，未消除原触发。** 没有证据支持外围改动可以解决该故障。未改动原生节点、启动配置、信号处理、超时和安全逻辑。保留 R0-08 的 SAFETY_STOP。

## 原始事件

同一 R6 执行版本 `337855db4810caac85bd4d10a1579e1b4eb8272d`。R0-06 是正常观测 B，R0-08 是过期观测 B。两者是定位对照，不能据此归因于重读。下表单位为单调秒。launch 的时间按各轮末次时钟对配准，首尾偏移变化绝对值为 0.72、1.19 µs。这不包括日志排队延迟。

| 事件 | 3f327f96 | a995d665 |
| --- | ---: | ---: |
| 最后采用 | 1526.100508 | 1590.758142 |
| 原有 key 2 | 1526.104079 | 1590.759508 |
| HOLD 确认 | 1526.107260 | 1590.763811 |
| 末次可见仿真时间 | 20.198 | 20.200 |
| 末次物理记录 | 1527.711497 | 1592.364856 |
| 结束标记 | 1527.711718 | 1592.365148 |
| launch 收到中断 | 1527.712406 | 1592.366084 |
| launch 向轨迹节点发 SIGINT | 1527.714659 | 1592.369383 |
| 轨迹节点结束 | 1527.882525 | 1592.582755 |
| 轨迹节点 PID 与退出码 | 10993 / 0 | 11807 / 1 |
| sim、launch、MPC、WBC 退出码 | 全部 0 | 全部 0 |
| 原结果 | PASS | SAFETY_STOP |

两次都只记录到一次退出请求和一次 HOLD 回调，未决请求与晚到采用均为零。HOLD 后一秒臂关节尾段漂移分别为 0.003645、0.003755 rad。没有运动中 abort 证据。异常轮原记录有一次干预标志。运动停止、进程清洁退出和整体评价应分列。

原生入口经过 `r2_probe.Trial.start` 的 overlay 路径。overlay 与本机安装 launch 文件摘要一致。`ros_probe.Trial.close` 对仍存活的直接子进程各发一次 SIGINT，等待 10 s，超时才向其进程组升级 SIGTERM，3 s 后才有 SIGKILL。此处每叶仅一条转发，无升级迹象。历史没有内核发送者、完整进程组、未决回调、对象寿命或刷盘时间戳。`X0a/exit_chain.csv` 的父级与会话来源按代码标注，未知值保留。两层返回 0 不能抵消必需进程失败，R6 原评分已捕获这一点。

## 首个栈与排除项

`runs/*a995d665/wbc.log` 第 556–577 行，原文保留在 `X0a/traceback.txt`。轨迹入口 33 → main 333 → rclpy.spin 247 → 单线程执行器 934、926 → task 286 → handler 592 → _take_subscription 478 的 `sub.handle.take_message(sub.msg_type, sub.raw)`。异常为 `RuntimeError: Unable to convert call argument '0' to Python object`。应用只显式捕获 KeyboardInterrupt。当前 Jazzy 中执行器 793 的 ExternalShutdownException 分支与此栈不同。记录没有指向 invalid context、二次销毁或重复结束的直接证据。Python/C++ 参数转换失败可定位到调用点，不能从错误字符串推出具体订阅、句柄销毁顺序、线程交错或 WBC 控制故障。

当前实装为系统 Python 3.12.3、rclpy 7.1.13、launch 3.4.13、launch_ros 0.26.13、rmw_fastrtps_cpp 8.4.5、tracetools 8.2.6。详见 `X0a/packages.txt` 和 `A0/provenance.json`。当前模块、解释器和扩展摘要已核对。历史未记录的动态对象与库版本不能从当前机器补证。

## 独立诊断

本地子进程测试先验证父 0 子 1、缺少退出码、日志缺失、先退、超时、禁止清理外部 PID 及重复清理。监督器只用于独立诊断，按子进程对象认领，重复 close 返回同一结果。未把新代码注入冻结启动链。

四个不同顶层实例，各自预占槽，单实例串行。映射本机非特权用户进入独立 user、PID、mount、IPC、network 空间，独立 /dev/shm、/run、/tmp，仅 lo，无外部路由，专用域 168 与 SHM。未启动控制器或仿真器，无轨迹或状态输入。D-4 仅选择安装 launch 中轨迹节点及其四项声明，未运行完整图。各命名空间 PID 重新编号。

| 槽 | 实际运行 | 退出与观测 |
| --- | --- | --- |
| D-1 | 无节点的全局单线程 executor | 正常 spin_once 和 shutdown，0 |
| D-2 | 空节点 spin | 直接子进程一次 SIGINT，0 |
| D-3 | 安装版轨迹管理节点，marker | 单独节点 PID 59，一次 SIGINT，0 |
| D-4 | ros2 launch → 同一安装动作 | launch 59 转发一次至 63，PGID 59，二者 0 |

两次轨迹节点均注册目标和两条路径发布端。每次有 8 个应用订阅。LTTng 的 RCL 和 RMW 句柄交叉核对显示，应用输入 take、目标和两条路径的 publish 均为零。每次参数事件 21、rosout 2。两条 RCL 未直接识别的句柄经对应消息地址在 RMW 层归入 rosout。另有 41 次未映射到 RCL 发布端的中间件发送，单列保留。追踪报告丢弃事件为零。故没有带活跃订阅数据的原始停机时序，四次清洁退出只说明这些隔离路径可正常结束。

## 交给维护者

在 R8 根目录运行以下命令复查。不会重启节点。

```bash
uv run --locked python scripts/r8_reconcile.py verify
uv run --locked python scripts/r8_trace.py 3
uv run --locked python scripts/r8_trace.py 4
uv run --locked pytest -q tests/unit/test_r8_supervisor.py
```

本轮实际命令为 `uv run --locked python scripts/r8_diagnostics.py N` 的等效锁定解释器调用，N 依次为 1 至 4。一次性槽位已封存。D-3 和 D-4 给出最小隔离入口，均未复现故障。请维护者提供同版本带可识别订阅来源、回调取消息和销毁顺序的安全复现，核实支持的关闭顺序与触发消除机制。需要同栈、同触发的前后证据、正常退出码、无强清理和无未决命令。若提供者变更，独立登记后重新资格。没有合格的外围修复，未动用四个验证槽。
