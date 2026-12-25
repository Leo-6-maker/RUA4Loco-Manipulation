# SYS0-R28　复算说明

## 交付包

打开 Report.html 阅读报告，Review.html 选择相位并播放。选择 A1 可查看完整原生自然保持。选择 R 和 Y 比较固定原点返回。拖动时间轴越过 HOLD 可检查末端二次移动。原生按主机单调时间，副本按 MuJoCo 时间。长曲线有抽样，不能用图上点数替代全量判定。

身份文件 identity.json 固定 R27 应用基线、R28 最终提交、分支、源仓库、历史清单摘要、冻结输入和运行环境。Source.zip 为该提交的研究代码、脚本、测试与配置。Measurements.zip 包含 c01 下原始物理记录、运行参数、生成的自有适配源码及失败日志。排除二进制程序、缓存、目标文件、动态库与模型权重。完整本机记录位于 WSL 工作树 outputs/SYS0-R28，校验清单在该目录及 c01 各有一份。全量安装与原生环境不随交付包分发。

在交付文件夹中以 Python 3.11 或更新版本运行，只读，无需 ROS 或模型。命令在 Windows PowerShell 中执行。

~~~powershell
python .\check_export.py
Get-Content -LiteralPath .\SHA256SUMS | ForEach-Object {
    $hash,$file = $_ -split '  ',2
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) { throw $file }
}
~~~

校验器逐项读取压缩包并比对 WSL-SHA256SUMS，再从原始 states.bin 和路径文档独立计算每代 B、各段 RMS、峰值、原点末秒、H/C 及原生 A1 距离。包内相对路径和文件名使用 UTF-8。可先在 WSL 完整树运行 sha256sum --quiet -c SHA256SUMS。不要在封存目录里生成新试验。

## 本机无写入复核

~~~bash
cd ~/projects/rua-sys0-r28-owner
export O="$PWD/outputs/SYS0-R28/c01" Y="$PWD/research/r28"
export W="$HOME/projects/wbc_mujoco_minimal"
export PYTHONPATH="$PWD/scripts:$PWD/src:$Y:$PWD/research/r23:$PWD/research/r26:$PWD/research/r27"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
.venv/bin/python "$Y/check_export.py" "$O"
.venv/bin/python - <<'PY'
from quant28 import o, audit, scene, obj, encode, load, replay
import json
m = scene()
scores = obj(o/'scores.json')
for key, row in scores.items():
    group = row['group']
    d = o / group / key
    replay(m,load(d)[0])
    assert json.loads(encode(audit(d,m))) == obj(o/'verified'/f'{group}-{key}.json')
print(len(scores))
PY
~~~

原始输出完整复算需匹配的场景与原生安装，路径与文件摘要见 identity.json 和各组 build/sha.json。仅在新目录重新生成派生量时，可以将 Measurements.zip 解到空白目录，把 O 指向解出的 c01，把既有 verified 目录保留在另一处，按顺序运行 factor28.py、quant28.py lab transfer loop line、collect28.py、boundary28.py、view28.py、check_export.py。quant28 会跳过已存在的逐案派生结果。原生 A1 的评估还可在可写副本使用 research/r25/assess.py A1，并与 A1/score.json 比较。不要把无原生环境的静态复核当成新的物理复验。

## 生成路径与运行参数

本轮没有另行指定远程计划。原生基线来自本机 R27。R25、R26、R27 的上轮封存分别核对 1,198、4,351、3,978 项。原生 A1 对应 f72c2b2。prepare28 保持 R25 监督入口和校验的时间租约，读取历史身份、原生二进制和净空约束，native28 限定自然保持。A1.log 保留只读预测器路径错误。当前树仅修正了这一附加进程的定位。封存后不再使用该代租约、代次或路径。host.jsonl 记录 1,706 次主机检查，时钟健康和无跳变检查均通过。A1/score.json、runs 下的 ros.jsonl、sim2.bin、hand.map、监督日志和 HOLD 链为原生证据。

新副本实验使用新的空白 O、同一冻结安装、隔离命名空间与只读输入。B 环境变量指向封存的 R27 c01，F 指向 R26 c01。始终逐个运行，先核对无人占用，退出后再核对释放。生成隔离数值实验的阶段顺序为 stage28.py，matrix28.py scout，matrix28.py cycle，return28.py，matrix28.py replica，transfer28.py build，transfer28.py pair，transfer28.py confirm。所有实际名称及提交见 starts.jsonl，各组完整设计由同名 JSON 固化。未执行的备选设计不计入实验。命名中的 7、14 为静态向量维度，最后的数字在 transfer 表示相位。N、I、P 为自然、I7、I14，J、K 为延迟，X 为单轴灵敏度。lab 下的每个实验目录有 decisions.csv，记录代次、驱动序号、旧端点距离、候选距离与选择位。

ROS 隔离副本先用 loop28.py build 生成 loop，再以 RIG28=line 和同一 build 子命令生成 line。运行时以文件夹名为 loop28.py 参数，保留对应 RIG28。先 loop 的自然和单点组，再 line 的 H/C 配对与连续组。每组名称依次表示维度、开始检查的驱动序号、代数、相位、启动偏移及可选方法。相位 0、1、2、3 分别搭配 +24、+8、−18、+12 个驱动周期。每个完成实验保存实际执行版本 ros28.py、scenario.json、events.json、policies.json、commands.json、samples.json、markers.csv 和二进制轨迹。完整 line 还记录 paths.json、windows.json 和 evidence.json。两次中止的原始文件单列保留。后缀 new 标记旧时间戳冲突后重新启动的整对。每一轮使用独立进程与新建场景。异步调度会改变窗口数量、首个可申请周期和结局，复验应报告所有尝试。

运动以旧目标为锚，世界坐标使用米。所有路径保留首尾点，51 点，2.5 秒五次曲线，原管理器每次按当前 MPC 时刻绑定、滚动发布 2 秒窗口。封存的是实际求解目标及首条策略的接收时刻。无唯一选用编号，不能拿发布时刻冒充关节选用。Y 仅在第二段左乘世界 Z 旋转，角位移 −0.026 rad。R/Y 的活动观察期一致，早到后不再提交，继续站立，HOLD 不等待预测器。稳定期按 500 Hz 全量物理步复核，当前请求在驱动周期重新检查。

## 证据定位

- Ledger.csv 给出每代静态窗口和失败状态。scores.json、pairs.json 为逐例结果与事先成对的 H/C 比较。results.json 统计后端、样本和请求。
- states.bin 与 ticks.bin 为小端双精度，宽度 134 和 46。按零起点，states 的 0/1/2 列为物理步、秒、模式，4/5 为支撑掩码和其他接触数，6 至 32 为 qpos，91 至 93 为世界 TCP，94 至 102 为朝向矩阵，118 至 123 为臂执行器力。ticks 的 0 列可直接连接物理步。ROS 副本第 17 列是已消费命令的序号（从 1 开始），0 表示未采用外部命令。
- factors.json 给出各方向几何分解，boundaries.json 保留提交、策略到达、尾段扫掠与离线平衡预测。夹具与测试详情在 regression、check.log、optional.log。independent.log 记录最终代码重新计分的逐案一致性。
- 原生整机、安装版 ROS 驱动的副本、数值副本的结果只在各自层内解释。无外部模型调用，无接触任务，无真机。
