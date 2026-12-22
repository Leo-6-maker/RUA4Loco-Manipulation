# SYS0-R7 维护者复现单 · 仅离线

## 入口与身份

在 R7 工作树根目录执行。下列命令只读原始日志和冻结材料，不启动原生进程。这里可复现退出分类与发前拒绝，不能从日志确定性重造线程交错。

```bash
uv run --locked python scripts/run_r7.py incident
uv run --locked pytest -q tests/unit/test_r7_exit.py tests/unit/test_r7_contracts.py
uv run --locked python scripts/run_r7.py verify
```

原始根目录为 `../rua-r6-wbc/outputs/SYS0-R6-WBC-HARNESS/c02`。同构建对照 `runs/*3f327f96`，异常 `runs/*a995d665`。用 `ros.jsonl`、`metrics.json`、`exit.json`、`wbc.log`、`logs/*/launch.log` 和 `slots/R0-08/api/requests.db` 对照 [逐节点结果](shutdown.csv)。时间用最后一组墙钟与单调钟配准，首尾偏移差约 1.2 µs。末次记录不能确定末次积分的精确时刻。

## X0 退出条件

异常回合只有一次 key 2 和一次回调。最后采用 1590.758142 s，退出请求 1590.759508 s，切换 1590.763223 s，HOLD 确认 1590.763811 s。随后 1 s 臂关节漂移约 0.003755 rad。没有晚到采用或未决请求。运动中未见 abort 事件。末次可见物理样本 1592.364856 s，仿真 20.200 s。end 为 1592.365148 s。

| 检查 | 正常 R0-06 | 异常 R0-08 |
| --- | ---: | ---: |
| launch 收到中断，单调秒 | 1527.712406 | 1592.366084 |
| launch 向轨迹节点发送 SIGINT，单调秒 | 1527.714659 | 1592.369383 |
| 轨迹节点结束，单调秒 | 1527.882525 | 1592.582755 |
| 轨迹节点退出码 | 0 | 1 |
| MPC、WBC 退出码 | 0、0 | 0、0 |
| 外层两个进程退出码 | 0、0 | 0、0 |

异常见 `wbc.log` 第 556–577 行，节点 `ee_trajectory_node` 在 `rclpy.spin → executors._take_subscription → take_message` 报 `RuntimeError: Unable to convert call argument '0' to Python object`。节点入口只处理 KeyboardInterrupt。launch 报进程死亡，原结果保留 `SAFETY_STOP`。监控脚本 `ros_probe.py` 的 close 向各自仍存活的直接子进程发一次 SIGINT 并等待。日志显示每个后代一条转发，符合本方退出路径。缺 OS 级发送者及异常瞬间的订阅对象寿命记录，不能断言具体中间件缺陷或唯一原因。

未发现可据以修改外层的重复退出、重复释放或未决控制。当前三把锁均可获取并释放，无残留控制进程。既有站立和双指均经 `r1_probe.Trial.feedback` 校验同一 manager 的独占身份，X0 也受影响。请维护方在受控测试环境检查解释器绑定、执行器取消与订阅销毁顺序，提供带版本摘要、逐节点退出结果和未决命令清单的适用服务。保留原检查，不能忽略异常、删除节点或以父进程状态放行。修复后另立活动，先过两次原空载退出资格。

## W2 参考合同

[四次历史预演](reference.csv) 与 [单轴语义反例](semantic_examples.csv) 可复核原拒绝。输入在 `slots/W0-0*/api/path.json` 和 `refusal.json`。实际 mode 为 marker。`ee_trajectory_node.py` 的 on_goal 接收单点，publish_goal 不生成第二点。轨迹入口在首次发布时用最新 EE 绑定，时基用 MPC observation。世界航点原样保留，绑定时首点取实测，50 ms 后已接近旧参考。四次对旧参考切换和相对实测的轨迹包络均超过 10 mm，故没有发布或追踪误差。

请确认原服务是否已有同时满足旧参考交接、实测起点包络、固定姿态、终点和可证取消的获准技能，并说明参考有效期、时钟与选中回执。当前单点接口、停止发布和修改目标语义均不能替代上述证据。世界复位与工位核验仍独立有效。
