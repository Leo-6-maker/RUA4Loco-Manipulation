# R46-A7 交付就绪单（执行版本 E · 待主审签发 A7.3 单批许可）

**状态**：A7.0–A7.2 已全部离线完成；新增物理、硬件、冒烟与物理锁占用均为 **`0`**；执行分支默认**不可启动**（`DEFAULT_LAUNCHABLE = False`）。无主审新签发单批票据前，不运行 A7.3。

> **关于执行提交 E 与纯文档回执**：本文件随执行提交 `E` 一并冻结；`E` 的最终提交 SHA 与 GitHub Actions CI 链接于推送通过后在交接回执/独立纯文档回执中固定，不回改已冻结的 `E`。

---

## 1. 精确源码与矩阵摘要（SHA-256 · 全文件纯 LF）

### 1.1 冻结 A6 与底座资产（逐字节未变）

| 文件 | SHA-256 | CRLF |
|---|---|---:|
| `research/r46a_relift/policy_a62.py` | `5c050963bb7a7af7eecde6c4d8d49c27370f11bdd72ad3d1d644b2f1f3786909` | 0 |
| `reports/r46a_relift/sync_draft_24cells.csv` | `d15de9b90623b2316028994dda46cd0d569db84dec559b541039a0e05de9a2fb` | 0 |
| `reports/r46a_relift/sync_draft_candidates.csv` | `09a41422bdb9fe94220c44c39839fd0e182aa75080ef1ad0eb6b4ac3ea7a063d` | 0 |
| `research/r34/scenes/scene_two_station.xml` | `a24203efa44762cf10bb0c60d44de2ef8650e2fc95fb7837a167a2ae5f98275a` | 0 |
| 冻结原生 `plant34` 二进制（`tail.BINARY_SHA`） | `56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7` | — |


### 1.2 R46-A7 新增源码、数据与复算摘要

| 文件 | SHA-256 | CRLF |
|---|---|---:|
| `research/r46a7/config.py` | `31bf8d2315e59545b51dff6594641836615a2b844c8f1ac5384cac648b54701a` | 0 |
| `research/r46a7/verify_sources.py` | `187e63cc2467be6336a2ff77f25eae334af2797fba977639ae6519a42c6b9071` | 0 |
| `research/r46a7/executor.py` | `2ec065fcbfe19bece4cde628728366b954e8b37e2f50ce3d9a17ffec75a5ad01` | 0 |
| `research/r46a7/scorer.py` | `bc4c5275b62769222a1a0361ccf45e52bb747f69afd521a1f5f6bc908f169b38` | 0 |
| `research/r46a7/recount.py` | `825f8f1c5e8d45934f074546dd5b5e4f6dd03a6a2fc86f7173e52faabebeea86` | 0 |
| `reports/r46a7/ERRATA.md` | `2f1603ab254608cd580bf4e7e25fee5f3535fe79bba36cde7d97497f0f37ab9d` | 0 |
| `reports/r46a7/source_check.csv` | `b201ccaad83f5e7705bb602c89cc5e545ef804e2d3cbc4ce64d2cc1c5cc06071` | 0 |
| `reports/r46a7/source_check_summary.json` | `491379cf09ccdfb1f794adc833b04f0cefee46142af998a12c811a6392456315` | 0 |
| `reports/r46a7/recount.json` | `4c69445ae7688d32370501b874f019d2b5f8286678aea2472cc49223bf98caea` | 0 |

---

## 2. 原 12 源严格核验与首差清单（A7.0）

对原机只读封存档（`dev_r44_g2` 7 源 + `retro_r45_m` 5 源）执行整帧二进制、散列、退出码、持久账本、链路/尾窗审计、决策映射与 `<12d` 96 字节逐位复核，结果写入 `reports/r46a7/source_check.csv` 与 `reports/r46a7/source_check_summary.json`：

- **总体闭合**：`12 / 12` 源全部闭合（`all_12_sources_closed = true`），**首差清单 `first_diffs = []`（`12 / 12` 均为 `NONE`）**。
- **源文件真实终态**：`12 / 12` 均为 `normal_end`（`exit_code = 0`，`19` 项 `hashes.json` 全过，`feed.bin = 4260` 整帧 `tick 0..4259`，`states.bin = 27030/27045` 整帧，`ticks.bin = 10812/10818` 整帧，`receipts.sqlite` 持久账本、`link_event`、`tail.audit` 与 `evidence.command_chain` 全部闭合；离线截断拍 `offline_clip_tick = f` 单独建列，不充当源文件 EOF）。
- **分叉边界在途检查**：`12 / 12` 源在 `f` 边界的跨拍在途动作数 **`in_flight_crossing_f = 0`**，所有 `t < f` 动作在分叉前有唯一归宿。
- **分叉前 `<12d` 逐位一致**：累计 `38,609` 条前分叉记录，`V`、`LIFT_handoff` 与封存 `policy.bin` 全员精确 `<12d` 一致，逻辑元数据与 96 字节传输包分离比对；非决策反馈拍与空提议全量计数，零静默跳过、零重复 CID。
- **10 触发源（`S_01..S_10`）**：`f` 拍 `V == policy.bin` 精确 `<12d` 一致，`LIFT_handoff` 精确输出 `IDLE -> CHECK_ALIGN_B`，`commit()` 后 `next_cid` 不递增、无 `_pending/_writing/_unresolved` 残留。
- **2 阴性对照（`S_11 / R45_M_045`、`S_12 / R45_M_039`）**：**全程** `V` / `LIFT_handoff` / 封存 `policy.bin` 三方 `<12d` 逐字节一致。
- **证据级别披露**：`host_sealed_archive_plus_plant_receipts_no_independent_wire_pcap`（原机封存文件 + `plant34` 受理记录与持久账本，无独立线缆抓包）；求解器未落盘隐态单列为冷启动前缀重放重建，不宣称逐位实测。

---

## 3. 主审反例反转与 CPU 验证覆盖（A7.0 + A7.1）

全部离线测试位于 `tests/r46a7/`（纯 CPU，零 `plant34` 进程）：

1. **三项主审反例逐一反转**（`test_a70_counterexamples_and_sources.py`）：
   - 反例 1（`0.03` vs `0.030000000001`）：旧 `fork_audit._pkt_str` 经 `:.9g` 误判相等，新 `verify_sources` `<12d` 逐位比对拒绝。
   - 反例 2（单条反馈+单条提议且缺终态）：旧检查器给出 `eof_seen=True` 并误放两残缺流，新 `classify_terminal_from_fields` 判 `incomplete_no_terminal` 拒绝。
   - 反例 3（整帧多 1 字节）：旧 `shadow_a62._read_feed` 整除丢弃尾字节，新 `decode_exact_bytes` 立即抛 `ValueError` 拒绝。
2. **补充边界测试**：阴性对照后段 1 ULP 篡改拒绝、缺决策映射与 NaN/Inf 拒绝、精确 `50.0 ms` 与相邻拍边界（`40 / 50 / 60 ms`；历史 217 拍确无 50 ms 覆盖）。
3. **双臂同步执行器模拟传输验证**（`test_a71_executor_and_scorer.py`，基于真实 `AF_UNIX SOCK_SEQPACKET` `socketpair`，不启动原生进程）：
   - 覆盖 `0 ms` 与 `40 ms` 延迟档、触发分歧（含原生 `CHECK_ALIGN_B -> WALK_EXEC` 重定位与 `CHECK_ALIGN_B -> PRE_PLACE/DESCEND_PLACE` 两种合法下游，不强迫进 `PRE_PLACE`）及阴性对照双臂一致。
   - 故意将历史 `f` 当拍第二条抬升命令写入候选队列：立即触发 `forbidden_historical_action_at_or_after_fork` 拦截。
   - 后缀替换不变性：替换 `t > f` 感知与动作后，前缀、`fork_snapshot`、`f` 拍提议及实时闭环输出逐位不变（同步在原机真实封存档副本 `S_01 / S_04 / S_11` 上完成核验）。
   - 写前仲裁全覆盖：保护停机（`protected`）、权限撤销（`revoked`）、代次失配（`epoch_mismatch`）、主动命令截止（`t >= 4192`）及 42 s 截止（`t >= 4200`）；`token` 仅在出线第 8 列注入，模型内部 `token` 恒为 `0`。
   - 独立评分器与续推判据验证：同步 `J` 恒为 `"NA"`，不以历史 `V` 替代同步 `V`，全路径最小 OBB/腕部净空、连续抬升尾长、相对 `f` 阶段耗时（含 `first_qual_window_end_rel_ms`、横移/重定位/下降次数/回触耗时与底盘移动）及 A7.3 续推规则均经单元测试验证。

---

## 4. 双臂同步调度与两种延迟时序例（真实原机源复算）

### 4.1 边界与调度规则（修正 R45 `d_replay.py` 越界）

- **历史动作重放边界**：严格仅 `0 <= t < f`（提议拍 `< f` 且收端拍 `< f`），`t = f` 永不进入 `prefix_cmds`。
- **观测比对与单次摄入**：前缀观测比对至 `0 <= t <= f`；每臂独立冷启动并在 `t < f` 重建策略状态，进入实时 `t = f` 时**仅 `ingest` 本臂实时帧一次**、锁定 `fork_snapshot`，自 `t = f` 起完全消费本臂实时帧分流。
- **确定性同步调度**：`lag_ticks = 2 + delay_ms // 10`（整数整除，仅允许 `delay_ms in {0, 40}`；`0 ms -> 2` 拍 = `20 ms`，`40 ms -> 6` 拍 = `60 ms`；历史 wall clock 绝不作为闭环控制量）。写前于出线拍 `t_wire = t_prop + lag_ticks` 仲裁保护、权限、代次、目标版本及 `t_wire < 4192` 主动命令截止与 `t < 4200` 42 s 截止；`IDLE` 零 CID、直接 `commit()`、无出线排程。

### 4.2 原机真实源时序例（0 次物理启动，只读原机封存档复算）

| 场景 | 候选 ID / Block | `delay_ms` / `lag` | `f` (`fork_step`) | 臂 | `t = f` 可见源拍 (`age`) | `t = f` 提议 (`op`, `cid`, `phase`, `dz`) | 计划出线拍 `t_wire` |
|---|---|---|---:|---|---|---|---|
| **0 ms 触发** | `R46A6_S_01` / `R44_G2_041` | `0 ms` / `2` 拍 | `3873` (`25110`) | `V` | `3870` (`30.0 ms`) | `op=1`, `cid=1135`, `REGRASP_B_LIFT`, `+28.470 mm` | `3875` (`f + 2`) |
| **0 ms 触发** | `R46A6_S_01` / `R44_G2_041` | `0 ms` / `2` 拍 | `3873` (`25110`) | `LIFT_handoff` | `3870` (`30.0 ms`) | `op=0`, `cid=None`, `CHECK_ALIGN_B`, `0.000 mm` | 无出线（`t >= 3874` 新观测再决策，下条非空沿用 `cid=1135` 于 `t_next + 2` 出线） |
| **40 ms 触发** | `R46A6_S_04` / `R44_G2_116` | `40 ms` / `6` 拍 | `3752` (`24505`) | `V` | `3749` (`30.0 ms`) | `op=1`, `cid=1130`, `REGRASP_B_LIFT`, `+29.894 mm` | `3758` (`f + 6`) |
| **40 ms 触发** | `R46A6_S_04` / `R44_G2_116` | `40 ms` / `6` 拍 | `3752` (`24505`) | `LIFT_handoff` | `3749` (`30.0 ms`) | `op=0`, `cid=None`, `CHECK_ALIGN_B`, `0.000 mm` | 无出线（`t >= 3753` 新观测再决策，下条非空沿用 `cid=1130` 于 `t_next + 6` 出线） |
| **0 ms 阴性对照** | `R46A6_S_11` / `R45_M_045` | `0 ms` / `2` 拍 | `3357` (`22515`) | `V` / `LIFT_handoff` | `3354` (`30.0 ms`) | 两臂同为 `op=1`, `cid=1125`, `REGRASP_B_LIFT`, `+41.026 mm` | 同为 `3359` (`f + 2`)；全程三方 `<12d` 一致 |

---

## 5. 原机可复现命令（零物理启动 / 执行默认禁启）

在仓库根目录执行（以下前四项均不触碰 `plant34` 与物理锁）：

```bash
# 1. 纯标准库无第三方依赖复算并逐字节核对封存 JSON
python3 -S -B -m research.r46a7.recount | diff -u reports/r46a7/recount.json -

# 2. 原机只读复核 12 源（需本地只读封存目录，通过 --exp-root 指定）
uv run --locked python -m research.r46a7.verify_sources --exp-root <SEALED_EXP_ROOT>

# 3. 专项与受影响回归（100% 纯 CPU）
uv run --locked pytest -q tests/r46a7 tests/r46a_relift

# 4. 代码规范与全库回归（推送前验证）
uv run --locked ruff check . && uv run --locked ruff format --check . && uv run --locked pytest -q

# 5. 执行入口默认禁启校验（无票据直接以退出码 2 拒绝，0 次物理启动）
uv run --locked python -m research.r46a7.executor
```

---

## 6. 待授权 A7.3 预计独占时长与运行边界

- **矩阵规模**：严格沿用冻结 `sync_draft_24cells.csv`（12 源 × 2 臂 = 最多 **24** 次隔离 MuJoCo 冷启动，先后位平衡 6/6，**额外试跑 = 0**）。
- **预计独占物理锁时长**：按隔离 MuJoCo 冷启动单格 `~45–60 s`（含 42.6 s 物理步进、前缀重放校验、独立评定与落盘散列）估算，24 格总计约 **`18–25 分钟`**（预留 35 分钟独占窗口，与 Codex 严格串行）。
- **强制停批条件**：任何原生保护停机、权限异常、证据中断、前缀/分叉失配或阴性对照双臂分歧，立即停止后续启动、走原生收尾并封存，禁止续批、替补或覆盖。
- **当前授权状态**：**未获准运行 A7.3**。等待 GPT-Chat 主审核验执行提交 `E` 与 CI 后，再决定是否签发单批物理许可。
