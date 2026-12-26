# R36 G1 首次交接给 agy

主审 041a27f2，公共合同 R36/common-v2。仅 CPU。字段类型见 [fields.json](fields.json)，[源时钟序列](sequences.json) 从公共 reducer 直接生成，顺序为 t、s、u、t−s、t−u、连续稳定源数。

```bash
python -m research.r36b.g1.interface --fields | cmp - reports/r36b/g1/fields.json
python -m research.r36b.g1.interface | cmp - reports/r36b/g1/sequences.json
```

请提供无闭包、无默认参数的模块级纯函数 `select(view) -> str`。直接按属性读 [View](../../../research/r36b/g1/interface.py)，不依赖 B 实现，可在 A 用同字段的只读记录。输入不含任务名、未来目标、脚本、种子、真值、审计或进程句柄。返回值必须在当拍 available 内。无干预选 H1。

* row 为当拍投影 52 元组，下标 0 任务拍 t，1 仿真秒，2 本体采集秒，3、46 置零，4 模式，5 代，6 活动 ID，7 忙，8:11 末端，15:18 机身，28 足掩码，30:33 物体估计、33:36 估计速度，36 估计垫，37 估计支撑，38 行走忙，42 yaw，45 站稳计数。长度米、速度米/秒、角弧度。goal_xy 和 goal_version 仅当前生效目标。余时 remaining_ticks/100。基准包 12 维，空拍全零也可发生状态变化。baseline_phase 为**拍后**阶段，phase 为拍前。op 4 交权，开爪为 op 3。
* vision_tick=s，publication_tick=u，按每个反馈包更新，含未被选中的中间拍。source_age_ticks=t−s，held_age_ticks=t−u。常态 3、0，丢一拍 4、1。vision_age_ms 含源采集延迟，不能作本体门。selected_skip 是中间未选拍数。history 为同授权、目标与放置轮次最近至多 18 个 Sample，含本拍。gap 为物理反馈空洞。startup 为前三拍。stable_count 仅累加相邻不同新源、B 支撑且速度严格小于 0.025。重复清零，跳源后至多从 1 起算。
* previous 是最近写事务 (cid, op, epoch, disposition)，last_observed_active 是 (cid, epoch, 首见拍)。descent 独立保留最近已发负 Z 下降的提议拍、起点和参考增量，active_tick 是其活动编号首次可见的代理。accepted、first_drive_step、complete 没有直接在线证据时均为 None。不得将上一帧高度或代理当成已证实的首次驱动。选择器不得访问事后事件。
* D2 可选 H1、WAIT、RELEASE、POLISH。额外 RELEASE 只允许连续 6 个稳定源且通过 A 几何门，进入 RELEASE 后下一拍才可能开爪。POLISH 复用原参数且要求尚有迭代额度。WAIT 从首个等待起按物理经过拍数 wait_elapsed_ticks 计，总计最多 18 拍，陈旧等待 stale_elapsed_ticks 最多 8 拍并含在总数内。跳拍不能重置。D3 仅在 B 桌有支撑、已离垫且有共同恢复资格时提供 H1、ARM、BASE、HOLD。三次恢复上限不变。其余拍沿用冻结状态机。

## 与 7ec92c19 的对应

[字段投影](../../../research/r36b/g1/handoff.py)保留 A 合同所需的既往可见物体三维位置、速度、末端高度、估计支撑、垫及历史命令时钟，当前样本单列。所有数据取自已经发布的可见投影。stale_wait_count 按实际提交的陈旧等待次数，wait_elapsed_ticks 按物理经过拍。H1 默认动作取冻结步骤的阶段与实际包。

只有本任务本代独占的 MOVE 负 Z，已绑定唯一实际写时钟，且在写后发布、新鲜、同代的反馈中见到同一 ID，才可以在 A 的状态枚举中映射为 accepted。依据是 [plant34 的 MOVE 分支](../../../research/r34/testbed/plant34.cpp#L822-L846)，busy 与越界均不会安装该编号。记录以 accepted_basis=unique_active_id_after_send 显式标注推断。此处 sent_tick 是写前最近可见反馈拍，实际发送另用单调纳秒计。ACK 本体、精确受理时间、首次物理驱动、执行完成仍未知。严禁映射为 applied。尚未看到新活动 ID 时维持 unknown，不能对该下降追加主动改选。机上真值复核只在物理判定封存后进行。

[FX v2 独立复核](fx_v2.json)读取 A 的 inputs.json，核 Git blob 4405b428586acd17b40e8a0d4f509fb45c85e66b。没有将只给出 Z 的先前下降补成完整三维真实动作。夹具里的 applied 是合成输入，不能代替现场回执。
