# SYS0-R24 复算与独立复现

使用本机 WSL 仓库，分支为 `research/sys0-r24-transferable-skills`。R23 基线为 b1414d7d2ba270491a5dc669bcf64365e9d36504。R24 的授权来自本轮用户，未引入计划树。原生只有 A0 一次只读自然观察，已闭锁，以下命令不启动原生 ROS。

## 复算

原始目录是本工作树 outputs/SYS0-R24/c01。保留原件与 SHA256SUMS。下列离线复算始终在新副本上进行。需本机已有 R23 的用户态资产、原场景及同版本 MuJoCo，Windows 精选包用于查数和回放。整个封存目录还包含入口哈希、私有启动观测、构建日志和原始二进制。

```bash
set -euo pipefail
uv sync --locked
export R="$PWD" Y="$PWD/research/r24" W="$HOME/projects/wbc_mujoco_minimal"
export PYTHONPATH="$R/scripts:$R/src:$Y:$R/research/r23"
export PYTHONDONTWRITEBYTECODE=1
origin="$R/outputs/SYS0-R24/c01"
(cd "$origin" && sha256sum -c SHA256SUMS --quiet)
copy=$(mktemp -d)
cp -a "$origin/." "$copy/"
.venv/bin/python "$Y/shadow.py" "$copy"
.venv/bin/python "$Y/score.py" "$copy" redo
.venv/bin/python "$Y/audit.py" "$copy"
.venv/bin/python "$Y/compose.py" "$copy"
```

score 的 redo 强制重新生成分数。重积分凭证存在时核对其输入哈希，首次积分从锁定的初始模型开始，逐步验证 qpos、qvel、site、执行力和下一步关节位置。要强制重积分，可在副本中将各子目录的 reintegrated.json 重命名后复算。未完成试验保持中断状态。仅凭 Windows 页面不执行任何控制。Ledger.csv 按尝试列出，完整轨迹数与 attempt 数不同。时间单位为秒，距离统计均为 mm，列 p95_age、max_age、delay、exposure_ms 为 ms。

## 新建隔离数值实验

仅在本机同一套已冻结库和场景中运行。无真机、无 ROS 图、无外部网络，挂载私有 dev、run、tmp、IPC 与只读工作区。每个实例通过独占锁串行。禁止在封存目录中执行。命令沿用上一节的环境。

```bash
out=$(mktemp -d "$R/outputs/r24-copy-XXXXXX")
python3 "$Y/build.py" "$W" "$out/build"
python3 "$Y/stage_async.py" "$out"
.venv/bin/python "$Y/matrix.py" "$out" z loop axis
.venv/bin/python "$Y/paced.py" "$out"
.venv/bin/python "$Y/handoffs.py" "$out"
.venv/bin/python "$Y/adapt.py" "$out"
.venv/bin/python "$Y/score.py" "$out"
.venv/bin/python "$Y/audit.py" "$out"
```

cal.json 由 calibrate.py 从 R23 封存目录的 ext/test.json 和 pair 的上下行第二段参考中提取。与标定数据独立的变化量包括 RL 采样相位、进入时机、实际准备轨迹和后继方向。未注入状态或随机噪声。工作线程依赖宿主调度，不承诺轨迹逐位一致。每个分组在第一次执行前写入矩阵。finish.py 是本轮中断后续跑入口，保留已有目录，独立实例遇到延时否决只追加一次标记 retry 的新尝试。迭代过程中先用旧版空列表客户端出现两次中断，封存的 paced/agent.v1.txt 保留了原件。现版本已修复，干净复现不会特意制造旧错误。原始试验还包括单独 pilot 和可能的补跑，勿按文件数直接汇总。

## 路径、时序和终点

- states.bin 为逐步小端 float64，134 列。0 为步数，1 为仿真时间，6:33 为 qpos，33:59 为 qvel，59:79 为 ctrl，91:94 为上一物理姿态在世界系的 TCP，106:126 为实际执行力。第 i 步 qpos 与第 i+1 行 site 对齐。决策只读当时可见的滞后传感器。
- ticks.bin 每行 46 列。0 为步数，1 为伺服周期，23 为策略初始观测时间，24 为轨迹长度，25 为初始目标时间，26 为策略末时刻，27:30 为求解器使用的参考末端。targets.csv 和 markers.csv 记录连续五次曲线及中断单点。逐次校验目标、策略、PD、力矩、支持和接触。arrival.csv 分开记录提交、返回和实际使用。异步计数 not_applied 指伺服周期数减去实收输出数，包含跳采和尾部排空，不能解读为网络丢包。
- agents 的位移接口使用世界系 m，内部分析换算 mm。每 10 ms 作决策。原始在线窗口有 101 个采样，独立评分另核对 201 个桥观测和 501 个物理采样。单段运动时间 2.5 s，末秒完整评分，P 系列为额外调度净空留 0.1 s。参考步长向量上限 10 mm，连续步不重锚。回路的每个目标均相对准备结束点累加。拒绝后继续观察，不能仅凭终点碰巧接近起点判为通过。
- C 系列脚本生产者和消费者使用管道，按当前仿真 tick 确定交付顺序。撤销到达不等于旧动作已退出。消费端检查在途消息、待执行队列、求解消耗、稳定期和近 200 ms 末端变化。状态只在隔离模拟进程之间有效。受控时间表没有测量真实 DDS 分布。
- 每次中断、释放、复核和追加维持分开记录。评估新目标时，目标固定为最初世界位置上方 6 mm。维护仅对指定场景额外授权一次，在原后继已完成且无在途参考时执行。原生禁止借用此协定。

## 原生的复核边界

native_stage.py 从锁定的 R22 工具导出本方只读观察器。clocks.py 校验 Hyper-V PHC、内核、宿主租约和同代单调时钟。dry.py 未初始化 ROS 图。native.py 锁定 A0 独占自然试验，启动前核对场景、驱动和控制器。不得删除 STOP、复用租约或重跑已消耗的 A0。shadow.py 在归档上按真实 POLL 时序对全部中间帧作独立验证，对可见延迟作敏感性分析。回放不证明在线发布时刻，也不发出新的运行许可。
