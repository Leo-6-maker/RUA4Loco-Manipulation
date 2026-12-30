# RUA 跨账号接手指南

更新于 2026-12-30（`research/r40-agy` 交付更新） · [R40 130 格研究报告](reports/r40/REPORT.md) · [R40 公开账本](reports/r40/ledgers/all_130_cells.csv) · [R40 复算 JSON](reports/r40/recount.json) · [R39 封存报告](reports/r39/REPORT.md) · [R34 研究终版](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R34.md) · [全部分支](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/branches)

**科学问题**　在 Go2-X5 移动抓放中，固定底层控制器（`System0` OCS2 + `WbcBridgeCore` + RL 步态 `policy.pt`）、运动技能库（`G1`）、写前仲裁（`R1`）、可部署带噪视觉流及原生 MuJoCo 安全保护后，Execution Harness 能否显著提升物理安全性、42 秒严格独立交付率（`at42`）、恢复能力与连续技能交接速度？当前实证均来自隔离冷启动 MuJoCo 物理仿真。

## 0　最新研究进度：R40（分支 `research/r40-agy`，基于 R39 `bbeffdef`）

- **实验规模与冻结提交**：全部 **130 格隔离冷启动真物理实验** 已封存完成（`integrity_fault = 0`，`false_public = 0`，Held-Out 与 R36–R39 全部 162 个历史种子及各阶段之间 100% 互斥）：
  - `40M1`（DEV 12 格）+ `40H1`（Held-Out #1 40 格，`H40` v1）：冻结执行提交 `1d42a439d0f6cc71ca3e393efa4b2c99800997f1`
  - `40M2`（DEV 6 格，`H40` vs `H40_V2`）：冻结执行提交 `8d6e743b5611820ab418a29f5af53243ec23d15f`
  - `40H2`（Held-Out #2 40 格，`BASE_REC` vs `H40_V2`）+ `40A1`（Held-Out 4 臂消融 32 格）：冻结执行提交 `c3acda686d338ace3accac7c4fe4e2460c6049d8`
- **已验证科学结论**（详见 [R40 报告](reports/r40/REPORT.md) 与 [R40 协议](research/r40/PROTOCOL.md)）：
  1. **首抓安全突破（显著）**：参考绕卷安全门（`WG`）将全部 130 格的原生 A 桌腕部碰撞停机率由未防护对照组 `BASE_REC` 的 **4/51 (7.84%)** 降至 **0/79 (0.00%)**（双侧精确 Fisher **$p = 0.022$**），4/4 致命碰撞配对腕隙由 `0.014–0.489 mm` 升至 `19.02–20.07 mm` 并全部救回 `at42 = 1`。
  2. **闭环执行显著提速（高度显著）**：汇总全新 Held-Out（`40H2 + 40A1`，28 组配对）双 `DONE` 15 对中，`H40_V2` **14/15 更快**（`40H2` 为 **11/11**），平均节时 **+2.443 s**（`40H2` **+2.792 s**），符号检验 **$p = 0.000977$**。
  3. **可靠性提升与审慎边界**：汇总 28 组全新 Held-Out 配对中，`H40_V2` 将 `at42` 从 **21/28 (75.00%)** 提升至 **26/28 (92.86%，+17.86 pp；6 救回 / 1 退化，95% CI `[0.00, +35.71] pp`，McNemar $p = 0.125$)**；困难层 `F3+SL`（18 对）达 **17/18 (94.4%) vs 12/18 (66.7%，+27.8 pp，5 救回 / 0 退化，McNemar $p = 0.0625$)**；`40A1` 4 臂消融中 `H40_V2` 达 **8/8 (100%) `at42`**。
  4. **公开反例与未触发组件**：`40H1` v1 `at42` 打平（`17/20 vs 17/20`）揭示了冻结 `VisionStream` `26.0 mm` 夹爪代理上限误报；`R40H2_13` 暴露单帧终态验证误通过（真值 `18.816 mm`）；`R40A1_06` 暴露 `WG` 进尺阈值擦边边界（`0.311 mm`，未撞桌）；`CD` 与 `PD` 在 `40H2+40A1` 实跑触发数为 0，当前线上增益归因于 `WG + EO + WH + 校准 D3`。
- **零依赖独立复算与测试**：
  ```bash
  python3 -S -B -m research.r40.recount
  uv run --locked python -m pytest -q tests/r40
  uv run --locked --with matplotlib python -m research.r40.plot_figures
  ```
- **下一阶段建议（R41）**：① 对称双边多帧 `VERIFY_TERMINAL`（同时护拒绝与通过）+ `WG v2` 临界绕卷硬截断；② 40–60 对扩样确认及大位移 `CD` / 90° L 型工位迁移；③ `RETRACT` 尾段交接压缩以缩小 `exit42` 与 `at42` 差距。

---

## 1　先选版本（历史基线与通用核验）

| 工作 | 入口 | 使用方法 |
|---|---|---|
| 查进度、运行基础示例 | [main](README.md) | 统一审计基线，包含研究代码、封存结果与 CPU 回归 |
| 独立审阅 | [handoff/sys0-r34](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/HANDOFF.md) | 固定快照 `48f2bcd61ce0501f36fcba111f06e30bff68a679`，含 R34 终版研究树、便携复算脚本及完整历史 CI |
| 继续研究 | [双路线任务书](NEXT.md) | 从审定的共同基线进入各自工作树。历史版本见[整合清单](docs/history/R34_REFS.md) |
| 查原始实验环境 | [复现说明](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/REPRODUCE.md) · [构建记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/build_sha.json) | 本机路径只作历史参考。完整原始状态、控制资产、第三方依赖和未推送修改需要另行核实 |

### 新账号首次自检

在新目录使用 Git 和 Python 3.11。代码审阅及公开数据复算无需推送权限。保留完整 Git 历史，R10 测试会读取历史提交。

```bash
git clone https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git rua-review
cd rua-review
git rev-parse HEAD
python3 -I -B scripts/check_r34_ledgers.py
git branch -r --sort=-committerdate
git log -1 --oneline origin/main
```

复算命令成功时末行以 `404 records match` 开头。脚本读取 [3 份 CSV 和 XR JSON](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/48f2bcd61ce0501f36fcba111f06e30bff68a679/research/r34/results)，复核协议哈希、情景配对、交付与拒绝计数以及同步物理状态摘要。它不会启动控制器，不能独立证明物理接触或逐步运动。原实验方的 [轨迹复核记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/independent_verification_r34.json) 和 [原始复核程序](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/verify_r34_independent.py) 另列。

已有本地实验目录时先运行 `git status --short --branch`、`git worktree list` 和 `git fetch origin`。比较远端与本机的提交、未跟踪文件和封存清单。正在采集的目录留给原执行者，审计使用独立目录，避免竞争 ROS、端口或物理写权。

## 2　从源码理解系统

1. **上层与托管**　先看 [R18 的 XR 接入](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R18_XR.md) 和 [R34 Direct/XR 对照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/run_xr_paired34.py)。上游 [XR-Harness 固定版本](https://github.com/X-Square-Robot/xr-harness/tree/6865484ca739228f814a6a1485e0d66db23846c5) 承担命令托管与权限管理。实验可用脚本发起，无需 LLM。
2. **执行与技能**　看 [R33 移动状态机](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r33/harness_mobile33.py)、[通用 Socket 适配器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/src/rua/backends/go2x5_socket.py) 和 [R34 同技能策略](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/policies34.py)。沿一次抓取、携物行走、四足站定、放手和回撤追踪观测、指令与失败恢复。
3. **物理与评分**　对照 [观测过滤](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/common34.py)、[仿真实现](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/testbed/plant34.cpp)、[求解器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/testbed/solver34.cpp) 和 [独立评分](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/evaluator34.py)。区分决策时能看到的数据与评分器事后访问的真值。HOLD 回执不能代表机器人已经停稳。

## 3　哪些结论可以沿用

| 阶段 | 证据及局限 |
|---|---|
| [R23](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R23.md) · [R26](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R26.md) · [R28](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R28.md) | 隔离仿真获得相对运动与连续交接证据。保持控制会话和释放后重新准入需要分开处理 |
| [R30](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R30.md) · [R31](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R31.md) | 构型域净空有条件。R31 交接复核消除了 5 次错误后继，自适应恢复 10/12，强固定纠偏 11/12 |
| [R32](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R32.md) · [R33](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R33.md) · [复核](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/AUDIT_R32_R33.md) | 486 条静态及 400 条移动主实验记录。R33 完整策略交付 26/35、正确拒绝 5/5。各方法能力不同，不能把全部提升归给决策层。带物跨越的是两桌之间的平地 |
| [R34 协议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/PROTOCOL34.md) · [终版图表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/figures) | 同技能对照拆开了操作技能和执行决策。R33 侧翻失败的单纯高度解释已被复查挑战，继续调低抓取高度存在碰桌反例 |

### R34 原协议复核要点

以下沿用预设拒绝标签和记录结束时的评分。严格 42 秒截止、真实物理反例与接口限制见[独立审计](reports/SYS0_R34_AUDIT.md)。带噪可恢复严格物理交付为 30/36 对 25/36，同时按期声明为 27/36 对 23/36。

B 表示规则基线，H 表示状态与时间决策。0 和 1 区分原技能及升级技能。真值组含四种组合，B0 与 H0 分别交付 16/48 和 13/48。下表只比较共用 G1 的两组，综合正确包含按任务定义应当拒绝的机会。

| 测试 | 交付 B1 → H1 | 正确拒绝 B1 → H1 | 综合正确 B1 → H1 |
|---|---|---|---|
| [平行工位，真值](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/confirm34_oracle_ledger.csv) | 48/48 → 48/48 | 8/16 → 16/16 | 56/64 → 64/64 |
| [平行工位，带噪延迟丢帧](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/confirm34_deployable_ledger.csv) | 31/36 → 25/36 | 6/12 → 11/12 | 37/48 → 36/48 |
| [90° L 型工位，真值](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/confirm34_lstation_ledger.csv) | 10/10 → 10/10 | 5/10 → 10/10 | 15/20 → 20/20 |

- 真值两组的综合净胜都来自时间不足时拒绝。带噪组 H1 的安全停机为 7 次，B1 为 3 次。H1 另有一条独立物理违规标记，先核查原始记录再解释。
- [Direct/XR 12 条](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/research/r34/results/xr_paired34_summary.json) 包括三对同步、两对异步及两次撤销。同步对比仅指记录的物理状态摘要相同。与上述 256、96、40 条合计 404 条，实验目的和分母不同。
- **下一轮**　先验证同状态的恢复机会及通用接口的实际行为。带噪退化与放手接触另立对照，保留不确定性感知作为后续候选。

## 4　交给新账号的首条指令

> 阅读 main/HANDOFF.md、目标分支的 AGENTS.md 及 R34 终版协议和报告。列出当前分支、最新远端提交、已有的后续工作和本机缺失资产。先在独立目录运行交接快照的账本检查，解释 H1 在真值、噪声与 L 型工位的交付和拒绝差异。查清其他执行者正在推进的任务，再从确认后的研究基线另开工作树。保留原始失败、保护、冻结控制器及历史封存，区分公开计数复核与完整物理复现。

## 5　维护约定

每轮封存后先推送经审查的研究代码、协议、结果摘要和复现说明。核对远端提交后，再更新本页的版本、证据、后续问题与首页入口。新快照沿用可复算检查，保留旧提交链接。不要把密钥、模型权重、完整轨迹或本机私有配置提交到公开仓库。这里记录最近一次已核对的远端版本，本机文件不会随账号切换自动同步。
