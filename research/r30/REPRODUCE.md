# SYS0-R30　证据与复算

## 交付目录

打开 Report.html 和 Review.html。交互页可在无网络环境下显示原生中断、主对照每个切换点、复验抽样、离线持续输出导致的接触及第二拍限幅风险。曲线使用实际记录，时间轴为仿真毫秒。空间视图由接触相关两段胶囊体的三维中心线与半径投影生成。浏览器不会发送指令。

Source.zip 从最终本地提交导出研究代码、测试、相关协议和配置。Measurements.zip 保存 c01 证据，不含编译产物、动态库、控制器权重、工作区依赖和缓存。缺省不分发完整冻结安装。身份与冻结指纹见 identity.json，原始路径见各个 inputs.json。Windows 目录清单为 SHA256SUMS，WSL-SHA256SUMS 是本机完整研究树输出清单，含交付压缩包排除的项目。先验证外层，再运行包内独立复算。在交付目录用 Python 3.11 以上执行，只需标准库。

~~~powershell
Get-Content -LiteralPath .\SHA256SUMS | ForEach-Object {
    $hash,$file = $_ -split '  ',2
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) { throw $file }
}
python .\check_export.py
~~~

复算器逐项比对压缩记录与 WSL 清单。它从实际驱动和状态重新核对切换索引、首拍第二关节需求、尾段传感器扫掠、指垫间隙、最后一秒关节漂移、接触事件时序和 403 对下界账目。逐行比较原生控制快照与重积分的可匹配时刻，复查最后六次 HOLD 电机刷新。独立物理重积分还需本机同一模型和 MuJoCo 3.2.7。两个层次均已在本机完成。

## 原工作树只读复算

~~~bash
cd ~/projects/rua-sys0-r30-stop
export R=$PWD Y=$PWD/research/r30 O=$PWD/outputs/SYS0-R30/c01
export W=$HOME/projects/wbc_mujoco_minimal
export G=$HOME/projects/rua-sys0-r25-native/outputs/SYS0-R25
export P28=$HOME/projects/rua-sys0-r28-owner/outputs/SYS0-R28/c01
export P29=$HOME/projects/rua-sys0-r29-goal/outputs/SYS0-R29/c01
export E=$HOME/projects/rua-sys0-r22-clock/outputs/SYS0-R22/c01
export C=$W/src/ctrl/rl_sar/src/rl_sar
export PYTHONPATH=$R/scripts:$R/src:$Y:$R/research/r29:$R/research/r28:$R/research/r23:$R/research/r26:$R/research/r27
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
(cd "$O/.." && sha256sum --quiet -c SHA256SUMS)
.venv/bin/python "$Y/check_export.py" "$O"
.venv/bin/python - <<'PY'
from branches import check, obj, o
from abort import score
from clearance import certify, forbidden
from forecast import scene
import json
check()
assert json.loads(json.dumps(score())) == obj(o/'A1/score.json')
m=scene()
for p,row in zip(forbidden(m),obj(o/'proof.json')['pairs'],strict=True):
    assert json.loads(json.dumps(certify(m,*p)))==row
print('native interruption and geometry rechecked')
PY
~~~

## 试验与复算路径

本次研究没有新增远程计划树。新研究树基于 R29 实际提交。原生 A1 继承普通站立观察入口，没有任务发布器。prepare30.py 与 single.py 读取 R25–R29 血缘、时钟身份、独占锁、冻结安装和当前代次凭据。实际只启动一次。A1.log、A1/admission.json、A1/runs、leases、host.jsonl、STOP、A1_after.json 及 native_error.log 是完整链。共享保护触发已经终结本代原生任务。该代的许可和站立入口均不能重用。abort.py 专门处理无 B 的中断，不能以此获得完整回合成绩。

独立数值复现必须使用新的空白输出目录，保持原树只读。需要同一 R29 封存、仿真安装、模型、编译器、冻结库与无设备无网络隔离。研究包未包含外部模型安装，独立校验不依赖重新开机。

- branches.py 的 build 从实际 R29 early/plant.cpp 生成研究副本，编译自有驱动程序。pilot 的 9 条另计。full 逐一覆盖 N0、P0，check 对 7 个保留历史各测 39 点。每次重走相同前缀，只有原 HOLD 切换位置变化。批次之间串行，隔离岛内 4 个无网络进程并发。最终代码保留第一组 64 条及其余每组最多 32 条的组织。新批处理能明确标记限幅。旧第一批由 891fe30 运行，原始日志里的 error 和非零结果保持原样，runner_initial.py 保存首次分类源码。之后使用 be888b3 的分类逻辑。版本按每批 scenario.json、inputs.json 和 islands.jsonl 追踪。
- 每个批次的 expected.bin 为 R29 原记录，宽度 134。prefix.bin 为 46 列驱动历史。小端 float64。切换索引 i 和 shift 对应步数 floor((1300+shift+i)×5/2)。子目录 states.bin 是 76 列，0–26 为步后 qpos，27–52 为步后 qvel，53–72 为施加的控制量，73–75 为驱动读到的世界 TCP。ticks.bin 17 列，0 为步号，1 为周期，5–10 为锁存臂位置，11–16 为目标速度。第 0 行的 TCP 在前一步积分初态采样。Ledger 的 tcp_mm 按物理状态同步，stream_peak 只用传感器流，sensor_peak 还用 FK 补齐末端。早停分支必须保留 veto.csv。首拍限幅在写入合格状态前中止，不能从空流推断零运动。
- clearance.py 生成 proof.json，初版保留为 box.py 与 initial_box.json。exposure.py 的 build 编译 contact.cpp。A1、P0、N0、V1、U1、V2、W1、R30 分开读取控制序列。A1 指 R28，R30 指本轮。input.bin 每行 76 列为绝对步号、到下一条的步数、选取位、qpos、qvel 和 20 路输出。baseline.bin 为 60 列，前 53 列 q 与速度，随后支撑掩码、最小净空米、几何号对和 TCP 米。R30 的零时刻加载假设与失败的初次尝试见 initial_zero_motor、timing3.log 与 timing4.log。
- replay.py 的 build 和 pending 重新从初态积分共享前缀，按索引复制离线积分历史并独立重放全部有记录后缀。study.py collect 复核后缀和重建账本。missed.py 按 9 个历史名生成 intervals，原调度的下一拍必须与冻结命令完全一样。witness.py all 重算 22 个首接触见证。native_tail.py 校验真实中断末段和控制锁存。decision.py 和 view.py 生成 gate.json 和交互页。只在空白副本重新生成这些文件。
- events.csv 与 recheck 内 delay_status 的编码为 0 到观察上限，1 非足接触，2 失支撑，3 高度，4 已失去严格正余量。接触和支撑先于几何下界判定。每个暴露反例都来自独立的离线积分，未向原生系统施加延迟。intervals、timing、examples、recheck 中的行不计作额外原生试验。
- 运行中的初始编译错误、首次限幅分类、原生检查路径、原评分器缺少 B、冷重放起始假设与两种扫掠时基的复核差异均留在证据目录。regression 与 final_checks 保存回归清单与结果。工作区原始记录不上传。

完整结果定位见 [中文报告](Report.html) 与 [原生标准](../docs/protocols/E003_NATIVE.md)。
