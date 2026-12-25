# SYS0-R26　复算与证据索引

**本轮原生系列已停止。以下复算不启动 ROS、控制器或整机。** 保持原始证据只读。交付目录用 `identity.json` 记录分支、最终版本、冻结输入和本地原始路径。应用基线为 `9f0b8af4b5cf874fb663bc600e6e7f0a86b1b209`，固定计划为 `85a2e32e44e511c1aa5b31a2b9deb93e21f2e2b2`。计划父提交为 `c88488569888c4b6ba61f381f8f372855afce16f`。计划仅导出两份文档。应用没有合入计划树。

## 先验包和独立核对

Windows 交付目录内有独立 HTML 报告、交互回放、CSV 账本、两个 ZIP 和两套校验清单。回放不依赖外部网络。Python 3.11 或更高版本可以直接读取压缩文件。普通模式运行，不能关闭断言。

```powershell
python .\check_export.py
Get-Content -LiteralPath .\SHA256SUMS | ForEach-Object {
    $hash,$name = $_ -split '  ',2
    if ((Get-FileHash -LiteralPath $name -Algorithm SHA256).Hash -ne $hash) { throw $name }
}
```

独立检查器逐文件对照 WSL 原始树哈希，核对 95 行账本、启动中断与退出、两次副本失败、68 条含明确评分目标的物理轨迹、9 组长短尾段和 V1 的 288 帧。68 条含 4 个无后继对照。该检查器直接按二进制位置计算三维误差，不读取图表来打分。`Source.zip` 为本机 Git 快照的相关子集，外部控制器、模型权重、安装库与代码生成缓存不在可携带包内。完整 WSL 清单还包含本地二进制和构建产物，不能对摘录包直接运行全量清单。

## WSL 从原始状态复算

在现有 Ubuntu 24.04 的 R26 研究树启动 Bash。需要本机的锁定虚拟环境、相同 MuJoCo 版本、既有 R25 与原始仿真工作区。先验封存目录，在全新的临时目录写评分结果。这里没有原生发布、求解工作线程或新的实验启动。

```bash
set -euo pipefail
cd ~/projects/rua-sys0-r26-hold
export W="$HOME/projects/wbc_mujoco_minimal"
export G="$HOME/projects/rua-sys0-r25-native/outputs/SYS0-R25"
export M="$G/c05/V1"
export Y="$PWD/research/r26"
export PYTHONPATH="$PWD/scripts:$PWD/src:$Y:$PWD/research/r23"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
root="$PWD/outputs/SYS0-R26"
(cd "$root" && sha256sum --quiet -c SHA256SUMS)
(cd "$G" && sha256sum --quiet -c SHA256SUMS)
export O="$(mktemp -d)"
for k in lab world tail session A1 interface; do
  cp -a --reflink=auto "$root/c01/$k" "$O/"
done
cp "$root/c01/gate_A1.log" "$O/"
py="$PWD/.venv/bin/python"
"$py" "$Y/sweep.py"
"$py" "$Y/paired.py" --redo
"$py" "$Y/world.py"
"$py" "$Y/tail26.py" --score
"$py" "$Y/session26.py" --score
"$py" "$Y/results.py"
"$py" "$Y/audit.py"
"$py" "$Y/review.py"
for k in sweeps pairs world tail session analysis audit; do
  cmp "$O/$k.json" "$root/c01/$k.json"
done
cmp "$O/Ledger.csv" "$root/c01/Ledger.csv"
```

上述命令使用已复制的 `world` 和 `session` 原始分支。原始物理求解在线完成。复算从初始模型正向积分，逐步验证 qpos、qvel、TCP、控制量、实际力矩、参考与消费时刻。不能用带不确定调度的异步新试验代替原记录的重积分。安装版规划器的历史输出直接读 `interface/results.json`。脚本 `interface.py` 的规划器调用使用无设备、只读安装目录的独立命名空间，未连接 ROS 图。新实验需要自己的数据根目录和运行前提，禁止向封存目录追加。

## 记录位置

以下路径相对于 `outputs/SYS0-R26/c01`，压缩包内从 `c01/` 起。

| 路径 | 内容 |
|---|---|
| plan/docs、prior、prior_replay.log | 固定任务书、R25 校验清单、V1 原始手部及仿真记录、历史复算 |
| A1、leases、gate_A1.log、A1_after.json、STOP | 原生代次、拒绝记录、时钟、退出与封闭。关键时钟证据在 A1/runs 下的 brackets.jsonl 与 ros.jsonl |
| lab/frozen.json、extension.json、async26.json | 六个主场景及其分支、增强对照、冻结偏差与异步配对 |
| world、tail、session | 同一世界目标、延长 HOLD、全程异步。各含 design.json 与 islands.jsonl。session/confirmation.json 是额外时相复验 |
| 各分支 inputs.json、scenario.json、markers.csv、client.jsonl | 二进制与输入指纹、具体配置、事件步、脚本请求和拒绝 |
| states.bin、ticks.bin、targets.csv、arrival.csv | 每物理步 134 个小端 float64，每驱动周期 46 个 float64，求解参考，异步提交与应用。物理步编号从 0 起，TCP 在列 91 至 93，单位 m |
| lab 下 A 结尾分支的 forecast.json 与 forecast.npz | 取样步、预计切换步、读取和落盘时间、时变预测与静力末点 |
| sweeps、sweeps.json、tail.json | 原生与副本停止轨迹、几何和预测、长短时窗。仿真积分步与传感时间分别核对 |
| pairs.json、world.json、session.json、analysis.json、audit.json | 后继、同目标、全异步、方法对照、独立事实。固定等待仅表示达到时长，按 audit.json 读取实测收敛 |
| interface、regression | 截至当时的输入和绑定判决、命令及测试日志、E001 与 E002 物理或任务记录 |

## 设计和版本

N、K、X 为自然保持。P、D、Y、Z 在前驱运行中切换，F、G 在前驱完成后切换。A 为无后继，B、C、D 为 1 s、100 ms 实测及预测增强。L、M 为 1.2 s、200 ms 实测。S 为同会话，W 为旧世界目标。`raw` 无重入偏差校正，`cal` 和 `worker` 为校正后异步。X、Y、Z 的 L、M、D 均使用校正。无训练或随机抽样。异步调度由真实墙钟决定，计算重复时不保证逐帧一致。传感状态使用当时可见值，2 ms 格点与 5 ms 驱动的换算按绝对周期向下取整。

原生 A1 版本为 `fcd12c7`。隔离装置来自 `49f7a47`，初始矩阵为 `0672d0d`，拒绝终态修复和加强对照为 `1593aaa`，同目标与应用逻辑为 `6b66a21`，异步配对、长尾和接口复核为 `0de7934`，全程异步和独立时相为 `6a528d5` 与 `09c1f25`。部分驱动及评分脚本先在工作树运行再整理提交。逐次身份优先查看运行时 inputs、实际生成文件和哈希，早期客户端保存在 lab/initial_client.py。每个物理进程启动前、退出后检查独占与进程清理。未进行远端推送。

## 回归

锁定环境同步、Ruff 检查与格式检查、三种 mock demo、无显示器 MuJoCo 检查、E001 与 90 条回放、E002 十次全部完成。初始 pytest 为 648 通过、7 跳过。按既有方法复制并逐字节核对 R6、R10、R11 夹具后，设置仿真根目录复验，最终 688 通过。完整命令见 `regression/commands`、`extra.sh` 和 `final.log`。复算或新测试中不要重写原始实验目录。
