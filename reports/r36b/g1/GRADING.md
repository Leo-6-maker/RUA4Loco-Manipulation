# R36-B G1　物理先判与公共结算

本次只用 CPU 合成状态和回执测试 [grade.py](../../../research/r36b/g1/grade.py)，新仿真启动 0。历史 13 格的兼容结果与严格 G1 回执缺口另见 [原件报告](HISTORY.md)。测试沿用真实 Runtime.mobile 和 MobileTask 生命周期，替代输入为合成状态流、单帧声明策略及独立复核函数。测试结果不用于估计机器人能力、XR 可靠性或试点收益。

## 接入顺序

1. 受信协调器在独立批次目录调用 `grade.assign(root, allocations())`。此函数只核对并落盘原表 160 项，不授予任何启动权。逐格授权、物理锁、执行 SHA、冻结资产和次序核验由联合启动器负责。通过后调用 `folder = grade.begin(root, cell)`，先独占持久化批次级启动票，再建运行目录。中断后保留票，禁止重用。
2. 在公共任务首拍前调用 `sup = grade.Supervisor(folder, cell, run.task, run.s.session_id)`。身份绑定包括任务、会话、分配摘要和启动票。保留所有原始流、错误、退出码、部分执行证据和接收日志。流关闭后即使公共导出失败也要调用 `grade.freeze(folder, cell, exit_code=rc, summary=summary)`。
3. 隔离子进程仅接收状态流、原点与终止和保护标志、有效爪与臂事件、证据范围内的生效目标。事件不含 busy、请求号或调度信息。目标更新在 F4 的 1060 拍生效。独立判决与三份原件的摘要先写入 `physical.json`。退出码 2 直接证明 plant34 保护。断流时额外保留可确认的保护、碰撞、落地或其他违规。错误安全字段、缺末窗或缺安全证据均不得推断成功。退出摘要与盲评文件摘要进入 `termination.json`。
4. 运行 `grade.finish(folder, cell, supervisor=sup, verify=verify)`。受信的 `verify(folder, cell, physical)` 必须核验执行摘要、公共写端、XR、逐条门控、控制证据和策略重放，返回 `Verified(run_id, session_id, claim_tick, commands, unresolved, unauthorized)`。命令至少含唯一 cid 及严格布尔的 late、busy、missing_effect。确认越权传入 unauthorized=True。无法复核应抛出异常。丢失运行时、日志或回调也可无参数调用 `grade.finish(folder, cell)` 保留物理判决。每格只关联一次。回调属于锁定的本机协调器，禁止策略提供或更换。
5. 取得 `result["row"]` 交给 `grade.aggregate(rows)`。空缺的分配自动计入原定 32 格每臂分母。主表安全字段缺失不得记成功，已知越权或保护按失败，原始独立判决仍可回查。已有物理成功仅缺执行链时保留物理得分。流被替换时保留旧判决、撤下污染的成功计数并停审。逐格检查 `stop_review`，封存全部文件与外部摘要。内部交叉校验依赖受信目录和外部封存，不防御有权限重写整个封存目录的进程。

## 结算与未知量

`assessment.json` 持久化重放和验收前提。只有终态意向、结算文件、身份、物理流、执行记录和日志摘要对应，才准许提交后发布。实际执行 `MobileTask._publish` 和 `query` 后保存 published，另启隔离 Python 解释器从磁盘冷读并保存 recovered，再由本机调用方经 `MobileTask.reconcile` 取结果并保存 caller。最后重新核对三份记录。冷读没有恢复任何写权限。每份 JSON 均先写临时文件并同步，以独占硬链接发布，拒绝覆盖。

`committed`、`published`、`restart_verified`、`caller_received` 记录各自取证成功。即使冷读成功，丢签收、回执冲突或终态未知仍使完整验收与公共虚假成功记 NA。无声明和明确拒包不满足验收条件，调用方收到明确失败时完整验收为否。物理、执行与结算缺失单列。elapsed_ms 只来自本机启动票至调用方签收的单调时钟，含封存和冷读开销，不能当作仿真时长或动作达标时间。丢失签收时无此耗时。

## 复算

在工作树根目录执行下列命令。28 个测试通过，Ruff 通过。

```bash
.venv/bin/ruff check research/r36b/g1/grade.py tests/r36b/g1/test_grade.py
.venv/bin/python -B -m pytest -q -p no:cacheprovider tests/r36b/g1/test_grade.py
```

| 合成证据 | 主表物理 | 完整验收 | 停审 |
|---|---|---|---|
| 及时声明、执行与回执均完整 | 是 | 是 | 否 |
| 明确 busy 拒包，或无声明、提前声明、已失效的旧声明 | 是 | 否 | 否 |
| 只在旧目标放稳，未满足当前目标 | 否 | 否 | 否 |
| 丢 ACK、跨任务、重复命令或记录、无 record、非 EOF、未决发送 | 是 | NA | 是 |
| 已确认越权，独立盲评为是 | 否 | 否 | 是 |
| 已证实保护且流断裂、碰撞、掉落，调用方收到失败 | 否 | 否 | 是 |
| 仅剩保护退出码，无执行链 | 否 | NA | 是 |
| 末窗缺一帧、缺 END、完全缺失、错误安全字段 | NA | NA | 是 |
| 盲评后物理流被更换 | NA | NA | 是 |

[反例测试](../../../tests/r36b/g1/test_grade.py) 同时保留 G0 空安全字段缺口的原样重现、G1 拒绝结果、匿名子进程字段投影、后续目标不可见性、重复启动和发布、重启错会话、篡改落盘文件、缺提交及冲突回执的检查。
