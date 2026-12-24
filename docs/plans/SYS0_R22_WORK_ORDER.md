# SYS0-R22｜从双时钟准入到可验证运动的长程自主任务书

2026-12-24 · 交给 WSL 本机 Codex · [验收与判决](../protocols/SYS0_R22_GATES.md) · [R21 审核](../research/SYS0_R22_R21_REVIEW.md) · [队列](SYS0_R22_QUEUE.json) · [矩阵](SYS0_R22_MATRIX.json) · [进度核账](r22_next.py) · [时钟探针](r22_clock.py)

## 执行指令

收到本机执行交办后，从 BASE 连续推进至 Z。**每道 gate 证据满足就直接执行下一项，无需停下询问。** 不在首个 PASS、首个障碍、完成分析或生成下一份计划时结束。需要开发的部分直接实现、验证和本地提交。若某门失败、未知或受限，关闭依赖它的动作，处理所有其他可行分支，最后核账封存。用户明确中止或现场保护始终优先。发布本计划不会自行启动进程。

第一目标是证明首次校时后可在不放松任一原保护的前提下完成受监督窗口，并在真实回拨上保持原拒绝。接着验证同一构建下 N 和真实 I7，最终在合格路线执行零增量与 +Z 10 mm 配对。即使整机不可用，也交付可复跑的时钟、所有者或几何证据及最小阻塞，不只给建议。

**本批范围**　沿用已扩大的纯仿真研究范围。原 R21 STOPPED 与所有未用槽永久封存。独立新批最多 6 次静态和 4 次条件式运动冷启动，非零 C 最多 2 次。限硬件不可达、空载、空场景的 Go2-X5 MuJoCo。可开发本方监督准入、只读记录、原唯一所有者边界适配、离线夹具和评分器。保持冻结 MPC、WBC、RL、原生保护与独立看门狗、原启动与已安装文件不变。无真机、接触、主动底座、抓取、I14 上线、改时钟、放宽阈值、同图再启用、强制重发、第二写者、原生故障注入、训练、外部推理或应用远程推送。真实运行只用本机已验证的既有入口，不按猜测构造启动命令。

## 1　一次性固定两个 Git 来源

在已有 WSL 应用仓库核实 origin 指向 Leo-6-maker/RUA4Loco-Manipulation，避免输出凭据。读本机 AGENTS、NEXT（如有）、工作树和活动账本。由交办消息给出 **R22 计划提交** PLAN_SHA。以下代码在同一个 Bash 子 shell 运行，不能将计划树作为应用基线。离线时只允许使用已验证的同一 Git 对象与可信跟踪引用，等价核对。首次导出用新临时目录。

```bash
set -euo pipefail
: "${PLAN_SHA:?Supply the full R22 planning commit}"
[[ "$PLAN_SHA" =~ ^[a-f0-9]{40}$ ]]
git status --short --branch
git worktree list
ref=plan/sys0-r22-clock-gated-handoff
git fetch --no-tags origin "refs/heads/$ref"
test "$(git rev-parse --verify "$PLAN_SHA^{commit}")" = "$PLAN_SHA"
git merge-base --is-ancestor "$PLAN_SHA" FETCH_HEAD
test "$(git rev-parse "$PLAN_SHA^")" = 13fc65eee13e27a7fec48d8110850548f9511e67
plan_dir=$(mktemp -d)
git archive "$PLAN_SHA" AGENTS.md README.md ROADMAP.md docs configs/experiments/E003.json | tar -x -C "$plan_dir"
check="$plan_dir/docs/plans/r22_next.py"
python3 -B "$check"
python3 -B "$plan_dir/docs/plans/test_r22_plan.py"
python3 -B "$check" --list > "$plan_dir/design.jsonl"
base=ec0061a9eaf1e61a0a213cb2bf240bab13927a29
build=0a797888d9563eaa8e708cf789733dadca9cb2a8
test "$(git rev-parse --verify "$base^{commit}")" = "$base"
git merge-base --is-ancestor "$base" refs/heads/research/sys0-r21-early-guard-i7
git merge-base --is-ancestor 7deccf4beadc3e23118ca00c4075d72f8699633b "$base"
git merge-base --is-ancestor "$build" "$base"
git diff --stat "$build" "$base"
git show -s --format=fuller "$base"
```

核查应用最终提交与实际运行构建差异，不将最终归档版本直接冒充实跑版本。核对公开 AGENTS、README、ROADMAP、CURRENT_STATUS、ARCHITECTURE、START_HERE 及 queue.files 全部 16 项。本批任务书与协议控制实验流程，旧任务书只作证据和原合同参考。若应用引用缺失，先按本机现有 worktree、refs、封存索引查找相同对象。不能换成 main 或从摘要重造应用。应用血缘未核清只做可独立核实的只读分析和受限封存。

**仅首次建树**。下面代码假设目录与分支都未占用。恢复时按原绝对目录、分支、固定基线和原 campaign 核账，直接复用，不执行建树段。保留其他工作树及其未提交状态，禁止 reset、clean、强制检出或合并计划树。

```bash
branch=research/sys0-r22-clock-gated-handoff
dest="$HOME/projects/rua-sys0-r22-clock"
test ! -e "$dest"
if git show-ref --verify --quiet "refs/heads/$branch"; then exit 1; fi
git worktree add -b "$branch" "$dest" "$base"
cd "$dest"
test "$(git rev-parse HEAD)" = "$base"
```

## 2　实现能恢复的任务循环

先查现有 R22 本机任务索引与活动锁。每个固定计划和本批只能有一个 campaign。不要以新建目录、换 boot 或换 campaign 重置额度。用本机持久研究目录独占建档，令 out 为绝对路径，campaign 为不含个人信息的唯一标识。保存 plan_dir 快照、PLAN_SHA、应用血缘、实际加载摘要、预算和进程索引。将计划副本与实验输出分离。先验证导出代码，再使用以下只读辅助命令。

```bash
: "${out:?Absolute campaign output directory}" "${campaign:?Campaign ID}"
ledger="$out/events.jsonl"
if [[ ! -e "$ledger" ]]; then
  (set -o noclobber; python3 -B "$check" --plan "$PLAN_SHA" --campaign "$campaign" --header > "$ledger")
fi
python3 -B "$check" --plan "$PLAN_SHA" --campaign "$campaign" --ledger "$ledger"
```

上段创建 HEADER 仅用于已确认无旧批的首次初始化。曾建档但账本缺失时从校验过的副本恢复，绝不新建空账。实现本机单写者事件追加工具，独占锁、原子占槽、写盘同步、读取回验，首次建档同步目录。中断时保留残行与原始只读副本，凭进程、发布和锁的证据核清才可恢复。单独演练 BEGIN 后断电、部分尾行、重复请求、外来计划、并发占槽、TRIP 后重入。测试用虚拟批次，绝不触及活动图。

- 每轮重新读取 events.jsonl 并运行核账器。`frontier` 每项给阶段、EVALUATE 或 CLOSE、原因。按队列顺序选可做项，等待同步期间可先做独立项。只允许一个未结 BEGIN。可提前采集同步信息或运行只读探针，不能并行启动多个实验图。`permission=false` 恒定，脚本仅校验依赖和历史记录，不连接控制栈。由本机 Codex 实际验证协议、实施和评分，不等脚本赋权。
- EVALUATE 表示可以检查该阶段。先核实证据并实施阶段所需开发、负测、正测和实测。计划未开工的阶段先记 BEGIN，原生要先通过本槽全部发前检查才占槽，**占槽持久化成功后才允许启动**。结束记 END。每个事件含 event、stage 与 evidence，evidence 指向可重算的本地相对证据索引，另存摘要、时钟域和顺序号。END 另填 status，已开始取 PASS、FAIL、UNKNOWN 或 INTERRUPTED。所有非 PASS 需 reason。原生 END 强制填布尔 shared_stop。无启动的依赖关闭用单条 END，取 BLOCKED 或 NOT_RUN，须有明确原因与证据。CLOSE 不运行。SCORE、Z 总要实际完成可做的部分。
- 触发共享保护时，原停止通路立即抢占，独立日志持久锁存。账本追加含 reason、evidence 的 TRIP，再给当前原生 END 标 shared_stop=true，严禁 PASS。其余未启原生全关闭。本批不能解锁。历史故障重放与隔离预期负例只作测试结果。进程崩溃且共享停止状态不明按最坏情况封闭，只查证，不再写入。未启动槽不能给其他动作挪用。
- `reconcile_only` 非空只核实当前未决操作。任何已占原生槽永不重启，未发或异常也计入上限。先查既有终态、必要时走原停止路径，不能通过重新调用推断上次结果。历史账本不一致或损坏先只读核查，无法恢复则整机关闭并在独立审计报告保留缺口。Z 完成后不再追加实验。
- 开发缺陷在 LOCK 前自主修复并定向复验，保留每版失败、根因与变更，按同一合同从头核实受影响阶段后再落最终 END。无法修复则如实结清。已落终态不可改。LOCK 后实现或阈值变更不能混入当前原生批次。离线改进另存，不补跑。无新信息的重复等待与重试应停止。

## 3　需要交付的实现和实验

以 [G0–G5 协议](../protocols/SYS0_R22_GATES.md) 为判据，逐一处置 22 个非整机设计项和 10 个原生槽。分阶段记录 26 个终态。只完成核账器测试不算完成研究。

| 阶段 | 本机必须执行的工作 | 出口 |
|---|---|---|
| BASE、AUDIT | 核对输入、复算 R21 关键链、独立对齐原评分和跨日志 HOLD | 公开摘要只作核验索引 |
| REPLAY、SYNC、ISO、WINDOW | 实现业务启动前的同步证据检查、同源双钟观测和失效撤权。复测原保护。完成两段等长隔离窗和失效测试 | 失败关整机，继续独立诊断 |
| OWNER、CLEAR、BENCH | 实装边界复核、扫掠界计算、旧准入与新准入对照。实际解决能在本方适配层修复的缺口 | OWNER 失败仍可核实 N，BENCH 独立 |
| LOCK、N1 | 固定设计与构建，首次自然保持零新增任务写入，实际监督、停止采集、影子末检和预览 | N1 通过立即复核 I_READY |
| I_READY、I1、I2 | 证据满足即装一次 I7，确认真实求解和应用，再做第二块处理 | 原锚是否改善留到独立评分 |
| N_MORE、N2、N3、I3 | 仅在仍有比较价值时完成对应块，关闭无信息重复 | 不把无处理当作零收益 |
| QUAL_N、QUAL_I | 分路线复算 B、F、W1、后继和运动停止范围 | 任一合格即进入该路线，双合格优先 N |
| H1、C1、C2、H2 | 零增量与原运动任务配对，按合同决定每一槽 | 不能重复寻找成功样本 |
| SCORE、Z | 包括未运行项、已有实测和残余未知，完整封存 | 所有路径均有最终交代 |

**实现位置**　先搜索本机 R21 真正的入口、原保护函数和测试，不臆造包名。核心层只处理不可变输入、证据版本、时钟域、判定和锁存。Linux、ROS、几何和原目标交付留在适配层。不能把保护串在 XR、Agent、网络、可视化、求解或文件 I/O 后面。复用 R18 XC/XD、R19 已证窗口与可能窗口、R20/21 原接收器和配对评分。若身份与安装件不符，重新取证。首次验证开发目标是测试先失败、修复后通过，并有同一真实历史反例继续被拒的记录。

**可直接用的只读工具**　`python3 -B "$plan_dir/docs/plans/r22_clock.py" --record "$out/clock_probe.jsonl" --seconds 15 --period-ms 10` 仅在新文件采集本机双钟括号，`--read` 可重算同格式。它不读取源帧、不检测首次同步、不授予许可，不能代替 WINDOW。`python3 -B "$plan_dir/docs/plans/score_r21_pair.py" "$pair_json"` 仅对已验证对齐的合法静态对使用。R21 方法级探针需原文件摘要匹配。不要修改探针摘要、原始证据或离线输入来取得通过。

## 4　核账、测试和提交

- 生成 design_ledger.csv，矩阵每个 id 一行。最少包含 id、stage、started、status、reason、evidence、build、boot、run、writes 和 shared_stop。子例、故障注入和重复包另表。核对 32 个键无重漏、10 槽使用与事件一致、非零 C ≤2、原管理器写入和新增任务分账。给跨资料关联表与每个未知最早缺失边界。
- 至少交付 events.jsonl、audit.csv、clock_contract.json、clock_checks.csv、sync_evidence.json、windows.csv、bench.csv、opportunities.csv、owner_lineage.jsonl、clearance.csv、lock.json、native_trials.csv、stop_trace.csv、pair_metrics.csv、route.json、design_ledger.csv、manifest.json、REPRODUCE.md、SYS0_R22.md、decision_card.md。未执行表保留表头与缺项说明，不能生成伪测量。保存原始失败、退出、重算脚本、必要版本和外部来源指针。生成离线 Review.html，按时钟域分轨显示跳变、双路源龄、保护、目标、实际应用、TCP 及停止证据终点。无物理帧的时段留白。
- 按本机 AGENTS 核实依赖后执行 `uv sync --locked`、`uv run ruff check .`、`uv run ruff format --check .`、`uv run pytest -q` 及受影响的 mock、无显示自检、E001 与回放各 90、原 E002 10。先审查测试不会隐式额外开整机或连接硬件。R21 的 510+7 与补齐输入后的 550 为历史不同口径，列出本轮实际选集和跳过原因。增加应用层故障重放、当前启动资格失效、单点续发撤销、扫掠界保守性、未来信息隔离和崩溃恢复测试。独立从原始事件复算关键结果，复核清单哈希与外部来源。manifest 不自引用，终态账本和封存摘要用独立收据绑定，避免循环哈希。
- 原生退出后核实所有进程、写者、锁、控制器与原树。仅在新应用树本地提交本方代码、小型测试和脱敏摘要。更新 CURRENT_STATUS 及必要的 ROADMAP、NEXT。未通过的资格和失败必须保留。原始日志、绝对私有路径、第三方代码、安装件和生成大文件不进 Git。输出本机可打开的精选目录与原档路径。无自动应用推送。
- 最终回复先给唯一主判决、最高实证层、实际预算与写入，再回答首次同步、回拨保护、两段窗口、I7 实际处理、原锚和换标、是否得到重复入口与 H/C 可归因结果。附应用 SHA、实际构建、回归、哈希复查、未决风险和唯一有判别力的下一实验。不得将计划核账通过写成 R22 实测通过。
