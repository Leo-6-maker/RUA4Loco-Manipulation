# R23 复现与证据索引

固定计划 `c88488569888c4b6ba61f381f8f372855afce16f`，应用父提交 `547c07c2d0d3b4482c3195de4f612349f421754c`。仅用于无硬件仿真。所有发布数据来自同一批本机实验。原生图从未打开。

## 快速核算

解压 Measurements.zip 后在解压根目录用 Python 3.11 和 NumPy 运行 `python verify.py .`。禁止用 -O。脚本核对 94 条完整 Go2-X5 轨迹、1,100 个交接回合与 400 个取消回合。使用导出的物理轨迹独立重算误差与事件指标。完整求解、驱动验证和动力学重放需本机原件。网页直接用浏览器打开 Review.html，无网络依赖。摘要和 CSV 可直接打开。

本机原件在本研究树 `outputs/SYS0-R23/c01/`。从该目录运行 `sha256sum -c --quiet SHA256SUMS`。请把需重算的文件复制到新目录后操作，保留原件。整包校验覆盖原始输入、失败记录、构建快照与输出，清单自身的摘要另存交付目录。

- `ledger.csv` 逐次列出 100 份数值实验、是否完成、写入、求解次数、原始数据位置与摘要。writes 不含每个实例的首次静态 reset。motion 标识该次有非零参考变化。前身 pilot01 和 rate100 的二进制与源码在各自目录中。早期的 solver、plant、启动器快照分别见 source_grid、ext/source、pair/source。confirm 为整理代码后的独立复跑。实际运行时是在 R22 的干净父树上增加尚未提交的研究文件，提交在分析后完成。
- `A.csv` 为 66 次完整短试验，`contrasts.csv` 为同前缀对照，`segments.csv` 为 28 次等时试验，`stops.csv` 为三次保护停止。g0 至 g3 为四个时序，H 无新增请求，M 等值请求，p/n 正负。t 为未用于拟合的增量测试。p 为七秒末点评价。p0、t0、g0 的编号代表各自实验内的不同初态时序。编译指令与依赖摘要见各 build，模型及版本见 provenance.json。plan 存放固定文件。
- 各次目录有 inputs.json、island.log、markers.csv、targets.csv。states.bin 是每行 134 个小端 float64。零起始、右开区间。0..5 依次为步号、仿真秒、模式、桥周期计数、足位图与其他接触数，6:33 为步前 qpos，33:59 为 qvel，59:79 为 ctrl，79:91 为传感器臂 q 和 dq，91:103 为观测 TCP 位置与旋转矩阵，103:106 为 IMU 位置，106:126 为该步 actuator_force，126:134 为步后机械臂与手指 qpos。每 2 ms 积分。除初始帧，记录 i+1 的 site 对应步前 i 的 qpos。此对齐只用于离线打分，调用前的判定只读当下可得传感量。
- ticks.bin 每行 46 个小端 float64。0..4 为对应物理步、伺服周期、桥周期计数、桥调用耗时 ns 和策略推理计数。5:17 为桥臂位置及速度，17:23 为底座通道输出，23:27 为求解初始观测时刻、目标点数、首点时刻及策略末时刻，27:34 为实际求解目标末点 xyz+xyzw，34:46 为当前观测。桥周期数不等于新解数。仅控臂模式没有下发底座通道。physical.json 存原件摘要与独立重积分检查，track.npz 的 p 为相对实际起点位移，requested 为物理目标增量，target 为实际参考增量，abs_error 为绝对误差，单位 mm。bones.npz 是按运动学计算的连杆原点与末端，不含模型网格。
- `bmain.csv` 逐回合、`bmain_summary.csv` 分层。计数求和，path、duration、old_path、old_residual、final_error 取可得值的中位数，缺测留空。duration 从请求到新动作完成，包含之后被逆转的动作。path 从撤销时刻起，无旧请求则从新请求起。old_motion 代表撤销后至少一步属于旧动作，old_goal 要求实际进入旧目标容差。before_retirement 记录物理旧封包结清前释放新动作，已失效且可在消费端永久拒绝的旧包也计入。clean_task 同时要求任务成立且无旧步，timely 再以单独的三秒窗口度量服务速度。
- `bmain/<seed>_<scene>_<method>.json` 是 [tick, event, key, detail]。npz 的 trace 每行依次为时间、TCP xyz、16 个 qpos、15 个 qvel、9 个 ctrl、步来源和停止位。来源 0/1/2/3 分别为初态、旧动作、新动作和观察。下一行反映上一控制间隔的积分结果。`brake/<seed>_<issued>_<delay>.npz` 同前 44 列，文件名中时刻和延迟以 20 ms 步数计。e002_replay.csv 是逐轨迹重积分检查。bpilot 只用于定型，主分析不含种子 42。回归输出在 regression。
- `review.py` 读上述物理轨迹生成交互页。图形按 20 ms 抽样，A 正式位移与误差按 2 ms，B 正式轨迹按 20 ms。网页中第一幅图使用第一个分组，未筛选最佳样本。

## 在同型 WSL 机器复现主要试验

从本轮研究提交建立独立工作树，保留现有兄弟目录布局。已验证 Ubuntu 24.04、GCC 13.3、Python 3.11、MuJoCo 3.2.7 和 NumPy 2.2.6。本地专用依赖为原有相邻 wbc_mujoco_minimal 已编译库、策略与 ROS 环境，r7_common.BENCH 的场景和 r17_island.TASK、URDF。不会分发模型、第三方二进制、权重。无这些依赖时，B 可独立运行。以下均在新研究树根目录执行，使用全新输出目录。各组拒绝复用同名实验目录。

```bash
set -euo pipefail
uv sync --locked
export PYTHONPATH="$PWD/scripts:$PWD/src:$PWD/research/r23"
Y="$PWD/research/r23"
W="$(realpath ../wbc_mujoco_minimal)"
O="$(mktemp -d "$PWD/outputs-R23-XXXXXX")"
PY="$PWD/.venv/bin/python"
"$PY" "$Y/handoff.py" "$O/bmain" 101 121
"$PY" "$Y/outcomes.py" "$O/bmain"
"$PY" "$Y/brake.py" "$O"
"$PY" "$Y/reintegrate.py" "$O"
```

A 只在可建立私有 namespace、私有设备目录、无外网路由、冻结目录只读、三锁空闲且无冲突进程时执行。代码在同一进程中同步推进物理、求解和策略。任何保护失败立即结束受影响实验，分析原因为先，不重发未决命令。无需复现三次被保护终止的探索，默认入口只跑保留的仅控臂实验。

```bash
"$PY" "$Y/build.py" "$W" "$O/build"
mkdir "$O/ext" "$O/pair"
cp -a "$O/build" "$O/ext/build"
cp -a "$O/build" "$O/pair/build"
"$PY" "$Y/experiment.py" "$O" '["arm0",0,-1,0,0]'
"$PY" "$Y/grid.py" "$O"
"$PY" "$Y/skill.py" "$O"
"$PY" "$Y/pair.py" "$O"
"$PY" "$Y/physical.py" "$O" --redo
"$PY" "$Y/segments.py" "$O" --redo
"$PY" "$Y/verify.py" "$O"
"$PY" "$Y/review.py" "$O" "$O/Review.html"
```

只做单段 +Z 10 mm 的最小配对可以在全新构建目录后用下式代替完整矩阵。参数依次为名称、策略相位、轴、参考毫米、进入时序偏移。此例无第二段。完整评分脚本要求完整矩阵。

```bash
"$PY" "$Y/experiment.py" "$O" '["hold",0,-1,0,0]' '["zero",0,2,0,0]' '["up",0,2,10,0]'
```

回归运行 `uv run ruff check .`、`uv run ruff format --check .`、`uv run pytest -q -rs`。额外历史测试需要已核验的 R6、R10、R11 本地输入与 RUA_SIM_ROOT，仅用作读取。完整命令和可选文件校验见 regression。所有结果均不可直接转成原生启动许可。
