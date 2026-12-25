# SYS0-R29　复算与复现

## 先检查本地成品

Windows 交付目录打开 Report.html 和 Review.html。账本 Ledger.csv 每行代表一次新试验，G 是不接执行器的消息图。A1 和 R28 各次历史复算均不计作本轮启动。图中 H-B1Y 表示从相同冷启动历史提前切换，B1Y 是实测主动对照。真实失效区间取第一帧超限与上一物理帧之间。交互图仅为抽样展示，评分用二进制全量记录。

在交付目录运行以下只读检查，要求 Python 3.11 以上，无需 ROS、控制器或 MuJoCo。通过标准库逐项检查 Measurements.zip 与 WSL-SHA256SUMS，从原始站位、姿态矩阵、旋转四元数、桥命令和时间序列复算。压缩包内同名文件与外层摘要文件需相符。

~~~powershell
python .\check_export.py .
Get-Content -LiteralPath .\SHA256SUMS | ForEach-Object {
  $hash,$file = $_ -split '  ',2
  if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) { throw $file }
}
~~~

本机 Ubuntu 24.04 研究工作树内也可只读运行。

~~~bash
cd ~/projects/rua-sys0-r29-goal
python3 -B research/r29/check_export.py outputs/SYS0-R29/c01
(cd outputs/SYS0-R29 && sha256sum --quiet -c SHA256SUMS)
~~~

## 原始数据地图

- identity.json 提供实际代码身份、计划、R28 父树清单摘要和冻结输入。versions.json 记录每个 ROS 岛加载的源码摘要和当时工作区差异。各代运行目录内保存实际生成的 ros29.py、guard29.py、session29.py 和参数。Source.zip 是最终提交的研究与依赖代码摘录。最终程序包含后续修复，早期试验以其实际保存版本为准。
- c01/plan 保存固定计划。R28 原始失败位于上轮 c01/line/14_37_2_3_12_H。A1-history.json 来自上轮 A1/physical.csv、score.json、ros.jsonl、sim2 与 hand.map。完整原生源记录仍在 R28 的封存内。A1 附加预测脚本未运行，历史数值与本轮新计算分开。
- wire 是复现旧时间回流的安装版图，使用真实记录的三帧传感器输入。fork 是同步静态、精确前缀和多时相中断。line 是安装版管理器、OCS2、桥与仿真消费端。early 是冻结腿策略与臂 PD 下的提前释放复验。measures 保存各回合逐段分数，distances 每对取全程最小，decomposition 每行对应新求解时刻。check.log 和 optional.log 含回归输出。
- states.bin 和 ticks.bin 为小端 float64，每行 134 和 46 列。零基计数，前者第 0 列为物理步，1 为秒，2 为模式，6–32 为 qpos，59–78 为控制量，91–93 为世界 TCP，94–102 为行主序旋转矩阵。后者第 0 列为相应物理步，5–16 为臂位置速度，ROS 副本第 17 列为一基命令序号。静态 plans.bin 为 73 列，时间后是观测、10/150/300 ms、末端、10 ms 输入。distances 二进制每行 17 列，物理步、TCP、wxyz、左右指垫中心、扣除余量的距离及几何编号。最后一行额外 FK 只用于距离包络核对，任务评分排除。ROS 观察表的绝对物理步等于本代 reset 步加 floor(5n/2)。应用时间取驱动序号，不能用回调到达时间直接替代。

## 完整实验环境

依赖本机原有冻结安装、原模型、ROS Jazzy、原 R28 编译产物与 R22 净空表。交付包不分发权重、动态库或编译缓存。另开工作树，执行 uv sync --locked。设置 R 为新工作树，Y 为其 research/r29，O 为新的空输出 c01，P28 和 E 分别指原 R28、R22 的 c01，W 指冻结工作区。设置 PYTHONPATH 包含 scripts、src 和 research 下的 r29、r28、r27、r26、r23，数值线程各 1。计划由固定 SHA 导出至 O/plan。禁止在封存路径直接启动。复核 R28 与安装文件哈希，确保全部锁已释放、无控制进程、设备与网络隔离。每次只启一个仿真岛。以下为本机既有环境下的顺序，均不启动原生整机。

1. graph29.py build legacy guarded guarded2 legacy2。使用历史详情和独立无执行器图。forks.py build forks，然后 forks.py tails，首次保护中断后按已保存的 tails.json 选择独立剩余时相。任一中断都先核实退出和所有权。sweep29.py build fork prior 编译只读几何探针。运行 static29.py 和 native29.py。
2. 第一轮设计见 design.json，锁定运行程序由提交 1182e1b 和相应 scenario.json 确认。series29.py 按 confirm 指定的顺序逐例运行。不要使用新版结果替换第一批。第二轮参考 addendum.md 和实际版本。最终程序示例为 series29.py Vpost。接入层依赖 R28 的原仿真消费端。程序按每次启动独立生成，重复目录会被拒绝。
3. release29.py build 后以 B1Y B3Y B0Y B1Q B3R 的实测驱动前缀复现。程序从模型初态开始，逐步比较前缀，再在 6320 周期改用本地正常 HOLD。routes29.py line prior past 重放逐帧控制，历史静态组先用 sweep29.scan 对上轮 loop 中 14_37_2_3_12、7_28_2_1_8、0_28_2_1_8_v2 计算 past- 同名距离。analysis29.py 生成决策、配对、账本和中断，view29.py 生成离线图。回归顺序见 regression/commands。异步调度可能导致准入或中断差异。
4. 如只要核对已有结论，使用页首的标准库校验。它不会给任何动作授予写权，也不要求启动仿真。
