# SYS0-R27 · 复算和运行

固定计划 206472633e537f2a740fdea45f04c31d17e5ac99，父提交 85a2e32e44e511c1aa5b31a2b9deb93e21f2e2b2。应用从 6ee7b31446ba4868c8c29e9b0eb658f3123d5cc0 独立建树，分支 research/sys0-r27-session-aware-rua。最终提交及本机原始目录以 identity.json 为准。保留旧树和封存文件。程序均需开启 Python 断言。

## 无仿真环境的独立核验

本机交付目录中，Report.html、Review.html、Reproduce.html 可直接离线打开。用 Python 3.11 或更高版本从该目录运行以下命令。校验器只读，既不下载依赖也不调用控制器。

~~~powershell
python .\check_export.py
Get-Content -LiteralPath .\SHA256SUMS | ForEach-Object {
    $hash,$file = $_ -split '  ',2
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) { throw $file }
}
~~~

Measurements.zip 是可携带的原始数据摘录。检查器按 WSL-SHA256SUMS 逐项核对归档，对照 82 行启动、1 条中断和 81 条成功退出的记录，按物理步从头计算每段三维峰值和主动静默分离。预期输出含 1037240 steps、209 effects、208 windows 和 4 pairs。Source.zip 是本机提交相关源码的子集。WBC、安装件、原模型资产、重编译库及代码生成缓存不随包提供，完整校验清单包含这些本机条目。原始记录不在 Git 中。

## WSL 离线完整复算

在本机已有的 Ubuntu 24.04 工作区运行。路径以下用 Bash 表示。锁定 Python 3.11.18、MuJoCo 3.2.7、NumPy 2.2.6。先核对封存树，再只向新临时目录写入。下段不启动任何新 ROS 图或控制程序。

~~~bash
set -euo pipefail
cd ~/projects/rua-sys0-r27-session
export Y="$PWD/research/r27"
export W="$HOME/projects/wbc_mujoco_minimal"
export F="$HOME/projects/rua-sys0-r26-hold/outputs/SYS0-R26/c01"
export E="$HOME/projects/rua-sys0-r22-clock/outputs/SYS0-R22/c01"
export XR="$HOME/.cache/rua-r18-v2"
export PYTHONPATH="$PWD/scripts:$PWD/src:$Y:$PWD/research/r23:$PWD/research/r26"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
py="$PWD/.venv/bin/python"
root="$PWD/outputs/SYS0-R27"
(cd "$root" && sha256sum --quiet --check SHA256SUMS)
export O="$(mktemp -d)"
data="$root/c01"
cp -a --reflink=auto "$data/." "$O/"
python3 -B "$O/plan/docs/plans/test_r27_pair.py"
"$py" "$Y/score27.py" --redo
"$py" "$Y/analysis27.py"
"$py" "$Y/tables27.py"
"$py" "$Y/native27.py"
"$py" "$Y/replay27.py"
"$py" "$Y/review27.py"
python3 "$Y/check_export.py" "$O"
for n in scores groups pairs results native; do cmp "$O/$n.json" "$data/$n.json"; done
cmp "$O/Ledger.csv" "$data/Ledger.csv"
python3 -B "$O/plan/docs/plans/score_r27_pair.py" "$O/P0010a_pair.json"
~~~

临时目录中的原清单仅用于与封存版本对照。重积分从模型初态出发逐步应用实录控制量，检查状态、实际力矩、参考、求解与驱动。回放使用 2 ms 步长，显示抽样不影响判分。last_tick 对应最后一条 10 ms 反馈，可能早于原始积分记录末行，回复时误差在反馈时刻计算。

## 新的最小多技能物理示例

沿用上面的环境变量和本机冻结依赖。仅在本机无硬件通路、独占检查可用的原仿真环境运行。每次实验使用新的空目录，禁止改写现有输出。实验程序使用命名空间隔离、只读 WBC、独立停止及释放检查。不要在共用命名空间中直接启动内部工作进程。下面构建本方装配程序，不改安装版。

~~~bash
export O="$(mktemp -d)"
cp -a "$data/plan" "$O/"
"$py" "$Y/stage27.py"
"$py" "$Y/agents27.py" trial
"$py" "$Y/score27.py"
"$py" "$Y/analysis27.py"
cat "$O/agents/Demo/reply.json"
cat "$O/agents/Demo/effect.csv"
~~~

Demo 先查询能力和观测，预约世界 Z 上方 5 mm，依据实测末秒验证结果决定是否继续，重读后再到原点上方 2 mm。看 reply.json 的实测位置与 verify 的窗口结果。重新异步运行不追求逐字节复现。使用新目录，按下表选择相应脚本，顺序执行。组内索引来自 run27.py 的预分配，启动后的 ID 不能再次使用。分组未完整时先看 score27.py 的逐样本结果，全部分配完成后再用 analysis27.py 汇总。

| 顺序 | 运行入口，省略上文的解释器与 Y 路径 | 用途 |
|---|---|---|
| 1 | run27.py，fixed27.py，chain27.py | 探路、P 组主动静默和七档等待、K 链与消融 |
| 2 | agents27.py trial，agents27.py xr，agents27.py tool，agents27.py contrast | 示例、托管、脚本与工具格式、单因素对照 |
| 3 | confirm27.py replan，confirm27.py extend，recover27.py | 新时相、长链、首次失准后的反馈恢复 |
| 4 | late27.py，long27.py，delayed27.py | 迟到包、10 秒三种策略、决策线程真实等待 |
| 5 | score27.py，analysis27.py，tables27.py，review27.py | 物理评分、账本、分组和图表。tables27.py 另读取回归输出 regression/e002.log，Review 需要全部预定展示样本 |

隔离安装版回放另依赖本机 R22 冻结夹具及 R26 证据。已有全组 P 记录且所有者检查通过时，按序执行 port27.py original1 continuation1、link27.py active_p1 silent_p1、link27.py compare p1、link27.py silent_p2 active_p2、link27.py compare p2、native27.py。这里调用本方外层脚本。内部管理器的私有接口、传感夹具和输出重映射只用于无执行器回放。没有整机写入入口。

XR 使用本机 R18 归档，Python 3.12.3，grpcio 1.86.1。要求网关和 RAP 描述符哈希与 xr27.py 一致。安装的本机路径、冻结哈希、构建命令在 identity.json 和 rig/build。研究标定 cal.json 哈希以 959cfdd1 开头，装配程序为 8568d1b4。非随机初始条件使用 phase 与 shift，无随机任务种子。任务号导出会话识别数。时间调度、回环负载与求解延迟会变化。

### 证据索引与排错

- plan/docs 是固定任务书、协议和评分器。history 包含原 V1 观测、原绑定快照及 R26 对照摘要。port 存原始绑定和连续候选的实际载荷、回执、撤销、策略。mrt 存两对同源传感、命令、策略和图检查。V1_gap.csv 为 777 条消息的几何复核。
- starts.jsonl 保存实际顺序、版本和工作树状态。各组清单记录分配。rig、agents、xr、study、xrdelay 分别为数值夹具、工具、XR、接收端迟到探针、真实休眠。子目录中 inputs.json、scenario.json、markers.csv、effect.csv、wire.jsonl、agent.jsonl、reply.json 依次给出依赖、条件、事件、意图、消息、工具与终态。不同后端的文件按适用性保留。
- states.bin 每行 134 个小端 float64，列从零开始。0 为步号，6–32 为 qpos，33–58 为 qvel，59–78 为 ctrl，91–93 为世界 TCP，106–125 为执行器力。ticks.bin 为 46 列驱动记录，feed.bin 为 14 列反馈。targets.csv 与 arrival.csv 对应参考和异步流水。每个新任务有 51 点，标记后的首次应用还要看 ticks.bin。独立图表中的安装座由上一物理步位置阶段正运动学还原。
- Ledger.csv 的 wire_moves 包含提前排队、被拒和探针。consumed、applied 按实际安装并追踪至驱动的次数计。静默组 passed 指 A 合格且按要求不发 B，B 未命中见 pairs.json。停止和拒绝不计作运动成功。results.json 保留工具耗时、等待、撤销和反馈。groups.json 记录各组分配及评分后至回复的偏移。
- 首个 M_directe 由异步过期保护结束。replan2.log 记录其余独立分配。analysis.log 是新增 study 组尚未建目录时的中途汇总失败，之后修正为只遍历已存在的后端。analysis4.log 与 rescore6.log 是包含最终真实等待组的结果。出现时间、占用、状态、描述符或哈希不符时保留现场，不能延长保护时限或重用 ID。
- 回归命令与退出码在 regression/commands。通用检查为 uv sync --locked、uv run ruff check .、uv run ruff format --check . 和 uv run pytest -q -rs。可选夹具来自已验证的本地旧树，仅复制到新树忽略目录，并设置 RUA_SIM_ROOT 指向 W。原始回放和在线模型评测不混用。
