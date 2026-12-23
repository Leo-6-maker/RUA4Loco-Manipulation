# SYS0-R10 ｜ 本机复算与证据索引

[中文报告](../../reports/SYS0_R10.md) · [Studio](../STUDIO.md)

## 适用范围

本机工作树 `rua-sys0-r10`，分支 `research/sys0-r10-local-expert`，归档 `outputs/SYS0-R10/e01`。工作树起点是 R9 完整提交 `9e4f4462b1e1753ca11a14af4f9f4ba39f8c194b`。计划仅提供输入，未将应用代码合并。R9 合同由计划提交读取，与 R9 封存版一致。既有控制器、配置、保护、时钟与启动器冻结。以下命令在该工作树根目录运行，依赖本机的只读历史导出、兄弟研究树及安装目录。公共 Git 仓库不包含这些资产。

```bash
export PLAN_SHA=aaed02f82de8736fbe4917cc30770004e4a38692
export RUA_SIM_ROOT="$(realpath ../wbc_mujoco_minimal)"
export OPENBLAS_NUM_THREADS=1
git rev-parse --verify "$PLAN_SHA^{commit}"
git merge-base --is-ancestor "$PLAN_SHA" origin/plan/sys0-r10-local-expert-reuse
for p in plans/SYS0_R10_LOCAL_EXPERT.md research/SYS0_R10_EXPERT_TRACE.md protocols/SYS0_R10_VALIDATION.md plans/SYS0_R10_QUEUE.json plans/SYS0_R10_FIXTURES.json
do
    git show "$PLAN_SHA:docs/$p"
done
uv sync --locked
uv run --locked python scripts/r10_campaign.py inspect
uv run --locked python scripts/r10_offline.py history --verify
uv run --locked python scripts/r10_offline.py fixtures --verify
uv run --locked python scripts/r10_offline.py prefix --verify
uv run --locked python scripts/r10_review.py verify
uv run --locked python scripts/r10_finish.py verify
```

三种离线输入分别调用逐回合汇总、固定输入与历史数值函数、真实前缀及当前 Harness。`--verify` 写入临时目录并逐文件核对。保留新副本可用以下命令。单次目录不能覆盖，建议用 `mktemp`。命令不启动 ROS 或物理环境。

```bash
out="$(mktemp -d)"
for mode in history fixtures prefix
do
    uv run --locked python scripts/r10_offline.py "$mode" --out "$out/$mode"
done
```

## 本次执行与封存

下表均为已执行的记录。A0 对应 `scripts/r10_identity.py`，L0、client-A、client-B、L1 依次调用 `scripts/r10_life.py` 的同名参数。E0 与 E1 依次从已登记的 stage 调用 `r10_history.history`、`r10_expert.experiments`。E2 使用 `scripts/r10_offline.py prefix --record`。复核不需要再次占槽。R9 活动、历史生产入口、旧授权和运行中指令均未恢复。

| 项 | 归档相对路径 | 证据边界 |
| --- | --- | --- |
| 权威输入 | `authority/`、`source/*.identity` | 原提交、对象 ID、文件路径、第二提交交叉核对。GitHub 只读获取的必要文件仅存本机 |
| A0 | `A0/identity.json`、`A0/source_map.md` | 21 个历史文件、R6/R9 直接依赖、控制资产与进程映射 |
| E0 | `E0/historical.csv`、`E0/summary.json` | 8 条结果级记录，逐条保留场景和结果摘要 |
| E1 | `E1/cycles.jsonl`、`cycles.csv`、`binding.csv`、`rejects.json`、`deltas.csv`、`se3.json`、`clock.json`、`stages.csv` | 三组合成决策、40 行预览、安装原子、250 步提交、位置和 SO(3)、阶段和接触 |
| E2 | `E2/proposals.jsonl`、`E2/comparison.csv` | 含事件位置、两种绑定和只读判定。仅重建至原 precheck |
| L0 | `L0/lifetime_map.md`、`L0/contract.json` | A/B 冻结版本、独立命名空间、活动流和时限 |
| L1 | `client-A/`、`client-B/` | 每组的 account、identity、lifetime、listener、source、launch、island、trace、coverage 及原始日志 |
| 判定 | `L1/exit_coverage.csv`、`L1/gate.json`、`tests/exit_events.csv` | 主管、RCL 取消息、回调及关闭相对单调时间 |
| Studio | `tests/review.json`、`tests/windows.log`、`tests/windows.sha256` | Windows 使用本地已有环境执行 `SYS0-R10/review.py --test` |
| Z0 | `Z0/trials.csv`、`pairs.csv`、`summary.json`、`identity_post.json`、`reports.json`、`tests.json` | 全部槽位、原始证据前后校验、文档与测试摘要 |
| 清账 | `ledger/`、`state.json`、`NEXT.md`、`seal.json` | 逐次预占、版本、摘要、封存和停止原因 |

本机 R6 输入位于 `../rua-r6-wbc/outputs/SYS0-R6-WBC-HARNESS/c02`。按 `slots/W0-0*/native.json` 找到 `runs/<run>`，只向前读取 `ros.jsonl` 至 precheck，`hand.map` 取不晚于 EE 的最近样本。`api/path.json` 与 `api/refusal.json` 在生成提案后核验。R9 证据取自 `../rua-sys0-r9/outputs/SYS0-R9/m01`。旧代码与模型不随研究提交发布。

## 回归

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked pytest -q
env -u DISPLAY -u WAYLAND_DISPLAY uv run --locked python scripts/check_mujoco.py
uv run --locked python scripts/run_demo.py --backend mock --task mobile_pick --seed 42 --fault first_grasp_failure
uv run --locked python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run --locked python scripts/replay.py "$(ls -td outputs/E001/*/ | head -1)"
uv run --locked python scripts/run_e002.py --suite --speed 0
```

回归测试使用从原 R6 封存核对后放入本地忽略目录的固定 `SYS0_R6_CASES.json`。旧活动的检查点、运行目录和预算未复制。回归分别产生新的模型自检、Mock 与 E002 记录。它们不计入原生试验。
