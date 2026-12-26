# SYS0-R8 ｜ 本地执行与证据索引

计划提交 `5ff6505e95faaafcdfc54431b4a87ac67b4beb8f`，研究基线 `72bde55134f615802d9f134813a55bd6af03cb72`。四个计划对象只按提交读取。权威协议、队列与案例保留在本地 `outputs/SYS0-R8/v01/authority`。本说明索引执行证据，不替代冻结协议。

## 只读复核

在 R8 工作树下，保留原有兄弟目录、WSL 中的原版安装及本地证据。以下命令未配置任何在线入口。

```bash
export PLAN_SHA=5ff6505e95faaafcdfc54431b4a87ac67b4beb8f
git rev-parse --verify "$PLAN_SHA^{commit}"
for p in plans/SYS0_R8_VERIFIED_HANDOFF.md protocols/SYS0_R8_VALIDATION.md plans/SYS0_R8_QUEUE.json plans/SYS0_R8_CASES.json
do
    git show "$PLAN_SHA:docs/$p"
done
uv sync --locked
uv run --locked python scripts/r8_campaign.py inspect
uv run --locked python scripts/r8_reconcile.py verify
uv run --locked pytest -q tests/unit/test_r8_supervisor.py tests/unit/test_r8_handoff.py
```

`r8_campaign.py` 每次核对基线、工作树、前序封存、固定文档与安装身份，使用独占锁、原子预占、实验提交和串接摘要。复核时校验状态、账本证明和全目录 seal。每个阶段仅可消费一次。`NEXT.md` 的命令只读。旧记录和在途许可均不能恢复派发。

## 实际执行顺序

以下是命令索引，已执行槽位不可重放。锁定环境中的 `python` 为项目虚拟环境解释器。ROS 子进程使用安装版系统解释器。原生启动数为零。

| 阶段 | 入口 | 主要证据，均相对 `outputs/SYS0-R8/v01` |
| --- | --- | --- |
| A0 | `scripts/r8_history.py A0` | `A0/provenance.json`、`timeline.csv`、`exits.json` |
| B0、X0a | `scripts/r8_boundary.py` | `B0/contract.json`、`X0a/exit_chain.csv`、`traceback.txt`、`packages.txt` |
| X0b、X0c | `scripts/r8_diagnostics.py N` 依次 1 至 4，`scripts/r8_exit.py` | `D-N/island.log`、`child.log`、`account.json`、`trace`、`X0/diagnostics.csv`、`gate.json` |
| H0 | `scripts/r8_handoff.py` | `H0/contract.json` 及 `tests/unit-03.log` |
| H1 | `scripts/r8_history.py H1` | `H1/paired_verdicts.csv`，九个动作各自独立的 in.npz、out.npz |
| L0 | `scripts/r8_inert.py` | `L0/permit_events.jsonl`、`wiring.csv`、`causal.csv`、`faults.csv`、`cases.csv`。每个子目录有独立 SQLite 账本，实际接收时才有 `sink.jsonl` |
| 清账 | `scripts/r8_reconcile.py account` | `Accounting/trials.csv`、`reobserve_pairs.csv`、`attribution.csv` |
| Z0 | `scripts/r8_reconcile.py seal` | `Z0/post.json`、`Z0/tests.json`、`Z0/reports.json`、`ledger/*.json`、`state.json`、`seal.json` |

R7 来源为 `../rua-sys0-r7/outputs/SYS0-R7/g01`。R6 来源为 `../rua-r6-wbc/outputs/SYS0-R6-WBC-HARNESS/c02`。用 `A0/provenance.json` 中的 sources 串联 slot、run、进程、初态与摘要，按 `runs/<run>/` 查 `ros.jsonl`、`hand.map`、`wbc.log`、`logs/*/launch.log`、`metrics.json`、`exit.json`。原始请求另见 `slots/<slot>/intent.json` 与该槽 API 账本。Studio 只使用 R7 的只读归档。研究输出、系统路径与私有资产留在本机。

## 许可与核对口径

- `Runtime.prepare_handoff` 只注册本轮无执行器提供者。具名外部边为 STEP 关闭后再开、MACRO 站立后整段调用、整段完成后信息观测。原生对应边界见[确认单](../../reports/SYS0_R8/boundary.md)。
- `FingerWatch` 按在场顺序处理各 2 ms 合成样本。要求正确受理、方向、行程、开度、力速、支撑和保护，当前连续窗达到 150 ms 且有完整报告。S 和 T200 仅作记录。模拟替身允许 0.5 s 总预算、观测年龄 0.1 s、最大间隔 0.02 s、许可最多 0.05 s，均受原截止时刻限制。该时钟由测试输入驱动。真实进程耗时另记 mono_ns。
- 只有过期是唯一问题才可发前读取一次新前缀，必须推进序号与时间且重验全部条件。无权延长截止、改换目标、执行后重试或续发。重新读取只在替身试验中出现。
- `Book` 用 SQLite 立即事务，绑定 campaign、episode、提供者、版本、前驱、请求、目标参数、观测序号、时间与摘要。唯一待处理位在 I/O 前落盘，派发会话和进程身份必须一致。实际提交前再检查快照与有效期。ACK 只说明收到。保护与安全退出不受研究许可约束。
- 报告分别统计无许可实收 / 全部实收、拒绝后额外调用 / 拒绝机会、重复实收 / 已消费意图、未送达 / 已消费意图、不可归因 / 全部实收。正式组没有任何机会时为 NA。先锁定请求与公开前缀再改变许可，端到端另表。离线真值与案例答案在派发后核对。

[报告](../../reports/SYS0_R8.md) · [故障与验收](../../reports/SYS0_R8/exit_diagnosis.md) · [Windows 回放](../STUDIO.md)
