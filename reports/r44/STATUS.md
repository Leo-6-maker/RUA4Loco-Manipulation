# R44 ｜ agy 夜间自主研究交接首页（STATUS）

- **批次标识**：`r44-agy-v1` · **分支**：`research/r44-agy` · **范围**：原机 WSL 隔离 MuJoCo（单物理进程）
- **授权与版本链**：
  - 主审授权提交 `M`（`origin/main`）：`a7dce962b1294631d78018c90e0f031fa6c47c99`
  - 共同父版本（`source_main_sha`）：`c7c431bb9d079955a9359122d8ea334ea92f6b14`
  - R43 只读勘误来源（PR #3）：`dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0`
  - R44 预锁提交 `P`：`f08390606af528a6230f57567ba7496b863df7da`
  - 最终执行锁定提交 `E`：`25aef5e5dfbc401dc034d10dbc76c8820961bb97`（`research/r44/` 与 `E` 逐字节一致，首格后零代码修改）
  - 启动回执提交 `L`：`0c04833998c5016bba13fa9cc72e186d7eb65d98`（`E` 的直接子提交，仅新增 `reports/r44/LAUNCH_RECEIPT.json`）
  - `E` Push CI：[Run 52978924291](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52978924291)（`SUCCESS`，1m12s） · `L` Push CI：[Run 52979221611](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52979221611)（`SUCCESS`）
  - 冻结 `tail.PLANT` SHA-256：`56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7`
  - 冻结 `research/r44/policy.py` SHA-256：`bb3850de7b82a35e611753c80181846a5d0638dbf755848c0a21fbd8f6a2ced6`

## 1. 实际运行窗口、物理锁与停批状态

| 项目 | 值 |
| --- | --- |
| 授权窗口 | `2026-12-31T13:10:00Z`（22:10 JST）至 `2026-12-31T23:15:00Z`（08:15 JST 停开）/ `2027-01-01T00:00:00Z`（09:00 JST 截止） |
| G2 实际起止 | `2026-12-31T14:11:01Z`（23:11 JST）– `2026-12-31T20:18:17Z`（05:18 JST），耗时 6h07m，均值 49.98 s/格 |
| G1 实际起止 | `2026-12-31T20:18:50Z`（05:18 JST）– `2026-12-31T20:19:41Z`（05:19 JST），第 1 格触发全局停批 |
| 共享物理锁 | `$HOME/.cache/rua/r35-physics.lock` — **已释放（`FLOCK_FREE`）** |
| 原机物理进程 | **0 个在途 `plant34` / 实验进程** |
| 全局停批哨兵 | `$HOME/rua-experiments/r44-agy-v1-STOP.json` — **已落盘并原样保留**（`reason: g1_integrity_fault:TimeoutExpired`, `total_started_in_campaign: 433`） |

## 2. 计划与执行计数总表（含全部未知与未启原因）

| 阶段 | 计划格数 | 已启动（烧票） | 独立可判 | 未知（`NA`） | 未启动 | 状态与说明 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **G2**（主实验，真异步 144 组 × 3 臂） | 432 | 432 | 431 | 1 | 0 | **144/144 组推进完成**；0 安全停机、0 碰撞、0 公开假成功、0 4200 起主动受理。第 1 格 `R44_G2_001 R2` 因首跑壳环境缺少 `OPENBLAS_NUM_THREADS=1` 在 `fork()` 前报错（未启动 `plant34`），按规永久保留烧票记为 `NA`，同版本加环境变量后跑完剩余 431 格。 |
| **G1**（同状态同步诊断，16 组 × 4 臂） | 64 | 1 | 0 | 1 | 63 | 第 1 格 `R44_G1_01 V`（`e4d90e67e2aa28af30c5821a`）在 `tick 0–2` 达到逐字节 `max_diff = 0.000e+00`，但 `g1_replay.py` 将数据包 `token` 错写到索引 11（`r2`，正确索引为 8）导致第 3 拍起 `bad_token`，并在失配退出时于 `channel` 关闭前调用 `proc.wait(30)` 触发 `TimeoutExpired` 全局停批。 |
| **G3**（常规迁移，20 组 × 3 臂） | 60 | 0 | 0 | 0 | 60 | 因 G1 第 1 格已落全局 STOP，按第 6 节严禁新增物理启动，全部保留未启动。 |
| **合计** | **556** | **433** | **431** | **2** | **123** | 严格保留 STOP 与全部失败证据；余下时间全部转入第 5 节离线机制分析与 R45 方案研发。 |

## 3. 核心结论速览（正式采用裁决：**不采用 R2，维持 V 为当前正式基线**）

1. **`V − B`（144/144 完整对，新样本独立确认）**：`V` 相对强基线 `B` 显著提升物理交付 **`at42`: `35.42% → 61.11%`（`+25.69 pp`，`47W/10L`，`p = 7.51e-7`，95% CI `[+16.67, +34.72] pp`）**、`delivered_exit42` `+22.92 pp`（`p = 1.07e-6`）、`J` `+14.58 pp`（`p = 0.000508`）。最早起作用机制为 B 桌恢复交接 `EO`（`41/47` 胜例首差为 `EO`）。
2. **`R2 − V`（主比较，143/144 已知对 + 144 格全分母界）**：
   - **`J` 显著大幅提升**：`51/143 (35.66%) → 75/143 (52.45%)`（**`+16.78 pp`**，`41W/17L`，精确双侧 McNemar **`p = 0.002233`**，全 144 分母最坏/最好界 **`[+16.67, +17.36] pp`**，20,000 次分层 Bootstrap 95% CI `[+7.69, +25.87] pp`）；40 ms 延迟层达 **`+25.35 pp`（`p = 0.000912`）**。
   - **`at42` 点估计零损失，但未达正式采用门槛**：`87/143 (60.84%)` vs `87/143 (60.84%)`（**`0.00 pp`**，`26W/26L`，`p = 1.0`，全 144 分母界 `[-0.69, 0.00] pp`）；因（a）第 1 格 OpenBLAS 预故障致完整对为 `143/144 < 144`，且（b）冷启动异步抖动产生 `26W/26L`（36.4%）基线不一致，使 `at42` 单侧 95% 下界为 **`-7.69 pp`**（最坏 144 界 **`-9.03 pp`**）未严于 `-5.0 pp`。**故按预锁门槛严格判定为 `incomplete / not_adopted`，维持 `V` 为正式基线。**
   - **因果纯净度**：全部 `26/26` 例 `at42` 负例均在 `R2` 首次触发前已由异步抖动分叉（`0/26` 由 `R2` 导致）；在双方均交付的 `61` 对中，`R2` 将 `J` 从 `37/61 (60.7%)` 提至 `52/61 (85.2%)`（`18W/3L`, `p = 0.00149`），且 `3/3` 负例均在 `R2` 触发前已落后 3–10 s；并有 4 对（`G2_119`, `G2_121`, `G2_125`, `G2_068`）在 `0–44 ms` 零先发优势下由 `RT+TV` 净救回。
3. **新发现的可证伪物理瓶颈与 R45 候选（`R45-DS-B`）**：跨 R43（`128` 格）与 R44 G2（`287` 格）双数据集一致发现，冻结 WBC/PD 控制器在 `ee_z ≈ 537–541 mm` 存在垂直静摩擦/参考滞后平台，导致 `REGRASP_B_DESCEND` 与 `DESCEND_PLACE` 反复发送零进展（`<2.5 mm`）0.45 s 指令，直接造成 `R2` 全部剩余 `at42=0` 失败中的 **`20/56 (35.7%)`**。单因素可见态候选 `R45-DS-B` 在 `R44 G2 (R2)` 命中 `28` 例（`24/28` 为 `J=0` 失败、`20/28` 为 `at42=0`、仅 `4` 例触及已成 `J=1`，较 `Blind-Cap-2` 的 `27` 例减少 85%，`0` 例风险，中位可回收空耗 `+1.05 s`、最高 `+2.33 s`）。

## 4. 交付物索引与一键复算入口

| 交付文件 | 内容 |
| --- | --- |
| [`reports/r44/LAUNCH_RECEIPT.json`](LAUNCH_RECEIPT.json) | 绑定 `M / P / E / L`、CI 与资产摘要的启动回执（与 `L` 逐字节一致） |
| [`reports/r44/REPORT.md`](REPORT.md) | R44 完整中文研究报告（含图 1、图 2、统计、首差拆分、最强胜例与反例） |
| [`reports/r44/R45_PROPOSAL.md`](R45_PROPOSAL.md) | 可证伪 R45 单因素候选方案（`R45-DS-B` + G1 修复 + TV `tail_clear` 补丁） |
| [`reports/r44/ledgers/G2.csv`](ledgers/G2.csv) · [`G1.csv`](ledgers/G1.csv) | 封存逐格账本（432 行 + 1 行，LF 换行，0 私密路径） |
| [`reports/r44/allocation_status.csv`](allocation_status.csv) | 556 格全分配与烧票状态表 |
| [`reports/r44/paired_g2.csv`](paired_g2.csv) | 144 组三臂配对总表 |
| [`reports/r44/first_diff_g2.csv`](first_diff_g2.csv) | 287 对逐对首差表（143 对 `R2 vs V` + 144 对 `V vs B`） |
| [`reports/r44/raw_archive_index.csv`](raw_archive_index.csv) | 433 格原机封存文件 SHA-256 摘要索引 |
| [`reports/r44/recount_summary.json`](recount_summary.json) | 独立复算、Bootstrap 敏感性、严格 200 ms TV 审计及 R45 影子对照 JSON |
| [`reports/r44/manifest.json`](manifest.json) | 全部锁定执行文件与报告交付物 SHA-256 清单 |

**零依赖独立复算入口**：
```bash
python3 -S -B -m research.r44.recount
uv run --locked pytest -q tests/r44
```
