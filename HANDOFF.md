> **R47 分支交接 · 2027-01-02**　请从 [共同任务书](docs/plans/r47/README.md) 和 [分工与启动词](docs/plans/r47/START.md) 开始。[R46 联合审计](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/72af1b1998f362dbd5773bbc3473e468e387e318/reports/audit_r46/README.md) 与 [A6 复审](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f0c2ddf27b752aabd6c7c8c47ae0c367264d40d8/reports/audit_r46a7/README.md) 用于研究追溯。下文旧任务和时窗已关闭。

# RUA 跨账号接手指南

更新于 2026-12-31 · [R34 研究终版](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/16d58043c920a9d83d7629c7e8a712540fb0acad/reports/SYS0_R34.md) · [交接快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/48f2bcd61ce0501f36fcba111f06e30bff68a679) · [独立审计](reports/SYS0_R34_AUDIT.md) · [当前分工](NEXT.md) · [全部分支](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/branches)

**R35 已结项。** [主审复核](reports/SYS0_R35_RESULTS_R36_G0.md)记录了两状态的恢复用时、XR 验收与物理结局的区别。A3、B4.3 的授权均已消费。main 已整合到 R42-B 及无动作 LLM 接口，保留 R34 回归。[R36 J1](reports/SYS0_R36_J1_REVIEW.md)第 22 格保护停批，禁止续跑。[R37](reports/SYS0_R37_REVIEW.md)已结项，保留全部未知和保护记录。[R38](reports/SYS0_R38_REVIEW.md) 已结项，停批后不得续跑。[R39](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/bbeffdefffb93abc5ad9198b2e4c23d9a751e219/reports/r39/REPORT.md) 已停批。[R40 复审](reports/SYS0_R40_REVIEW.md)保留有价值的交付信号。[R41 复核](reports/SYS0_R41_REVIEW.md)保留 SL 分层信号。[R42-A](reports/r42a/REPORT.md) 与 [R42-B](reports/r42b/REPORT.md) 都已停批。R40 作者记录可在[原提交](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/HANDOFF.md)查阅。历史分支使用[固定版本索引](docs/history/R35_R42_REFS.md)。

**当前唯一研究入口**　[agy 的 WSL 任务书](docs/plans/R43_AGY_12H.md)。R43 继续使用现有研究分支、原机时钟与原许可。跨账号阅读本文件不会启动实验。[语言接口](docs/MOBILE_LLM.md)仅完成无动作试点。

**科学问题**　在 Go2-X5 移动抓放中，固定底层控制器和可用技能后，执行层何时应该继续、退回底盘重定位、重试或拒绝？分别衡量物理交付、正确拒绝、虚假成功、安全事件与代价。当前实证来自 MuJoCo 仿真。

## 1　先选版本

| 工作 | 入口 | 使用方法 |
|---|---|---|
| 查进度、运行基础示例 | [main](README.md) | 统一审计基线，包含研究代码、封存结果与 CPU 回归 |
| 独立审阅 | [handoff/sys0-r34](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/HANDOFF.md) | 固定快照 `48f2bcd61ce0501f36fcba111f06e30bff68a679`，含 R34 终版研究树、便携复算脚本及完整历史 CI |
| 继续研究 | [当前任务书](NEXT.md) | 按当前任务指定的固定提交建立独立工作树。历史版本见[整合清单](docs/history/R34_REFS.md) |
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
- **现阶段**　agy 接手 R43。沿用原机工作树和剩余预算，对照验证可靠交付、实际撤离与签收。

## 4　交给新账号的首条指令

> 阅读 main/HANDOFF.md、目标分支的 AGENTS.md 及 R34 终版协议和报告。列出当前分支、最新远端提交、已有的后续工作和本机缺失资产。先在独立目录运行交接快照的账本检查，解释 H1 在真值、噪声与 L 型工位的交付和拒绝差异。查清其他执行者正在推进的任务，再从确认后的研究基线另开工作树。保留原始失败、保护、冻结控制器及历史封存，区分公开计数复核与完整物理复现。

## 5　维护约定

每轮封存后先推送经审查的研究代码、协议、结果摘要和复现说明。核对远端提交后，再更新本页的版本、证据、后续问题与首页入口。新快照沿用可复算检查，保留旧提交链接。不要把密钥、模型权重、完整轨迹或本机私有配置提交到公开仓库。这里记录最近一次已核对的远端版本，本机文件不会随账号切换自动同步。
