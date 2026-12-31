# B1.2 发送前仲裁与撤权

主审版本 e2156d9f18ea5fc6740f3489d0185a31cc163cec。G2 固定在 3e1ef948f1b02eaeb658642f348551ee163fccc4。只读结算修复在 4e055fd03da3a03c9c6d8fad93c0d9a869270f67。本次另交行为改动。原 15 格和 R34 未改。无新整机启动或参考写入。

## 从观测到发送

[四条收端拒绝的逐帧证据](timing/CHRONOLOGY.md) 表明，旧反馈中的空闲与随后接纳前一条动作共用一个 tick。下一帧才显示忙碌。从原反馈到真实写前最后反馈相差 40–110 ms，同时这 180 条延时组动作在对应帧的采集年龄均为零。不能用帧间隔代替采集年龄。[明细](timing/all_commands.csv) 分列提议、排队、RPC、写入、接收和首次应用，壁钟和仿真时钟分别计量。

共同基线 R0 在原有检查之外，在等待及 XR 派发之后重核当前反馈、权限、owner、模式、代次、保护、截止、有效性及操作所需站姿。保留采集年龄 25 ms、四足支撑、55 步、速度与偏航门槛。取消不等待新鲜采集或静稳。保护记录、权限异常和代次错配不能发送。同步只允许 R0。R1 仅适用于异步，在此基础上仅对 ARM 增加两项检查。正忙或未在写后反馈中见过同代上次 ARM 被选用时，本地撤回。未使用事后 last_submit。没有接收证据时不推断收端拒绝。

[固定历史输入回放](gate_replay.json) 逐帧维护上次选择，冻结判定后才比对收端结果。R0 允许 270 条 ARM。R1 对 Direct 1008 和 XR 1008、1013、1086 判定忙碌。266 条已接纳 ARM 全部放行，含参照 59、公共 Direct 93、XR 114。另 862 条两组一致。原机这四条都可用忙标志检出，未见上一条选用的门仅获 CPU 缺帧测试支持。两条 +40 ms 历史任务仍为 unknown。固定后继提议的离线判别无法估计重新决策后的交付收益。

[同步 CPU 对照](sync_replay.json) 只将三条参照的反馈喂给冻结 H1，累计 9,701 帧，233 条非空提议。F1、F2 的声明为 2145、3557，F8 于 1157 拒绝。动作字节、阶段、策略摘要与历史逐项相同。无验证者的 EOF 均为 unknown。异步重决策、真实调度开销与三路新物理轨迹仍待测。

## 取消和回执

策略在副本上运行，发送确认或实际空步才提交。未发送只消耗 ID，保留观测与时钟，恢复阶段、指令时刻、迭代与恢复预算。旧 ID 不能重用。已写未决保留原 SQLite 记录，只读对账，明确 busy 单列拒绝。受信任单写者在同一临界区内串行化最终写与撤权栅栏，等待、SDK 调用和接收均在其外。记录申请、栅栏、写入起止与先发集合。仅通过重新授权的停止所有者可在旧运动 ACK 未决时执行取消，后续释放还需观察新代次与稳定站姿。旧权限、未决取消和重新授权失败均不能绕开。应用时钟缺壁钟证据时不以物理步填补。新进程没有自动恢复写权。

[并发测试](../../../tests/r35b/test_arbitration.py) 用事件和本机 SEQPACKET 控制授权后未写、临界写入、已写未收、已收未用、丢 ACK 后重开账本五种顺序，逐一覆盖正常和取消。旧所有者在栅栏后写入 0 次。失联试验中的停止通路用可重新授权的 CPU 替身。真实 XR 权限服务失联时仍需保守停止，未证明该场景下的物理取消。

[真实 SDK 隔离回环](xr_veto.json) 只写内存。第一次把未发送报成 failed，上游停用端点，第二个 ID 未进入回调。修订后显式回传 withdrawn，RPC 成功仅证明该撤回回执已传到，sent=false。ID 2 仍能由原所有者提交，撤权后 ID 3 被拒，新所有者的 ID 4 成功。内存仅收到 2 和 4。未知、错配或错误终态仍封锁会话。两次记录均保留。

## 复算

本阶段原机 219 项 CPU 测试通过。新增文件摘要见 [清单](b12.sha256)。前三项无需 SDK 和原机数据。后四项在原机执行，最后一项需要已装固定 SDK，脚本内部申请非阻塞共享锁并隔离网络、设备和缓存。输出勿写回旧目录。

~~~sh
sha256sum -c reports/r35b/b1/b12.sha256
python3 -I -B research/r35b/b1_timing.py
uv run --locked pytest -q tests/r35b/test_{arbitration,b1_timing,gate_replay,sync_replay}.py
.venv/bin/python -B -m research.r35b.gate_replay "$RUA_B1_ARCHIVE" | cmp reports/r35b/b1/gate_replay.json -
.venv/bin/python -B -m research.r35b.sync_replay | cmp reports/r35b/b1/sync_replay.json -
.venv/bin/python -B -m research.r35b.settle_replay "$RUA_B1_ARCHIVE" | cmp reports/r35b/b1/replay.txt -
.venv/bin/python -I -B research/r35b/xr_veto_probe.py
~~~
