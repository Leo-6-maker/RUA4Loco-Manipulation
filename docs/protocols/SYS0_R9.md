# SYS0-R9 ｜ 执行与复核索引

权威计划提交为 `6541ff0de56e53047a28f1967f3d31bd2abc8dfc`，抓取时 FETCH_HEAD 相同。工作树从本机 R8 `7d044cdc76a963df3bafe013c0a8b3a39634d1b3` 创建。原始计划、协议、队列、案例均从计划提交取出，保存在本机 `outputs/SYS0-R9/m01/authority`。本文记录本地执行差异和证据路径。

## 可直接执行的只读检查

在 R9 工作树根目录保留兄弟工作树和安装位置。以下命令不启动 ROS、仿真器或历史调度。

```bash
export PLAN_SHA=6541ff0de56e53047a28f1967f3d31bd2abc8dfc
git rev-parse --verify "$PLAN_SHA^{commit}"
for p in plans/SYS0_R9_MACRO_DISPATCH.md protocols/SYS0_R9_VALIDATION.md plans/SYS0_R9_QUEUE.json plans/SYS0_R9_CASES.json
do
    git show "$PLAN_SHA:docs/$p"
done
uv run --locked python scripts/r9_campaign.py inspect
uv run --locked python scripts/r9_finish.py verify
uv run --locked pytest -q tests/unit/test_r9_budget.py tests/unit/test_r8_supervisor.py tests/unit/test_r8_handoff.py
```

## 阶段与本地证据

路径相对 `outputs/SYS0-R9/m01`。以下为已执行命令的脚本部分，WSL 采用 `uv sync --locked` 产生的虚拟环境。每个已登记槽位只消费一次，不能重新运行换结果。

| 阶段 | 脚本与参数 | 证据 |
| --- | --- | --- |
| A0 | `scripts/r9_audit.py` | `A0/evidence_index.json`，105 项 R8 引用及三份 R6 原始来源 |
| M0 | `scripts/r9_contract.py` | `M0/contract.json`，门槛、派发位置、提供者、评分代码与上限 |
| X0 | `scripts/r9_exit.py` | `X0/previous.csv`、`candidates.csv`、`installed.json`、`packages.txt`、`R0-06.json`、`R0-08.json`、`original-stderr.txt` |
| X1 | `scripts/r9_diagnostics.py D1-S`，然后 D2-D、D2-A，最后 `scripts/r9_gate.py` | 各槽中 `account.json`、`identity.json`、`listener.jsonl`、`source.jsonl`、`launch.log`、`island.log`、`trace`、`trace_summary.json`。总表 `X1/exit_coverage.csv`、`X1/gate_decision.json` |
| M1 | `scripts/r9_m1.py` | 初版 `M1/exception.txt` 和六份已开始记录。一次修正后 `M1-f1/contract.json`、`prefix.json`、`dispatch.csv`、`dispatch_chain.jsonl` |
| Studio | `scripts/r9_finish.py review`，Windows 项目环境运行 `SYS0-R9/review.py --test` | `tests/review.json`、`windows.log`、`windows.sha256` |
| Z0 | `scripts/r9_finish.py seal` | `Z0/trials.csv`、`pairs.csv`、`cases.csv`、`interrupted.csv`、`native.json`、`post.json`、`reports.json`、`tests.json` |

M1 每个子目录中，`book.sqlite` 是单次许可账本，`caller.jsonl` 为调用端，`receiver.jsonl` 为独立接收端窗口，`outer.jsonl` 记录原 mark，`status.json` 是两个进程返回码。接收窗口从打开到写管道 EOF。记录不完整判 UNKNOWN。实收为零时，用是否已消费意图区分正常拒绝和未送达。每组保留原始 token、请求、真实单调时刻和观测逻辑时钟。两种时钟不相减。原生物理动作未发生，独立物理结果为 NA。

R8 来源 `../rua-sys0-r8/outputs/SYS0-R8/v01`，封存根摘要 `85b6110489a79bf80cfe0c582c1bcf66907056d7ff2fc138309a478d17453f36`。R6 来源 `../rua-r6-wbc/outputs/SYS0-R6-WBC-HARNESS/c02`，直接核验 W0-02、R0-06、R0-08 的文件。未复跑既有 22 轮。`ledger/*.json` 为原子预占与完成事件，`state.json` 为检查点，`NEXT.md` 提供下次只读检查命令，`seal.json` 覆盖本轮归档。原 R8 队列和原生重发均关闭。

[中文报告](../../reports/SYS0_R9.md) · [维护者复核](../../reports/SYS0_R9/maintenance.md) · [Studio](../STUDIO.md)
