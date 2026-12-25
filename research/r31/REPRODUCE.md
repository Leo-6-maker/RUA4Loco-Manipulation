# R31 复现与证据索引

## 不启动模拟器的复算

在交付目录打开 Report.html 和 Review.html。曲线是传感器位置的 10 ms 抽样，可拖动时间、切换坐标、显示放权段或逐索引查看 N0/P0。峰值取完整 2 ms 物理序列。时间零点是独立任务原点。第二段被阻断时，表内如显示第二目标误差，只表示同一时窗与固定目标的距离。成功另需检查实际命令。

在 Windows 导出目录运行下列指令。Python 3.11 或更高版本，只依赖标准库，不需要模型或 ROS。压缩包直接读取，无需解压。文件名区分大小写。

    python check_export.py .

先核对外层 SHA256SUMS，再用以上命令核验内层摘要及 151 个局部回合和 10 个管理器回合。摘要用于完整性校验。没有签名或远端备份。源代码包为最终提交的研究和工程相关子树，不含控制器构建、第三方二进制、模型和历史大档。Measurements.zip 包含逐回合记录、场景、脚本、输入散列、消息、物理序列、求解摘要、回执、计分和失败日志。WSL 留存完整本轮输出与本机链接清单。

|文件|用途|
|---|---|
|identity.json、versions.json、installation.json|分支、提交、启动数、上游程序、源码、运行时、模型和冻结输入核验|
|task.md、PROTOCOL.md、matrix.json、EXTENSION.md、extension.json|本轮任务与两次事前冻结的方案|
|Ledger.csv、results.json、interruptions.json|151 个局部回合、组间统计及全部 7 个求解保护中断。known 表示具备完整链证据，clean 按全部分配计分|
|Divergence.csv|从任务原点起的首处分叉，单位为物理步，乘以 2 得毫秒。负值代表原点之前，空白为没有差异。异步前缀单列|
|ros.json、transfer 目录|10 个安装版回合，含 admission 与逐条求解窗口索引。未发出时距离不代表动作精度|
|Replay.csv|161 个回合的冷态重积分结果，文件名相对于 c01。peak_force_Nm 是全路径含站起的最大臂执行器力矩绝对值|
|Switches.csv、joint.json|R30 全部匹配点、第一失败周期、首次越界分量和完成子集差|
|cadence/schedule.json、cadence/steps.jsonl|时间实验与逐步记录。all 表示首次更新前保留全输出，gap 表示仅臂输出延长，腿按原表更新。clock 是先前只算后者的记录|
|past.json、history.log|历史位姿与会话复算、既有封存校验。旧数据不并入新主表|
|regression、check.log、optional.log|回归命令、结果及历史材料清单|

## 本机研究工作树

以 R30 封存提交 6c6261a016cd931c5cc8c0c577240e5108b0036a 为父系，分支 research/sys0-r31-science-first。完整证据位于此工作树 outputs/SYS0-R31/c01，完整封存清单位于上一层。先在现有只读归档内执行散列与纯读检查。不要在封存目录内重写评分文件。

    cd outputs/SYS0-R31
    sha256sum --quiet -c SHA256SUMS
    python3 c01/check_export.py c01

## 同机从头运行的方法

新工作树中使用同一依赖锁、R27 构建和前代资料。切勿将运行目录指向既有封存。以下环境给出本机项目的相对目录关系。路径与历史二进制须匹配本机已核实清单。只有验证隔离与独占后才运行启动脚本，任一所有权异常或共享停止保持有效。以下程序没有原生整机入口。

    export R="$PWD" P="$(dirname "$PWD")" Y="$PWD/research/r31"
    export B="$P/rua-sys0-r27-session/outputs/SYS0-R27/c01"
    export P28="$P/rua-sys0-r28-owner/outputs/SYS0-R28/c01"
    export P29="$P/rua-sys0-r29-goal/outputs/SYS0-R29/c01"
    export P30="$P/rua-sys0-r30-stop/outputs/SYS0-R30/c01"
    export W="$P/wbc_mujoco_minimal" O="$R/outputs/SYS0-R31-rerun/c01"
    export C="$W/src/ctrl/rl_sar/src/rl_sar" T="$(mktemp -d)" V="$(mktemp -d)"
    export PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
    export PYTHONPATH="$R/scripts:$R/src:$Y:$R/research/r30:$R/research/r29:$R/research/r28:$R/research/r23:$R/research/r26:$R/research/r27"
    uv sync --locked
    mkdir -p "$V/SYS0-R31" "$O"
    cp "$ARCHIVE/task.md" "$O/"
    py="$R/.venv/bin/python"
    "$py" "$Y/history31.py"
    "$py" "$Y/joint31.py"
    "$py" "$Y/clock31.py" cadence
    for s in primary via challenge authority wall
    do
        "$py" "$Y/trials.py" "$s" || exit 1
    done
    "$py" "$Y/extension31.py"
    for mode in transfer cal linear bounded
    do
        "$py" "$Y/installed31.py" "$mode" || exit 1
    done
    "$py" "$Y/transfer31.py" verify
    "$py" "$Y/measure31.py" primary via challenge authority wall extension
    "$py" "$Y/compare31.py" primary via challenge authority wall extension
    bash "$Y/replay31.sh" primary via challenge authority wall extension transfer >"$O/Replay.csv"

ARCHIVE 指交付目录或已封存的 c01。水平方向的每个历史独立生成，调度与超时不保证重跑一致。组内同步试验在同一隔离命名空间下开独立进程对、缓存、令牌和 Unix socket，无未来信息共享。wall 单个串行异步重放，安装版逐个串行启动。各运行的实际脚本以包含在对应目录的副本为准。开发集 dev 使用 ea25b0e 当时实现，tune 使用归档内独立脚本及 tune.json，早期 wait 不含后续 3.8 s 恢复槽。无需重跑开发集来验证事前冻结的比较。

若需按本次原始数据重建全部图表，在未封存的副本中用上面两条计分命令追加 dev tune 两个组名，再执行 plot31.py。check_export.py 固定了本归档的分母和总物理步数，只验证这次交付。重新实验应按新记录独立计数。完整回归见 regression/commands 及 extra.sh。

## 判定边界

同步实验证明的是固定初态历史和特定调度下的闭环物理能力。放权之后不再计主动末段，释放偏差单列。旧锚使用真实 reset 值。简化 E002 与本任务不互认。没有接触抓取、真实硬件、训练、LLM 或原生 I14 的新资格。
