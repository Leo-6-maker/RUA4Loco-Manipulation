# SYS0-R25　复算与证据定位

## 只看结果

直接打开 Windows 交付目录中的 Review.html。默认显示 V1 回执后的物理位移。选择“运动入口”可查看按真实时间排列的端点误差。S1 和 T1 没有 OCS2 段，其他中断试次不显示完整停止尾段。Report.html 为中文报告，Ledger.csv 按冷启动计数，identity.json 给出本地分支和最终提交。

## 标准库核验

在交付目录用普通 Python 3 执行，保持断言开启。校验程序只读压缩文件，逐项对照 WSL 全量摘要，从 CSV 重算帧覆盖、保持期合格数、回执延迟和尾段位移。不需要启动 ROS，不需要解压或安装模型。

~~~sh
python check_export.py .
sha256sum -c SHA256SUMS
~~~

Measurements.zip 带有从 c01 到 c06 的原始记录、观察器、离线预测和回归结果。省略代码生成缓存、编译库、符号链接和部分中间制品。WSL-SHA256SUMS 对应完整 WSL 目录，其中部分文件只在本机保存。Source.zip 为本地最终版本的研究代码及仓库依赖文件摘录，不含安装的控制器、模型资产或权重。

## WSL 本机重算

在保留原工程相邻目录布局、原始封存和安装资产的 Ubuntu-24.04 下执行。路径均相对项目父目录。下列步骤不启动整机，也不往封存目录写结果。

~~~sh
cd ~/projects/rua-sys0-r25-native
export R="$PWD" P="$(dirname "$PWD")"
export W="$P/wbc_mujoco_minimal"
export Q="$P/rua-sys0-r24-transfer/outputs/SYS0-R24/c01"
export O="$R/outputs/SYS0-R25/c06"
export PYTHONPATH="$R/scripts:$R/src:$R/research/r25:$R/research/r23"
export PYTHONDONTWRITEBYTECODE=1
git status --short
git rev-parse HEAD
(cd "$O/.." && sha256sum --quiet -c SHA256SUMS)
.venv/bin/python research/r25/replay25.py
~~~

replay25.py 在临时目录逐帧重建五次 OCS2 评分，核对原始 sim.bin 和 hand.map、sim2 事件、模式回执、终止故障与游标。物理 CSV、评分、Ledger、geometry、binding、equilibrium、history 均按字节比较。V1 的评分只归属该独立租约，后来 V2 的 STOP 仍然闭锁本代。重放不创建执行许可。历史输入使用已保存的选样，不重新扫描可能已变化的其他工作树。

回归命令如下。初始 uv sync --locked 已在独立工作树中执行。额外夹具来自旧工作树的只读副本，见 c06/regression/extra.sh 与 optional.sha256。已有副本时不要重复执行复制脚本。

~~~sh
unset PYTHONPATH
uv run ruff check .
uv run ruff format --check .
RUA_SIM_ROOT="$W" uv run pytest -q -rs
~~~

## 版本与索引

基线为 R24 的 ebf81ca1795533c473c2a0b9932586cc06cac02b。分支 research/sys0-r25-native-closure。各次原生代码版本可在 Ledger.csv、admission.json、manifest.json 中交叉核实。按本轮授权独立选择版本、采样规模和分析方案。原生启动使用本机原版已安装栈和隔离执行外壳，每次都有独立进程、命名空间、时钟租约和运行目录。所有代次已结束，不能重用 STOP、脉冲、启动目录或过期授权。

| 位置 | 含义 |
|---|---|
| c01/N1 至 c06/W1 | 依次为 N1、S1、T1、U1、V1 与 V2 同代、W1。各代 STOP 保留 |
| 试次下 runs/运行标识 | ros.jsonl、emergency.json、sim2.bin、hand.map、sim.bin、managed.json、early、dual、cursor、supervision、brackets 与退出记录。提前中断时部分文件不存在 |
| 各代 leases、observer、host.jsonl | 主机资格、监测器原始读数、源端证明、进程内保护和观察器源码。c05/passive 为独立探测 |
| c06/geometry.json | 先验端点对齐、刚体分解、源龄分段与实际尾段。源龄五项依次为头戳至 DDS 发送、发送至接收、接收至 take、take 至提交、提交至监督求值。含时钟对齐误差 |
| c06/bindings/results.json | 安装版规划器的 88 次只读绑定，输入另存于 samples.json。up 与 down 仅使用 R24 首个校准向量 |
| c06/equilibrium.json | 冻结增益下的静力终点预测与尾段真值。无完整尾段的试次只给估算 |
| c06/anticipation.json | 按已检查帧构造的 100 ms 间隔离线估算。只在 V1 对同一终点评分 |
| c06/historical_inputs.json 与 history.json | 78 条候选、排除理由和 40 条历史对照。final_base_diagnostic_mm 使用末帧数据，只作事后解释 |
| c06/regression | 锁定依赖、格式、静态检查、测试、E001、E002、演示与重放，最终以 closure.log 为准 |

世界 TCP 取冻结场景 x5_ee 站点，输入为逐帧记录的 27 维 qpos。时间使用单调时钟。间距以此前收到的 7 维单点策略窗为准。CSV 中 gap_mm 在首个端点之前为空值标记，停止后只能表示到旧端点的距离，回放不把它当作继续生效的目标。无证据的尾段不插值，不将模式回执视作制动完成。
