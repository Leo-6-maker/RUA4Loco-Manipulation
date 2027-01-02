# R46-A 冻结实验协议与预登记规格（PROTOCOL）

**状态**：A0–A3 离线研究与冻结规格已完成；**新增物理仿真与实机启动额度 = 0**。A4 与 A5 仅为下次主审独立评审的候选纸面预登记，不得依据本文件或时间到达自动启动任何物理实验。

---

## 1. 版本链、资产冻结与边界约束

| 项目 | 冻结值 / 范围 |
|---|---|
| 主分支参照（`origin/main`） | `1cf4e8577f15adf132212be45ece0cf4a323d055` |
| 主审任务书分支（`origin/review/r45-r46a-agy`） | `01bf5b0d276f6e438e01b2548fa070a99418c33d` |
| 只读父版本（R45 封存交付） | `cf4ca675ecf7035bc3299b9c124c92d208061a54` |
| Codex 并行线参照（仅读契约，不合入未审代码） | `6d3bd9671f570f926723a2f0fc974ebeea503156` |
| 本研究工作分支 | `research/r46a-agy-place` |
| 唯一允许写入路径 | `research/r46a/`、`tests/r46a/`、`reports/r46a/` |
| 严格保持冻结 | RL 步态、OCS2/MPC、MRT、WBC、PD、G1、WG v2、站姿与停靠保护、视觉噪声与延迟、R1、42 s 物理预算、撤权、终点评分器、R45 文件、历史原始封存、票据、历史 STOP 及共享根文件 |
| 明确排除的改动 | 任何重抓早闭、RT/TV/MF、携物变速、相位调整、末端姿态拓展、A 桌流程修改、LLM 读取真值或进入实时环 |
| 新增仿真 / 实机启动额度 | **0（禁止加载或启动 plant、MuJoCo、ROS、控制器、XR Worker，禁止占用共享物理锁）** |

---

## 2. A2 冻结单点策略规格（`V` / `H` / `P`）

实现模块：[`research/r46a/policy.py`](../../research/r46a/policy.py)（规则锁定先于结局联结，格式化前后影子 CSV 字节完全一致）。

### 2.1 作用范围与优先级保持

1. 仅在 `phase == "DESCEND_PLACE"` 内、于不可变决策前状态上先完整运行冻结基线 `V`（`R42BPolicyV`）。
2. 若 `V` 在该拍已自行转入 `RELEASE`、仅做纯 XY 修正（`dz >= 0`）、发 `IDLE`、等待、拒绝、撤回、触发 WG v2 或原生安全保护，则 `H` 与 `P` **完全沿用 `V` 的原输出**，不得覆盖任何优先级或安全逻辑。
3. 仅当满足全部执行前提时才评估早放门限：
   - 已获得有效执行权（`mode == 2`）、无在途/待发/未决命令（`pending_none`, `writing_none`, `not unresolved`）、未停机/未中止（`not halted`, `not safety_stopped`, `not aborted`, `protected == 0`）、目标版本已应用（`applied_version == goal_version`）、机械臂空闲（`busy == 0`）、满足 7 拍正常节拍且 `standing(row)` 成立；
   - 本拍 `V` 的输出为 `phase == "DESCEND_PLACE"` 且提议新的向下机械臂指令（`op == 1` 且 `dz < 0`）；
   - 物理总预算恒为 42.0 s（`tick < 4200`），不修改终点或截止规则。

### 2.2 放置专属命令历史（`PlaceStep`）

- 在 `R46APlacementPolicy` 中维护与重抓完全隔离的放置命令记录 `PlaceStep`，按 `(epoch, goal_version, scope, phase_enter_tick, cid)` 绑定当次放置周期。
- **严禁复用**重抓下降列表、提议计数或 `sub_iters`。
- 仅当一条向下指令（`dz < 0`）同时具备：有效 `cid`、在馈送中观测到 `busy == 1` 生效起点（`seen_busy == True` 且记录 `active_tick`、`active_start_z`、时间戳与采样滞后）以及后续回到 `busy == 0` 的活动到空闲完成证据（`completed_tick is not None`），才计入已完成下降。
- 取消、忙拒、丢 ACK、未观测到生效、纯 XY 指令（`dz >= 0`）、跨 epoch / 目标变更 / 观测缺失均不计入，并保留 `V` 同时记录原因码 `skip_reason`。

### 2.3 三臂决策门限（严禁四舍五入）

所有数值比较均在 IEEE-754 双精度浮点数上按未四舍五入原值直接执行：

| 版本 | 触发条件（在满足 §2.1–§2.2 前提下） | 物理含义 |
|---|---|---|
| **`V`** | 完整冻结当前策略，不作干预 | 原基线路径 |
| **`H`** | ① 当次放置已完成向下指令数 `n_completed_down >= 2` 且最后一条已完成指令为向下（`dz < 0`）且具完整 `CID` 与 `active -> idle` 证据；② 世界系 TCP 高度 `536.5 < tcp_z_mm <= 540.0`；③ 视觉水平误差 `vis_obj_err_mm <= 9.0`；④ 视觉物体高度 `vis_obj_z_mm <= 523.0`；⑤ 视觉 B 桌区标志 `vis_zone == 4`；⑥ 视觉年龄 `0.0 <= vis_age_ms <= 50.0` | 仅凭几何容差与次数是否足够（`540.0 mm` 仅为本轮探索上界，未经安全认证） |
| **`P`** | 满足 **`H` 的全部条件**，且最近一条已完成向下指令的实际下降量满足 **`0.0 <= actual_drop_mm < 2.5`** | 叠加已执行原子动作的实测进展（接触阻滞证据） |

其中：
- `actual_drop_mm = (last_completed_down.active_start_z - current_tcp_z) * 1000.0`；
- 若 `actual_drop_mm < 0.0` 记为 `is_rebound = True`（回弹），**`P` 严格不触发**；
- `H` 不读取、不依赖 `actual_drop_mm`；
- 严禁将真值 `support`、外力、未来帧、试验号、时延档、相位或种子输入任何决策规则。

### 2.4 阶段转换与机会记账语义

1. 影子模式与实机一致：当 `H` 或 `P` 触发转入 `RELEASE` 时，**当前拍仅切换 `phase = "RELEASE"` 并输出 `IDLE`**（严格遵循冻结原 FSM `policies34.py#L676-L767`）；**不直接发 `OP_GRIP`，更不发 `OP_RELEASE`（`OP_RELEASE` 为控制权交接）**。后续何时发 `OP_GRIP` 完全由冻结原生 `RELEASE` 门槛决定。
2. 禁止把阶段转换票等同于开爪、双垫脱离或安全交付。
3. 每个独立源上，每个候选策略仅把**首次**与 `V` 不同的可执行票计为独立干预机会；之后若继续沿历史 `V` 轨迹扫描，一律标记 `is_hypothetical_post_first_div = 1`，严禁在 `H` 已改变的虚拟历史上推算 `P` 的效果，也严禁生成反事实交付标签。
4. 决策票输出文件 [`shadow_votes.csv`](shadow_votes.csv) 严格不含任何结局或真值列（已由自动化测试校验）。

---

## 3. 冻结产物 SHA-256 校验清单

所有散列均与标准库复算命令 `python3 -S -B -m research.r46a.recount` 及 [`recount.json`](recount.json) 完全一致：

| 产物 | SHA-256 | 行数 / 说明 |
|---|---|---|
| [`research/r46a/policy.py`](../../research/r46a/policy.py) | `1ffb5472dd666fe87ba5d14373c17a1d6e7a44b5441d919dcc883bab6135cee5` | 冻结单点 `V/H/P` 实现与 `PlaceStep` 追踪器 |
| [`reports/r46a/host_checks.csv`](host_checks.csv) | `7d808385da16648f4071b4b75ea75a77fdf53efcdf1287b5872e7c0d7b730db2` | 412 行（M 288 + T 60 + D 64）A0 逐格审计 |
| [`reports/r46a/sources.csv`](sources.csv) | `eaf72df8a6a5fd325fa4063de3a39a16a4e4fcf45d0f550bcca385a118ac2edc` | 260 行独立 `V` 源（G2 144 + M 96 + T 20） |
| [`reports/r46a/place_events.csv`](place_events.csv) | `e49dfd135c358d6e3839e667519147a01ee5f2f79bff2f07e24ff58a6bbe9ae1` | 419 次 B 桌放置尝试时间线 |
| [`reports/r46a/opportunities.csv`](opportunities.csv) | `a642e7f5e516a4b2fa87b52edee3231d30faa0ab9978d95a0ad4ef7e53112753` | 1,064 条已生效向下命令明细 |
| [`reports/r46a/shadow_votes.csv`](shadow_votes.csv) | `a8d4242e0a47c5b59515b6207fc706074a5e4b795d2db0904630bbd19acf1559` | 1,115 行决策前影子票（零结局/真值列） |
| [`reports/r46a/fork_candidates.csv`](fork_candidates.csv) | `8ea3be321fc55811b4469090f35855d7ca3e0284689ba7ca1504ce95ec9fd5e1` | 16 行确定性预结局 A4 候选分叉状态 |
| [`reports/r46a/score_only.csv`](score_only.csv) | `ad7274b7175f6fecf9ca06737baedf6636d1929825164fec7975e48081c37155` | 260 行结局联结与真值接触安全评分 |

---

## 4. A3 探索性筛选约定与 A4 候选状态确定性导出规则

### 4.1 A3 筛选与隔离条款（非显著性或安全证明）

1. **无支撑隔离**：若候选规则在历史 `V` 路径的首次可执行分歧中出现明确无支撑（`gt_support == 0` / 空中释放）、超出既有保护或证据源混用，**直接隔离该候选**，逐例报告，严禁在 M/T 上来回调门限，亦不得以机制比较为由将其送入物理实验。
2. **零救回终止**：若两候选在历史 `V` 上均无可改变失败，或实际投票相同/无有效分歧，则直接终止方向或不宣称 `P` 增量。
3. **完整性前置**：A0 原机完整性疑点未结清前不得申请物理执行（本轮 A0 已全部结清，0 项历史违规）。

### 4.2 A4 候选分叉状态导出算法（严格仅用决策前信息）

1. 数据池：全部 260 个独立 `V` 源（不含 Stage D 重复源）。
2. 取点：每个独立源仅取**首次 `H` 可行动点**（`h_vote_release == 1` 且 `is_first_h_div == 1`）；若首次 `H` 已发生于首次放置（`attempt_index == 1`），同一源的后续重放不得重复入样。
3. 分层：按 `(first_place / re_place) × (P_also_releases / P_continues)` 划分 4 层，每层上限 6 个；层内按原始延迟档 `0 ms / 40 ms` 各上限 3 个，缺层不补，严禁查看结局挑样。
4. 排序：每个 `(stratum, delay_ms)` 桶内按 `SHA-256("R46A-v1|" + source_run_id)` 十六进制升序选取前 3 个。
5. 结果：导出 16 个确定性候选状态（[`fork_candidates.csv`](fork_candidates.csv)）：
   - `first_place__P_also_releases`: 3（0 ms: 0, 40 ms: 3）
   - `first_place__P_continues`: 6（0 ms: 3, 40 ms: 3）
   - `re_place__P_also_releases`: 1（0 ms: 0, 40 ms: 1）
   - `re_place__P_continues`: 6（0 ms: 3, 40 ms: 3）
   - **安全审计注记**：事后结局联结发现 `R46A_C_04`（`R44_G2_066`）与 `R46A_C_08`（`R45_T_17`）在 `H` 触发时刻均处于 `gt_support == 0` 悬空态（且原 `V` 均 `J=1`），`H` 已被正式隔离，故**不得启动含 `H` 的三臂 A4 矩阵**。

---

## 5. A4 / A5 未来候选实验的门控与规划边界（当前禁止启动）

1. **A4 同步分叉前置技术门控**（仅若未来获新授权启动不含 `H` 的微核验或新方向分叉）：
   - 必须新建放置分叉核定器（旧 Stage D 代码核定 `REGRASP_B_PRE`，不可直接复用）；
   - 须精确匹配物理前缀、FSM、目标版本、视觉滤波与延迟队列、在途/已发命令状态；离散量精确一致、可比连续量误差 `<= 1e-7`，披露全部未见隐态，并提供 `V` 续跑重现证据；
   - 分叉后禁止读取母轨迹未来；保持原 `release_b` 扰动触发语义；不同步/缺证/跨分叉未决保留分母并标不可归因，禁止替代补样；`J` 与公共签收在同步分叉中记 `NA`。
2. **A5 异步大样本规划边界**：
   - 以 R45 Stage M 观测不一致率假设 `d_rate = 33/96 = 0.34375`、双侧精确 McNemar 检验 `alpha = 0.05` 计算规划把握度；
   - 在基准有意义增量 `+6.00 pp` 下，`N = 800` 对把握度为 `81.24%`（与主审 `summary.json` 一致）；
   - 在 `P` 的合并 SL 上界 `+2.50 pp` 下，`N = 128 / 256 / 512 / 800 / 1,600` 对把握度仅为 **`5.76% / 8.57% / 14.35% / 20.87% / 38.38%`**，常规 F1/2/3/4/6 若设 `-3.0 pp` 非劣界亦缺乏主效应支撑，因此本轮明确**不建议启动 A5**。
3. **探索性研究隔离声明**：
   - 本报告 §6 关于“撤臂斜拉下探擦碰（Retract-Dip Swipe）”的分析完全基于历史封存只读数据，**未并入**任何已冻结规则或 `policy.py`，其预测仅作为下次研究方向的最小可证伪候选。

---

## 6. 零依赖离线复算与回归验收

```bash
# 1. 零第三方依赖独立复算（验证全部 CSV/SHA/分层/上界/把握度与 recount.json 逐字一致）
python3 -S -B -m research.r46a.recount

# 2. R46-A 完整单元与封存回归测试（涵盖 A0、A2 未四舍五入边界/负例、A3 复算与隐私卫生）
uv run --locked python -m pytest -q tests/r46a

# 3. 代码规范与格式核查
uv run --locked ruff check research/r46a tests/r46a
uv run --locked ruff format --check research/r46a tests/r46a
```
