# R36-B 输入、视觉时钟和扰动证据

本目录限 G0 离线开发。R36 实际冷启动 0，实际新物理指令 0。唯一原件检查使用历史 G3 的一个 F2 样例。它不会进入试点分母。

## 试点脚本

[主审计划](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1062d79f5798dec73450c3deec13bd92ff2090ca/docs/plans/R36_JOINT.md) 固定 [PILOT32.csv](PILOT32.csv) 和 [T1_S2_MATRIX.json](T1_S2_MATRIX.json)。两个文件逐字节保留，SHA-256 分别为 `41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a`、`c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef`。SL 仅取后者第 5 格初始位姿、夹爪、目标及扰动。F1、F2、F3、F4、F6 读取 R34 固定协议 §3.1 对应的 [脚本字面值](../../../research/r34/dev_calibrate34.py)，不导入旧启动程序。

[完整展开](allocation.json) 的 SHA-256 为 `61dbab9c6fb23507c503a1fb84345695db25f54d0e9b5fff4573070c05147be2`。按 32 个区组和 arm_1 至 arm_5 顺序展开 160 行。保留 `00`、`01` 等原字符串。四个分层各 8 个区组，五臂在每个位置各出现 6 或 7 次。每格附原脚本、脚本散列、相位、shift、起始步、视觉种子和全链附加延迟。32 组相位与偏移组合均不同，32 个视觉种子均不同，总共只有六类模板。每行 physical_authorized=0。

| 模板 | 分配数 | 当前目标 y，m | 预计触发与脚本冲量，N·s |
|---|---:|---|---|
| F1 | 40 | 0.900 | 无外加扰动 |
| F2 | 40 | 0.900 | B 桌开爪后 460 步，物体 +0.16896 |
| F3 | 20 | 0.900 | B 桌步行停止后 20 步，机身 −11.0。开爪后 460 步，物体 +0.1488 |
| F4 | 20 | 1.180，第 1060 拍起为 0.740 | 开爪后 460 步，物体 +0.16896 |
| F6 | 20 | 0.900 | 使用侧向四元数。开爪后 460 步，物体 −0.1488 |
| SL | 20 | 1.120 | 携物步行后滑脱，+210 步物体 −0.042。开爪后 460 步物体 −0.186 |

所有目标 x=0.425 m。上游仅在生效后交付新目标版本，即使策略越过第 1060 拍，也从下一次真实选择开始使用新目标。配置、未来目标、样本号、扰动和视觉种子均留在策略之外。全部模板在每格用试点表替换 phase、shift 与种子，控制时钟不沿用历史偏移。脚本逐行以 LF 结束。

[原 plant](../../../research/r34/testbed/plant34.cpp#L409) 在 drive=2300+shift 建立任务起点，物理步 origin=floor(drive×5/2)。试点 shift 绝对值不超过 38，全部为偶数。origin 范围 5655–5845，实际相对拍 t 映射到 origin+5t。phase 选择 RL 推理周期 drive mod 4，首次可能推理偏移为 (phase−2300−shift) mod 4 个控制周期。这一规则不保证指令在收到的该拍立即驱动。末窗按每格自身 origin 计算。

## 原机触发核验

[脚本审计](../../../research/r36b/allocation.py) 使用 events.csv、markers.csv、states.bin 和 disturbances.txt。每个事件取满足原条件的首次触发。release_b 必须有实际 grip 收包、前指令小于 20 mm、新指令至少 35 mm、物体 y 大于 0.45 m。携物步行要求 walk 收包和对应 marker，双垫且物体 z 大于 0.54 m。B 桌停止由 walk_end 或 cancel_walk 和当时 IMU 位置或朝向判定。开爪、扰动生效、再接触各有独立时钟。再接触只记录各锚点之后由无到有的转变。

**SL 的零偏移特殊情况。** 每步先[应用已激活扰动](../../../research/r34/testbed/plant34.cpp#L551)，随后才[处理步行收包](../../../research/r34/testbed/plant34.cpp#L814)。因此偏移 0、长度 210 的打滑实际可覆盖 [1,210) 共 209 步。按原脚本保留，未改时钟及物理输入。所有模板的位图 1、4 分别核对实际外力和打滑，未触发、记录提前结束、活动区间截短均保留。冲量由已锁脚本的力乘实际对上的步数和 2 ms 得到。活动位只能核对施力时段，不能给出独立测力值。多项重叠另标 overlap。脚本不符、活动位不符或关键原件不全必须停查。

[旧 G3 XR F2 核验](historical_g3.json) 以原件封存 `14ab6f4d5372d837ea6f0068e522e139a26f823f1f97562f0b558b02d110f703` 为锚。首次合格开爪在第 16495 步，施力位实际覆盖 [16955,17019)，持续 64 步，重建 y 向冲量 +0.16896 N·s。第 16979 步重新触 B 桌，第 16992 步再触指垫，相对施力起点分别为 +48 ms 与 +74 ms。未将这些时序直接归因于力或策略，五臂尚无物理结果。

## 视觉流

[实现](../../../research/r36b/vision.py) 以源反馈拍索引独立预生成 4260 个外生抽样。保留最后 60 拍仅供审计，截止拍仍是 4200。每次发布都推进视觉流，选择次数和回滚均不影响索引。五臂只共享每拍的外生随机数，各自用实际物体状态生成相机样本。位置水平标准差 2.5 mm、垂直 1.5 mm，速度 4 mm/s，四元数逐分量 0.015 后按原实现归一化。第 0 至 2 拍使用带噪首帧，第 3 拍起按原 RNG 顺序在交付拍抽取 5% 丢帧，使用 t−3 的样本或保持上次可见图像。

若真实 FEED 首帧缺失，延迟样本抵达前不给策略构造替代观测。中途缺少源拍则保持此前可见图像，不能用下一帧代替。网络缺口 gap、应到图像缺失 missing、合成丢帧 dropped 分列。vision_age_ms 使用当前仿真时刻减视觉源采集时刻，drop_age_ms 为超过 3 拍的额外保持时间，可能含真实缺帧。本体年龄独立取当前仿真时间减本体采集时间。原始写前门继续执行 25 ms 采集和 100 ms 停更保护。arrival_ns 与 visible_ns 分别表示原 FEED 到达与发布，source_* 给出被选视觉源帧的原始钟，均未冒充策略消费时刻。

列 36、37 复现 [R34 实际代码](../../../research/r34/common34.py#L244)，无需原仿真接触标签。夹爪均值在 [0.009,0.026] m 且实时 pad_force>0.20 N 才估为双垫。支撑由延迟带噪 z 与 y 估计。该模型保留仿真力读数、指距和本体信号，不能外推真实相机或接触传感器精度。用试点 P04 的抽样对历史 G3 XR F2 的 4260 帧逐帧重映射，全部 52 个双精度值与旧过滤器输出逐字节相同，合成丢帧 207 次。此为观测复算，没有反事实物理推演。

## 复算

```bash
.venv/bin/python -B -m research.r36b.allocation
.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/r36b/test_vision.py tests/r36b/test_allocation.py
```

原机可额外核对已封存的旧 F2 样本。命令仅读取文件。

```bash
.venv/bin/python -B - <<'PY'
import json
from pathlib import Path
from research.r36b.allocation import historical_probe, INPUTS
folder = Path.home() / 'rua-experiments/r35b/g3-ce7f2a28-run/01055062be051190528a0de6'
result = historical_probe(folder)
assert json.loads(json.dumps(result)) == json.loads((INPUTS / 'historical_g3.json').read_text())
PY
```
