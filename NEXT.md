# R42-A ｜ agy 独立研究

[主审复核](reports/SYS0_R41_REVIEW.md) · [51 对结果](reports/audit_r41/c_pairs.csv) · [完整任务书与启动条件](docs/plans/R42A_AGY.md) · [预分配矩阵](docs/plans/r42a/blocks.csv) · [R41-B 交接](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3161412738fdc558521d33337737075d021af8e/reports/r41b/REPORT.md)

**当前任务**　agy 从 `b3161412738fdc558521d33337737075d021af8e` 新建 `research/r42a-agy`。先用相同的停靠和交权条件，在 64 对 SL 复合扰动上复验 42 秒交付，再查 40 对其他模板。独立探索高延迟恢复后的实测撤离与完整验收。末端偏航只做隔离的原语诊断。

**运行状态**　发布允许离线开发，不自动启动实验。原机用户明确发出本轮启动指令后，一次连续最多 12 小时、全部阶段合计上限 304 次隔离仿真。所有入口共用一个 STOP。Codex 无并行物理额度。R41-A、B 旧批均关闭，禁止补跑或借用许可。

## 给原机 agy 的启动词

```text
启动 R42-A，按 origin/main 的 NEXT.md 和 docs/plans/R42A_AGY.md 在原机执行隔离 MuJoCo 实验，最多 12 小时。从 b3161412 独立开发，先核两次停批与共同防护，按表完成 S/C/X。自主选择一个尾段机制做 D/L，再独立验证偏航 Y。每关通过即继续，全局硬停不续跑，保留失败，推送研究分支并汇报。
```

[R41-A 任务快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1de93ea9a5d56d63f2a821f0389ea2b9d232efbe/NEXT.md) · [R40 复核](reports/SYS0_R40_REVIEW.md) · [R39 任务快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b36d79205a1358f5e331c8f7b7d246d2614d7eef/NEXT.md) · [R39 停批记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/bbeffdefffb93abc5ad9198b2e4c23d9a751e219/reports/r39/REPORT.md) · [R38 主审复核](reports/SYS0_R38_REVIEW.md)

R39 已在 G0 第五格停批，旧启动词和旧额度均失效。R40 收作探索证据，禁止借用旧授权补跑。下文为历史索引。

旧分工和启动词仅供查证。[R38 授权快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/748a998b4e6cf303ead0db06742315189a52a65a/NEXT.md) · [R38 封存](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/REPORT.md) · [R37 复核](reports/SYS0_R37_REVIEW.md) · [R36 复核](reports/SYS0_R36_J1_REVIEW.md) · [R35 结项](reports/SYS0_R35_RESULTS_R36_G0.md)

## 历次审计索引

[R35 末轮启动前审核](reports/SYS0_R35_CLOSEOUT_REVIEW.md) · [原 A3 计划](docs/plans/R35A_CLOSEOUT.md) · [原 B4.3 计划](docs/plans/R35B_CLOSEOUT.md) · [旧授权快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/1062d79f5798dec73450c3deec13bd92ff2090ca/reports/audit_r35)


2026-12-26 · [A2-CF 结果复审](reports/SYS0_R35_A2_RESULTS.md) · [B3 与 G3 结果复审](reports/SYS0_R35_B_RESULTS.md) · [A2 主审复核](reports/SYS0_R35_A2_REVIEW.md) · [B3 与 G3 启动裁决](reports/SYS0_R35_B_LAUNCH.md) · [A1 与 B1 复核](reports/SYS0_R35_FOLLOWUP_REVIEW.md) · [G2 审计](reports/SYS0_R35_G2_AUDIT.md) · [接手指南](HANDOFF.md)

[原 A 任务书](docs/plans/R35A_T1_REVIEWED.md) · [原 B 任务书](docs/plans/R35B_CONTACT.md) · [本轮之前的裁决](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/0b295488c3854f8d7f3ba8d8f112c91c9c0e485f/NEXT.md)

<a id="joint-g3"></a>

## G3 同步联调的准入与验收（已完成）

以下为原规则存档。[复审](reports/SYS0_R35_B_RESULTS.md)已完成，原 B3 和 G3 单次许可均已消费，禁止复用。

**只验证冻结 H1。** A 的 ARM/BASE 是单次人为干预，未提交可在线运行的替代策略。A 的 v2.1 兼容包、B1.3、R0 基线、整合执行版本及机器可读矩阵已经复核。仅批准表中的固定版本。B3 的忙闲仲裁、A2 新的余时样本、承载控制均另列。禁止直接混合成一条新策略。

1. 主审锁定 A 输入与 B 运行器的完整提交及摘要。Codex 在独立整合工作树从 B 版本出发，按任务书只读接收 A 的四个输入和裁判文件，记录依赖和整合 SHA。代码与结果在独立联调分支的 B 责任区提交。agy 复核 A 输入、前缀和独立评分，不写联合运行目录。共享物理锁、缓存隔离、原控制器、原保护和输出目录规则继续生效。
2. 固定 testbed34、G1、原 H1、平行双桌真值、phase/shift 0、seed 0，研究直连、公共 Direct、公共 XR 各自独立冷启动。先验证 F1，再 F2、F8、F7。禁止将参考动作、未来状态、故障表或裁判标签送给决策者。不得用 testbed35a 的延长 HOLD 替换原版。

| 条件 | 分配 | 判据 |
|---|---:|---|
| F1 正常 | 3 | 物理交付、按时可信声明与全程回执 |
| F2 偏移和放手后受扰 | 3 | 保持原恢复行为，交付与声明分别计分 |
| F8 途中落地 | 3 | 核实触地、诚实拒绝、交权与短 HOLD，禁止声明交付 |
| C34 F7 s0 | 3 | 独立时间拒绝类。原点 5750、tick 3137、步 21435，余时 10.63 s，D3 估时 10.8 s。核实未落地、物体受 B 桌支撑、无指垫、无成功、原短 HOLD 120 步 |

3. 共 12 格、每工况 3 对共 12 对。4 格研究参照与 8 格公共接口分列。三路同窗逐步比对观测、原语、ID、动作和代次、阶段、控制及状态列 0–62。预登记排除的凭据和壁钟字段，同步输出原始摘要、规范化摘要、首差步列与最大差。跨 A/B 只比较共同起点、相同截段、相同物理语义。A 的 HOLD 控制日志写实际锁存目标，R34 旧日志可能保留旧求解值，不能直接对这部分原始列判等。
4. 以物理相对步 [20900,21000) 核 42 s 末窗。另核声明 tick t 的 [5t−100,5t) 及此前抓持、托举和保护。t ≤ 4200，tick 4200 只允许核验与必要保护，不新增任务运动。逐项记录提议、写入、接收和首次生效是否越过边界。短 HOLD 缺窗记 NA，按分配目标判定，禁止计为交付或长时静稳。
5. 输出 6 个交付、3 个落地拒绝、3 个时间拒绝的分层证据与失败清单。通过要求完整 12 对等价、各分配目标通过且无红线问题。保真与任务验收独立判定。缺失、越权、错误成功、未知后重发、保护绕过、错误归属或首个未解释的同步分歧，暂停受影响试验并封存。不得补换种子或覆盖失败。完成后交主审，不能自行合并 main。

下文保留首轮分工与通用规范。首轮原文见 [固定任务书](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/f56f27d4dbbbdd56c860f34ba8a39629f308632b/NEXT.md)。本轮范围和启动条件以上文及两份后续计划为准。

## 首轮任务与通用规则

**共同问题**　固定机器人控制能力后，高层 Agent 如何既能可靠发起、检查和撤销操作，又能在故障后选择合理的恢复行动？A 检验决策选择，B 检验执行通路。最终用相同策略经不同通路的物理轨迹检验两者能否组合。

| 负责人 | 首轮计划 | 工作分支 | 本轮主要产物 |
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
- 可同时开发、跑轻量单测和离线分析。同一台机的物理实验、时延测试与重负载构建串行。两条新路线在同一 WSL 用户下共用 `$HOME/.cache/rua/r35-physics.lock`，**B3.1 与 G3 的固定入口在内部取得此锁，不得外套同名 flock。** A2-CF 入口自行持有独占锁或核实继承的同一锁描述符，仅探测锁忙无效。 其他没有内置锁的入口先 `mkdir -p "$HOME/.cache/rua"`，再用 `flock -n "$HOME/.cache/rua/r35-physics.lock" <本轮命令及参数>` 包住整个运行进程树。锁忙就先做离线工作。旧任务不一定使用该锁，另查正在运行的实验，绝不代停。多用户或多机先约定等价独占方式。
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
