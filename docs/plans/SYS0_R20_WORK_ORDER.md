# SYS0-R20｜扩大到原生 MuJoCo 的技能交接实验

2026-12-24 · 本机 Codex 长程任务书 · **计划已编制，实验尚未执行**。接到用户执行指令后自主推进至 Z。发布计划不运行仿真。

[为什么改变限制](../research/SYS0_R20_R19_REVIEW.md) · [实验与验收协议](../protocols/SYS0_R20_SIMULATION.md) · [矩阵](SYS0_R20_MATRIX.json) · [队列](SYS0_R20_QUEUE.json) · [只读检查器](check_r20_plan.py)

**首要产出**　用冻结控制器、可证的参考所有权和实际物理测量，判断改变静态交接方式能否使 Go2-X5 获得可重复的任务入口。满足协议时直接完成等时保持和原 +Z 10 mm 的实测与复验。无合格入口时完成最深可达的原生证据、独立简化物理任务和一个能改变结论的下一步。不能仅以整理历史表格或提出下一次计划结束。

## 0　授权和范围变化

用户已允许扩大研究。按本任务书交办本机执行后，按新协议在**独立空载 MuJoCo 仿真**中开展本方开发、隔离求解、原生自然站立、独占的静态初始化、等时零增量和满足条件后的原 C。上限 10 次原生冷启动，非零运动最多两次。一次原生冷启动从启动首个原生进程前占槽。上限不是用完指标。无需因为 R18/R19 旧批零预算、缺历史 INIT 授权记录、没有真实 N3 或尚无精确策略 ID 单独停工。若原生接口与现行保护不允许某项操作，只关闭对应路径。无权接入硬件或修改控制器。

范围优先级为当前用户指令、适用的实际保护及独立有效约束、本轮协议与任务书、历史资料。逐条辨别实验假设和运行保护，保留所有原生安全检查、看门狗、停止规则和原精度分数。R19 的 EMPTY 限定于已看见的旧入口，不能用来否决新仿真试验。R16、R18、R19 的命令和槽位不得与新批混用。使用同一冻结 WBC/MPC/RL/PD，不做独立 IK、调权、回写状态、加第二发布器、改时钟、开启外部模型或训练。禁止真实设备、带物和接触抓取。禁止本机自动推送。

## 1　A0｜在本机从正确应用起点开工

在 WSL 已有应用仓库只读核对 origin 指向 Leo-6-maker/RUA4Loco-Manipulation，输出不含凭据。先读本机 AGENTS.md、NEXT.md（如有）、状态、运行约束和未决账本。计划仓库与本机应用是两条血缘，不能把公开代码合并进研究树。由交办消息设置完整 PLAN_SHA，在同一 bash 子 shell 执行。网络不可用时可用已经存在且可核验的同一对象与跟踪分支。

```bash
set -euo pipefail
: "${PLAN_SHA:?Supply the exact R20 planning commit}"
[[ "$PLAN_SHA" =~ ^[a-f0-9]{40}$ ]]
git status --short --branch
git worktree list
ref=plan/sys0-r20-static-handoff
git fetch --no-tags origin "refs/heads/$ref"
test "$(git rev-parse --verify "$PLAN_SHA^{commit}")" = "$PLAN_SHA"
git merge-base --is-ancestor "$PLAN_SHA" FETCH_HEAD
test "$(git rev-parse "$PLAN_SHA^")" = a6d7824976cea3ab339c004991de91e6f860a080
plan_dir=$(mktemp -d)
git archive "$PLAN_SHA" AGENTS.md README.md ROADMAP.md docs configs/experiments/E003.json reports/E003.md | tar -x -C "$plan_dir"
check="$plan_dir/docs/plans/check_r20_plan.py"
python3 "$check"
python3 "$check" --list > "$plan_dir/design.jsonl"
base=f657486019023a547e2eaa52ef66e1947d4c7457
test "$(git rev-parse --verify "$base^{commit}")" = "$base"
git merge-base --is-ancestor "$base" refs/heads/research/sys0-r19-whole-body-admission
git merge-base --is-ancestor f9429ae79ba1fc44ca40264482d68004d25dfbd5 "$base"
git merge-base --is-ancestor 82427b22d5b163bd615b8e268373eb3a2ddbac8a "$base"
git show -s --format=fuller "$base"
git branch --list 'research/sys0-r*'
```

核对导出目录的 AGENTS、START_HERE、CURRENT_STATUS、ARCHITECTURE、ROADMAP 和队列 files。未提交改动保持原样。若分支已前移，记录前移差异，仍从此处指定的已验证提交开工。首次执行且分支与目录都空闲才执行第二段。已有工作树只在血缘、身份、campaign 和账本一致时续跑，不能重置旧树或重复占槽。若无法核实身份，只继续外部只读核查并报告。

```bash
branch=research/sys0-r20-static-handoff
dest="$HOME/projects/rua-sys0-r20-static"
test ! -e "$dest"
if git show-ref --verify --quiet "refs/heads/$branch"; then exit 1; fi
git worktree add -b "$branch" "$dest" "$base"
cd "$dest"
test "$(git rev-parse HEAD)" = "$base"
```

将本批证据写到本机独立的 outputs/SYS0-R20/<campaign_id>/ 或本机指定输出目录。保存设计快照、代码身份、构建、环境、配置、能力、各阶段时限、首个阻塞、检查点和剩余预算。任何中断后先只读恢复，疑似启动过的槽按已消耗，未决参考严禁重发。保持全部旧封存数据只读。

## 2　MAP｜一次性弄清拦截点

1. 查本机 SYS0-R19 原始研究目录及 WSL 关联输出，核对 SYS0_R19.md、manifest、decision_card、common_intervals、paired_admission、policy_lineage 和 design_ledger。复核摘要声明的 345 个文件与 538 个来源指针的实际覆盖范围。以原始记录为准。缺少精选副本时直接走 WSL 原档。记录与计划的差异。
2. 从同一启动复原 15 个 DIRECT、30 次预检中一条典型、一条最不利的完整事件链，自动核对其余。把端点误差、W[0]、第一跳、整窗分别量化。按启动交叉列出 197 和 159 的交集、差集、首次可用控制状态、最后可行区间、reset/反馈/保护/写权的重叠与时钟误差。只有采样点则只报告采样证据。不得选择预期最好的固定 tick 或抢发。
3. 输出 gate_map.csv，列出每个门槛来自哪里、适用哪个阶段、是否当前仍需、失败后如何处置。查源码、有效配置、实际安装文件和调用链。明确 B 前的限制属于旧实验调度、接口缺能力、技术写权不足还是实际禁止。若只有旧实验顺序的约束，按新 SIM_INIT 方案继续，不索要旧批历史授权。
4. 输出 gate_diff.md，列明 R19→R20 哪些限制改变，哪些保护不动。对历史 23,656 条臂应用链按实际覆盖与关联方法复核样本，不重写整个观测系统。J2 仅测试 owner 证据和 purge 的必要性，不改变已冻结基线。禁止把上一轮 525 项回归当作本轮结果。

## 3　LAB / SELECT｜实际开发与可辨识性验证

- 先跑现有测试确认基线，写会失败的确定性用例。复用 R18 XC 所有者和账本、XD 回执对账、R19 快照与评分、已有独立反馈监督。XR 上层保留，原生路径首选固定脚本，不把 RTC 或 Brain 引入时序关键链。核心不依赖 ROS、MuJoCo、模型或 XR。
- 在新应用树实现只读预览、限域许可、一次性提交、主动取消后的未决追踪、版本及来源映射、匹配评分和独立停机记录。实际模块名按本机已有结构决定。保留可复现命令、代码差异和自动测试。先验证无输出模式，再在执行器不可达的隔离图测试原实际接收、窗口和冻结 MPC。故障、旧窗与竞态只允许在隔离层注入。
- 按矩阵覆盖 Q01–Q12，逐条记录证据。Q08 尤其要查相同 7D 续发是否改变任何有效目标。必要时在相同观测下比较 I14 与 I7 的实际参考、安装座代价及姿态变化。不能把组合干预当纯时间差。若缺生产接口，交付可运行的隔离最小原型和具体缺失函数/回执，继续 N 与 ALT。
- 在首个处理组启动前冻结一份 route.json，含 N、唯一 I 或 NONE、选择理由、场景、程序、时钟、初态、观察和停止范围、试次次序、评分规则、可用硬上限和证据判据。N1 允许在 I 尚不可用时独立采集；使用 N1 选择候选时明确标探索性，不能作为盲留出验证。启动前先冻结 N 的规则。测试中不得换候选、放宽限值或把失败重新定义成通过。

## 4　N / I / HC｜推进到物理结果

严格执行[协议第 2–4 节](../protocols/SYS0_R20_SIMULATION.md)。依赖指向能力和事件，不是要求 N 全组跑完才开 I。N1 有资格即做，不等 I 或 ALT。实际顺序 N1、I1、I2、N2、N3、I3、H1、C1、C2、H2，跳过不适用项并留原因。每槽运行前再次核对当前权限、剩余预算、保护与原始期限。只准本地原生仿真，实时负载试验串行。

- 先确认有无可辨识干预与合法静态窗口。记录参考变了没有、求解器认了没有、后续指令是否应用、世界 TCP 如何移动，最后检查原入口是否重新出现。不要把新的零点当作物理效果。
- 如果静态路线合格，继续等长对照和原运动，不停在一份后续建议书。若 I 根本不支持，仍检查 N 是否存在本次实际合格机会。所有 C 均保留原标准，失败不转入 E。原生试次不能靠强制触发保护来测试停止。
- 当资格不足时先列最少阻塞条件。若同版本 N1 没有新证据价值，不反复原样启动。若所有者静态安装真实生效却不改善偏差，报告静态干预无效，不再追加第三种方案。若共享保护或威胁隔离的问题发生，停止全部剩余原生任务，确认已退出并继续独立允许的工作。

## 5　ALT｜另一条必须完成的物理任务线

独立执行 [E002-Handoff](../protocols/SYS0_R20_SIMULATION.md) 的 60 个简化 MuJoCo 单元。可在原生路径受阻时先完成，不以 Go2 入口为前提。不得同时占用原生实时测试的主机资源。运行已有基线与 XC 共核对照，保留各自上游能力。先检查一个正常、一个旧请求和一个同几何合法新授权，然后以同一冻结构建覆盖完整矩阵。资格缺失时记录到达层，交付实际可运行的最小对照。明确区分运动效果、意图合规、几何终点与延迟代价。

## 6　SCORE / Z｜互斥判决和交付

主判决按以下优先级选第一条成立的。范围仅限本批观察，ALT 单独下结论。每个否决说明最先改变结论的一项事实，禁止写成笼统的“动力学不可靠”。

| 判决 | 证据与下一步 |
|---|---|
| STOPPED | 共享保护触发、异常运动、隔离或退出失败。先处理首个保护事件 |
| UNVERIFIED | 身份或关键时序缺失，无法判断实际到达的阶段。只补最早影响主结论的证据 |
| NO_INTERFACE | N 未获得入口且原接口无法合法执行 I。给出最小可验证接口、受支持替代技能或后端 |
| NO_TREATMENT | N 无入口，候选与原控制目标等价、错过窗口或没有实际安装。明确首次分叉 |
| STATIC_LIMIT | 确认干预和有效应用，仍无可重复静态入口。分别注明绝对偏差、重复性、停止或其他状态条件 |
| TRACKING_LIMIT | C 已有足够目标和应用证据，按冻结标准实际跟踪失败。定位位置、方向、姿态、底座与停止 |
| STATIC_ONLY | 有静态资格，但 H/C 未合格启动、未完成归因或尚无独立复验。列实际正例与缺项 |
| REPEATED_C | 两次 C 原评分均合格，H 对照、保护和退出齐备，效果归因成立。只建议下一轮反向活动取消研究 |

已发生且可证的 C 跟踪失败优先归 TRACKING_LIMIT，不能归入尚无复验。只有一个成功时仍为 STATIC_ONLY，副结果必须写明首次 C 通过。其他分支的可复核失败不能被无关缺测降级。无真实 P/N3 时 S3 增量继续记 NA。

**最低交付**

- manifest.json、budget.jsonl、gate_map.csv、gate_diff.md、route.json、historical_overlap.csv、reference_chain.jsonl、stop_trace.csv、trials.csv、paired_effects.csv、e002_handoff.csv、design_ledger.csv、复现命令、中文报告、decision_card.md。表格包含试次、代次、构建、时间、状态、原证据、失败或跳过原因，未发生的物理量填 NA。已有 Studio 仅在运行结束后只读对比 N/I 或 H/C，不把隔离记录渲染成原生运动。
- 按本机 AGENTS 执行 `uv sync --locked`、`uv run ruff check .`、`uv run ruff format --check .`、`uv run pytest -q`、相关 mock、无显示基础自检、E001 与回放、E002 原回归。先核实套件无额外原生启动或硬件路径，相关节点归入对应预算。保留失败、跳过和原始返回码。软件修复保存修订前后版本，不以更换构建补跑原生槽。
- 用检查器 `--list` 输出的 scope、case_id、arm 作为固定台账键。CSV 表头为 `scope,case_id,arm,status,started,evidence,reason`。started 是 0/1，表示本单元是否实际开始，原生对应实际占槽。状态 OBSERVED、FAILED、INTERRUPTED 对应 1，BLOCKED、NOT_RUN 对应 0。启动或占槽后发前拒绝填 OBSERVED 并在 trials 标 REJECTED。开始项必须附证据，非 OBSERVED 项必须说明原因。原始多次软件诊断另表。运行 `python3 "$check" --ledger "$out/design_ledger.csv"`，out 为核实的本批目录。检查器不授予许可或自动判成功。
- SCORE 与 Z 永远执行。分阶段本地提交本方实现、小型确定性测试及脱敏摘要，更新本机 CURRENT_STATUS、ROADMAP 和必要的 NEXT。保护旧树、原安装和封存数据。禁止提交原始日志、生成物、凭据、私有路径、权重或第三方源码，禁止自动推送。核对版本摘要、退出和锁释放。
- 最终答复先列主判决、各组实启与写入数、绝对跟踪、配对改善与恶化、首次阻塞和保护事件，再列应用完整 SHA、代码与证据位置、回归、ALT、未决项和唯一下一步。研究失败也要完整交付。
