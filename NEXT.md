# R35 · RUA 与 System0 之间的 Execution Harness

2026-12-26 发布 · 首轮实验任务书 · 尚无 R35 实验结果  
[接手指南](HANDOFF.md) · [独立审计](reports/SYS0_R34_AUDIT.md) · [历史版本清单](docs/history/R34_REFS.md)

**共同问题**　固定机器人控制能力后，高层 Agent 如何既能可靠发起、检查和撤销操作，又能在故障后选择合理的恢复行动？A 检验决策选择，B 检验执行通路。最终用相同策略经不同通路的物理轨迹检验两者能否组合。

| 负责人 | 立即执行 | 工作分支 | 本轮主要产物 |
|---|---|---|---|
| agy | [A · 同状态反事实恢复](docs/plans/R35A_AGY.md) | `research/r35a-agy` | 冻结协议、15 状态分支账本与反例 |
| Codex | [B · 公共 Runtime 与 Direct/XR](docs/plans/R35B_CODEX.md) | `engineering/r35b-codex` | 修复协议与回执、公共接口任务、故障测试、三路对照 |
| GPT-Chat | [双路线联合复核](#review) | 读取两条提交线与 PR，不参与候选策略实现 | 审计意见、合并判决、下一轮任务书 |

GPT-Chat 以 GitHub 上可定位的提交和执行者汇报为输入。每次提交审计时同时读取对方的最新进度。通过人工发起的对话开展复审，仓库没有自动唤醒审核者的后台任务。

## 1　同一项目，独立工作树

二人在同一个 WSL 项目父目录下工作。每个 Agent 仅运行自己的一组命令。在既有完整克隆中先确认 origin 对应本仓库，保留正在使用的分支、进程与未提交文件。若目标分支已有自己的工作树，核实后进入该树，不能覆盖或重绑。新环境可先完整克隆一次。

```bash
git remote get-url origin
git status --short --branch
git worktree list
git fetch origin
git branch --all
```

仅 agy 首次创建 A 工作树时运行

```bash
git worktree add --track -b research/r35a-agy ../rua-r35a-agy origin/research/r35a-agy
cd ../rua-r35a-agy
```

仅 Codex 首次创建 B 工作树时运行

```bash
git worktree add --track -b engineering/r35b-codex ../rua-r35b-codex origin/engineering/r35b-codex
cd ../rua-r35b-codex
```

每个 Agent 在自己的目录内确认版本并记录启动时的完整 SHA。若已有进度，使用两条路线的共同发布基线核对，不得重置本地修改。

```bash
git status --short --branch
git rev-parse HEAD
git merge-base origin/research/r35a-agy origin/engineering/r35b-codex
python3 -I -B scripts/check_r34_ledgers.py
```

- **A 独占** `research/r35a/`、`tests/r35a/`、`reports/r35a/`。仅在本路线的副本中扩展观测和分叉。
- **B 独占** `src/rua/`、`research/r35b/`、`tests/r35b/`、`reports/r35b/`。在适配层实现 R34 协议，维持公共核心无 ROS、MuJoCo、Torch 和 XR 依赖。
- **共同只读** R31–R34、全部历史报告、控制资产、基准、审计摘要、CI、锁文件、根目录索引、两份已发布任务书。新增协议与变更提案放在各自路线目录。跨路线需求由审核者统一协调。遇到旧程序硬编码路径或自动清目录，先在各自入口隔离或拒绝启动。
- 每个工作树使用独立虚拟环境、编译与缓存、socket、临时目录、日志和唯一运行目录。完整输出存放在仓库外，不提交私有路径、密钥、权重、绝对本机配置或大轨迹。只读使用经核验的相同冻结资产。任何既有输出目录都不可复用。
- 可同时开发、跑轻量单测和离线分析。同一台机的物理实验、时延测试与重负载构建串行。两条新路线在同一 WSL 用户下共用 `$HOME/.cache/rua/r35-physics.lock`，先 `mkdir -p "$HOME/.cache/rua"`，再用 `flock -n "$HOME/.cache/rua/r35-physics.lock" <本轮命令及参数>` 包住整个运行进程树。锁忙就先做离线工作。旧任务不一定使用该锁，另查正在运行的实验，绝不代停。多用户或多机先约定等价独占方式。
- 两边从同一发布提交出发。实验期只向本人工作分支普通推送，不强推、不自行合入 main、不直接拉取另一方未审代码。运行前登记代码与协议，形成单独提交并保存锁定摘要。结果放第二个提交。若协议变化，作废相应批次的确认性口径并附变更理由，保留旧证据。

## 2　双方都要提供的证据

各自提交 `research/r35a/PROTOCOL.md` 或 `research/r35b/PROTOCOL.md`，另在对应报告目录提交 `REPORT.md`、`manifest.json`、`episodes.csv`、`events.jsonl` 和独立复算入口。名称由路线前缀区分，事件可仅发布决策和异常摘要。给出一条从仓库根运行的无原生依赖复算命令。原机另留完整轨迹、二进制及原始输入散列。

| 文件 | 共同最低字段 |
|---|---|
| manifest | 基线 SHA、执行 SHA、协议与评分器摘要、构建/资产/依赖版本、dirty 状态、计划矩阵、随机流、命令、分配数与实际运行数、异常和重跑清单 |
| episodes | run_id、case_key、route、condition、policy、transport、seed、origin_step、terminal_reason、safety_stop、at42、claim_tick、verified_claim42、task_path_m、evidence_sha256 |
| events | run_id、sim_step、tick、event、request_id、epoch、phase、reason、evidence_id，按需追加测量值和壁钟时间 |

- 500 Hz 物理步和 100 Hz 决策时钟以 origin 对齐，壁钟延迟另列。严格 42 s 取相对步 20900–20999，逐帧要求 B 桌支撑、无指垫接触、水平误差 ≤15 mm、物体速率 <15 mm/s，并核抓持、抬升和安全。回执另核真实效果与 tick ≤4200。撤臂与静稳独立记录。保护、错误声明、缺窗、不可执行、技术失败与正常拒绝分列。缺失保留空值和原因，全部分配计数时不作成功。
- 独立评分先读匿名物理数据，再连接策略、目标标签和报告。裁判可以使用真值，控制器只获得原允许的信息。保留各种失败及空分母，严禁把 HOLD 回执写成整机静止。只在专用仿真中进行，不禁用保护，不改冻结底层，不发真机命令。
- 通用回归执行 `uv sync --locked`、`uv run --locked ruff check .`、`uv run --locked ruff format --check .`、`uv run --locked pytest -q`、`python3 -I -B scripts/check_r34_ledgers.py`。行为改动另跑 E001 与 headless 检查。不能执行时明确标记原因，CPU 通过和物理复现分开报告。

<a id="review"></a>

## 3　审核与下一轮发布

| 关口 | agy 可独立推进 | Codex 可独立推进 | GPT-Chat 的审核动作 |
|---|---|---|---|
| G0 | 锁定分叉、资格、终点、反例 | 锁定协议、失败夹具、三路验收 | 检查两边共同基线、评分时钟、权限、写区和资源冲突 |
| G1 | 原版锚点和首批 7 状态 | CPU 故障矩阵、Lift 验证、首组同步对照 | 查首个差异、异常和声明真实性，先读账本再对照叙述 |
| G2 | 补全 15 状态，分层报告 | 完成 15 格通路矩阵 | 逐 SHA 核 CI、变更、遗漏和负例，独立重计终点、里程及分母 |
| G3 | 提供冻结候选策略及参考轨迹 | 提供公共入口与传输适配 | 两边通过后在独立整合树复跑共同样例，再决定哪些内容合入 main |

每个关口向审核者提交以下内容。遇到失败先上报明确的最小复现、影响范围与未完成项，可继续不受影响的独立部分。不能以另一条路线尚未完成为由改写自己的基准。

```text
路线 / 关口 / PR 或分支 / 完整代码 SHA / 结果 SHA
共同基线 / 另一工作分支的已知 SHA 和影响
协议与锁定记录 / 实验命令 / CI 链接 / 复算命令
计划、完成、缺失、重跑与保护终止数 / 首个反例
支持的结论 / 不支持的结论 / 需要主审裁决的接口变化
```

审核者分别给出通过、限定通过、需修订或证据不足。每条结论标明依据来自 GitHub 独立复算、原机审计或执行者未独立复验的汇报。合并前核验 PR 当前 SHA 与评审对象一致。若某条路线受阻，另一条符合条件的独立工作可先接受，跨路线主张保持待验证。

联合试验先让旧 H1 在研究端和公共 Direct/XR 保持原行为，再用 A 已审候选替换决策，其他输入一致。至少包含一例名义搬运、偏移恢复、掉落拒绝和一例 A 的时间门反例或边界。没有合格候选时只做旧 H1 通路验证。若通路已改变原决策前状态，先查传输和时钟。新一轮由 GPT-Chat 综合两份报告后发布，当前不启动大规模调参、训练或真机试验。

旧版交接索引见 [R31 及更早历史](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/48f2bcd61ce0501f36fcba111f06e30bff68a679/NEXT.md)。
