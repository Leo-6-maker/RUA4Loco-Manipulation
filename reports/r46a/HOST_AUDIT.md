# R46-A · A0 原机完整性与 R45 证据勘误报告

**对应任务书**：[`docs/plans/R46A_AGY.md`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/01bf5b0d276f6e438e01b2548fa070a99418c33d/docs/plans/R46A_AGY.md)（`01bf5b0d`） · **审阅父版本**：[`cf4ca675ecf7035bc3299b9c124c92d208061a54`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/cf4ca675ecf7035bc3299b9c124c92d208061a54)  
**公开逐格核对表**：[`host_checks.csv`](host_checks.csv)（412 行） · **机读汇总**：[`host_audit_summary.json`](host_audit_summary.json) · **只读核对器**：[`research/r46a/host_audit.py`](../../research/r46a/host_audit.py) · **反例单测**：[`tests/r46a/test_host_audit.py`](../../tests/r46a/test_host_audit.py)

*说明*：本报告严格只读核验原机封存文件，**未修改任何 R45 已封存文件、原始票据、物理锁或历史 STOP**，未启动任何物理仿真进程，公开输出不含私有路径、凭据或原始二进制。

---

## 0　主审疑点逐项裁决总表

| 编号 | 主审提出疑点 | 核查状态 | 核心结论 |
|---|---|---|---|
| **A0.1a** | `M` 的 `sum(cost_s)` 超出 `summary_utc - 12:00Z` 达 `588.467 s`，全批超出 `496.766 s`，各阶段首尾票据 UTC 为 `null` | **已解释**（含 R45 索引键名勘误） | **无提前启动、无缺票、无并行重叠**。412 份 `started-*.json` 全部完整且处于单次 WSL2 启动周期（`boot_cycles=1`, `overlaps=0`）。`M` 首票在 `12:00:52.953Z`（开窗后 `+52.953 s`）。差额来自 WSL2 启动后 `12:00:52Z → 16:08:54Z` 期间 `CLOCK_REALTIME`（`utc`）相对 `CLOCK_MONOTONIC`（`start_ns`/`cost_s`）持续后退共 **`-810.809 s`**（304 次约 `-1.7/-3.5 s` 阶跃，此后完全锁定，Stage `D` 全程漂移仅 `-0.017 s`）。R45 `archive_index.json` 出现 `null` 是汇总脚本错读 `started_utc` 而非实际键 `utc` 所致。 |
| **A0.1b** | `r44-agy-v1-STOP.json` 摘要在 R45 `REPORT.md` 写作 `b5db3d74`，而在 `archive_index.json` 写作 `4c56109d` | **已解释（勘误）** | 原机 `r44-agy-v1-STOP.json`（225 字节，未改动）实测 SHA-256 为 **`4c56109d8cd0122bf7075b918a6d46794f358a13d17e2bdb73966cceb5e7239e`**，与 `archive_index.json` 完全一致。`REPORT.md` 中的 `b5db3d74` 仅为人工抄录错误；不回改 R45 文件，在此登记勘误。 |
| **A0.2** | 上游 WG 发 `wg_safe_retract_unverified_halt`，而 R45 异步/同步统计脚本查旧组合字段，不能排除漏停 | **已解释（确有脚本字段缺陷，原机全量复核确认 0 漏停）** | 对全部 `348` 份异步 `record.json` 与 `64` 份同步 `d_summary.json`（**412/412 均含完整 `shadow` 流，0 缺失未知**）以兼容三套模式（`kind=wg_safe_retract_unverified_halt`、旧组合字段及 `R42A_WG_RETRACT_UNVERIFIED` 提议）重扫后确认：**全批 `0` 次未验证停机，0 漏停**。全批全部 6 次 WG 安全撤回均在 `R45_M_042` 与 `R45_M_054` 三臂（每格均经 2 次抬升达到 `89.23–95.76 mm ≥ 70 mm` 后验证释放）。 |
| **A0.3** | Stage `D` 64 格出线、CID、撤回、到达、退出与异常分类边界待原机复核 | **已解释（64/64 出线与到达闭环完整；披露既有隐态边界）** | 64 格全部 `exit_code=0`、`termination.json` 与 `physical.json` 完整，共 `811` 次分叉后出线与 `811` 条 `events.csv` 受理记录 **100% 一一对应**（`0` 未受理、`0` 意外事件、`0` 重复 CID、`0` 同拍多包、`0` 撤回、`64/64` 单调递增、`64/64` 首包 `rx_tick == wire_tick`）。已新建严格区分 `pure_prefix_mismatch` 与 `anomaly_stop`（EOF/非零退出/缺证）的离线分类器并配反例单测。未观测隐态（求解器内部暖启动/QP 状态）仍属结构性不可观边界。 |

---

## 1　A0.1 时钟取证与 `r44-agy-v1-STOP.json` 字节核对

### 1.1 全部 412 份票据与单调时钟链（单一 WSL2 启动周期，0 重叠，0 缺票）

`research/r45/runner.py#L355-L455` 与 `research/r45/d_replay.py#L281-L585` 中，`cost_s` 均由 `time.monotonic() - t0` 计算，覆盖隔离格初始化、运行与单格归档结算；票据 `started-*.json` 同时记录 `utc`（`datetime.now(UTC)`，`+00:00` 时区）与 `start_ns`（`time.monotonic_ns()`）；异步 `dispatch.json` 另记录发车时刻的 `utc` 与 `ns`。

| 阶段 | 格数 | 缺票 / 缺 `dispatch` | 首票 UTC（相对 `12:00Z`） | 末票 UTC | `summary.json` UTC | 首票 `start_ns` (s) | 末票 `start_ns` (s) | 单调总时长含末格 `cost_s` (s) | 累计 `cost_s` (s) | 单调格间开销 (s) | UTC 跨度首票→结算 (s) | UTC−单调总漂移 (s) | 阶跃次 / 重叠次 |
|---|---:|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **M** | 288 | 0 / 0 | `12:00:52.953Z` (`+52.95s`) | `15:53:22.449Z` | `15:54:10.428Z` | 18.183 | 14,729.289 | 14,761.939 | 14,638.895 | +123.044 | 13,997.475 | **−761.611** (票间) | 286 / **0** |
| **T** | 60 | 0 / 0 | `15:55:02.433Z` | `16:44:47.682Z` | `16:45:38.930Z` | 14,834.309 | 17,863.904 | 3,080.393 | 3,052.278 | +28.115 | 3,036.496 | **−44.347** (前 18 格) | 17 / **0** |
| **D** | 64 | 0 / — | `16:46:00.957Z` | `17:13:59.723Z` | `17:14:25.707Z` | 17,937.163 | 19,615.946 | 1,704.583 | 1,671.300 | +33.283 | 1,704.750 | **−0.017** | **0** / **0** |
| **合计** | **412** | **0 / 0** | `12:00:52.953Z` | `17:13:59.723Z` | `17:14:25.707Z` | 18.183 | 19,615.946 | **19,623.563** | **19,362.473** | **+261.090** | **18,812.754** | **−810.809** | **304 / 0** |

**对主审两项差额的精确恒等解释**：
1. **`M` 的 `+588.467 s` 差额**：`M` 实际在开窗后 `+52.953 s` 启动，按单调时钟串行运行 `14,761.939 s`（其中 `sum(cost_s) = 14,638.895 s`，格间写账/切换开销 `123.044 s`，均约 `0.427 s/格`，0 重叠）。但 WSL2 刚启动（`start_ns = 18.183 s`）后 `CLOCK_REALTIME` 相对 `CLOCK_MONOTONIC` 每格持续后退约 `1.7–3.5 s`（典型 Hyper-V/Windows 宿主机向客户机回拉校时行为），使 `M` 的 UTC 跨度压缩为 `13,997.475 s`。于是 `sum(cost_s) - (summary_utc - 12:00Z) = 14,638.895 - (52.953 + 13,997.475) = +588.467 s`。
2. **全批的 `+496.766 s` 差额**：`T` 第 1–18 格继续累积 `-44.347 s` 校时后退，至 `T` 第 18 格（`2027-01-01T16:08:54.406Z`, `run_id=6b969684b7aaa2e2db1e4203`）后漂移彻底归零（`T` 后 42 格与 `D` 全 64 格 `0` 次跳时，`D` 全程 `span_UTC = 1,678.766 s` vs `span_MONO = 1,678.783 s`）。全批 `sum(cost_s) = 19,362.473 s`，而 `D_summary_utc - 12:00Z = 18,865.707 s`，差额 `19,362.473 - 18,865.707 = +496.766 s` 完全由前述 `-810.809 s` 校时后退减去 `+52.953 s` 开窗等待及 `+261.090 s` 格间/阶段切换单调开销精确平衡（`810.809 - 52.953 - 261.090 ≈ 496.766 s`）。
3. **无证据不回填说明**：逐格 `host_checks.csv` 保留原始 `utc` 与 `start_ns`，不篡改任何 UTC，且检测逻辑严格禁止跨重启周期相减 `start_ns`。
4. **缺证/次生影响说明**：本机校时仅存在于 `CLOCK_REALTIME` 与 `CLOCK_MONOTONIC` 之间；物理仿真与 XR 通信计时均使用单调时钟，未见单格内 `dispatch` 倒流或并发重叠。唯需注意：若未来在 WSL2 刚重启后做严格 UTC 窗口校验，应以 `timedatectl` 确认时钟已同步后再开窗。

### 1.2 `r44-agy-v1-STOP.json` 原始字节核对

- 原机文件长度：`225` 字节，内容为单行紧凑 JSON（`block_id=R44_G1_01, arm=V, run_id=e4d90e67e2aa28af30c5821a, reason=g1_integrity_fault:TimeoutExpired, utc=2026-12-31T20:19:41.774953+00:00`）。
- 实测 SHA-256：**`4c56109d8cd0122bf7075b918a6d46794f358a13d17e2bdb73966cceb5e7239e`**（与 `reports/r45/archive_index.json` 逐字节一致）。
- **勘误记录**：`reports/r45/REPORT.md` 第 1.1 节所列 `b5db3d74…` 系文本笔误，已于本勘误报告登记，原 R45 文件按边界保持只读不改。同时确认 `r45-agy-v1-STOP.json` 仍不存在。

---

## 2　A0.2 全批 412 格 WG 撤回与未验证停机复核

- **覆盖率**：`348 / 348` 异步 `record.json` + `64 / 64` 同步 `d_summary.json` = **`412 / 412` 均包含完整顶层 `shadow` 流**（缺失/未知格数 `= 0`）。
- **兼容模式**：统一检查 ① `shadow` 中 `kind == "wg_safe_retract_unverified_halt"`、② 旧组合 `kind == "wg_safe_retract" ∧ action == "unverified_halt"`、③ 提议流（含嵌套 `proposal.reason`）中的 `R42A_WG_RETRACT_UNVERIFIED`，并按同次撤回事件去重。
- **核查结论**：全批 **0 次未验证停机（`unverified_halt_runs = 0`）**。确认 R45 原运行器 `runner.py#L217-L219` 与 `d_replay.py#L614-L650` 确有字段不匹配缺陷（仅查旧组合键），但原机全量复核证实 R45 实际执行中**未发生任何漏停**。
- **全批全部 WG 安全撤回明细（共 6 格，全部集中在 `R45_M_042` 与 `R45_M_054` 三臂；`T` 为 0、`D` 为 0）**：

| 阶段 | 区组 | 臂 | `run_id` | 起止拍 (`tick`) | 抬升次数 & CID | 末次腕部净空 (mm) | 终态 | 未验证计数 |
|---|---|---|---|---|---:|---:|---|---:|
| `M` | `R45_M_042` | `V` | `cf5628c8929d803666e7832f` | `517 → 677` | 2 (`1008, 1009`) | 89.27 | `ABORTED (r42a_windup_safe_retract_abort)` | 0 |
| `M` | `R45_M_042` | `V_Cap2` | `0951ecccd6e3a67de5060c4a` | `517 → 677` | 2 (`1008, 1009`) | 89.27 | `ABORTED (r42a_windup_safe_retract_abort)` | 0 |
| `M` | `R45_M_042` | `V_DS` | `ce200d8d2232dc528cbffc82` | `518 → 678` | 2 (`1008, 1009`) | 89.23 | `ABORTED (r42a_windup_safe_retract_abort)` | 0 |
| `M` | `R45_M_054` | `V` | `50d8613337a36cf21124371b` | `580 → 740` | 2 (`1014, 1015`) | 95.72 | `ABORTED (r42a_windup_safe_retract_abort)` | 0 |
| `M` | `R45_M_054` | `V_Cap2` | `5b651e46fc9b8156abf538de` | `581 → 741` | 2 (`1014, 1015`) | 95.76 | `ABORTED (r42a_windup_safe_retract_abort)` | 0 |
| `M` | `R45_M_054` | `V_DS` | `0fe4576ff94821897586aa4b` | `581 → 741` | 2 (`1014, 1015`) | 95.76 | `ABORTED (r42a_windup_safe_retract_abort)` | 0 |

---

## 3　A0.3 Stage D（16 源 × 4 臂 = 64 格）同步分叉与出线核查

- **全量出线与受理对账**：64 格在分叉后累计产生 **`811` 条真实出线记录（`wire_sends`）** 与 **`811` 条原生受理记录（`events.csv` 中 `tick ≥ fork_tick`）**，CID 集合 100% 一一匹配（`0` 未受理、`0` 意外受理、`0` 重复 CID、`0` 同拍多包、`0` 撤回）。
- **时钟与排程核验**：
  - `64 / 64` 格满足 `wire_end_ns ≥ wire_send_ns` 与跨包单调递增，且 `wire_tick ≥ propose_tick`（差值严格为 0 ms 源 `2` 拍共 `405` 包、40 ms 源 `6` 拍共 `406` 包）。
  - 分离 `feed.bin` 主机接收单调时间（`feed_host_ns`）与真实出线时间（`wire_send_ns`）后，首包均在收到对应 `wire_tick` 的 FEED 帧后 `~0.13–0.18 ms` 内实际写线（详见 `host_checks.csv` 的 `sync_first_feed_to_wire_ms`），且 `64 / 64` 格首包原生受理拍精确等于出线拍（`sync_first_rx_lag == 0`）。
  - `64 / 64` 格 `exit_code == 0`、`termination.json` 与 `physical.json` 完整，全部通过新分类器 `classify_sync_termination` 判定为 `clean_attributable`。
- **异常分类与未覆盖边界披露**：
  - 新离线分类器严格限定仅当存在显式前缀比较失败且同时满足 `exit_code == 0`、无原生安全停机/碰撞、终态文件完整、无 EOF/异常/坏 token 时才判 `pure_prefix_mismatch`；其余 EOF、非零退出或缺证全部归 `anomaly_stop`（已在 `tests/r46a/test_host_audit.py` 通过反例单测验证）。
  - **未覆盖边界**：同步分叉复现了 `0..fork_tick` 的全部可比物理/协议 FEED 列与控制器 Python 状态，但无法直接观测底层 C++ OCS2/MRT/WBC 内部热启动缓存与 QP 约束对偶量，且该同步适配器不支持历史流中单拍多包同时出线（本批 16 源中实际发生数为 0）。

---

## 4　A0 结论与 R46-A 准入判断

原机 412 格 R45 封存记录经 A0 全量复核后，**未发现提前启动、并发重叠、缺票、未验证 WG 漏停或 Stage D 出线不一致等实质性违规**；两处 R45 公开文档/索引瑕疵（`first_ticket_utc` 键名与 `r44-agy-v1-STOP.json` 笔误）及 R45 脚本 WG 匹配键缺陷均已查明并记录勘误。A0 阶段所有完整性疑点全部结清，具备继续推进 R46-A 离线科学研究（A1–A3）的完整证据基础。
