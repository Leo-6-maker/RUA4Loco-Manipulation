# SYS0-R19｜本机 Codex 长程任务书

2026-12-24 · 计划分支 `plan/sys0-r19-whole-body-admission` · **尚未执行**。接到用户明确的本机执行指令后，从 A0 做到 Z。仅阅读计划或验证检查器不算完成研究。此次 GitHub 提交本身不启动任务。

[决策书](../research/SYS0_R19_DECISION.md) · [验收协议](../protocols/SYS0_R19_ADMISSION.md) · [矩阵](SYS0_R19_MATRIX.json) · [任务队列](SYS0_R19_QUEUE.json) · [设计检查器](check_r19_plan.py)

## 目标与边界

唯一主问题是，在新授权、XC 撤销和相应在途证据成立的同一机会中，**S3 能否纠正 S2 对完整轨迹合格、全身状态不合格的误放，同时保留一个真实合格的静态后继？** 优先交付一对可追溯的 P、N3 证据或确认缺哪一个。若入口确定为空，提供足以排除交集的最小条件与时序。若无增益，保留简单判据和所有原生保护。

**本轮限额**　原生整机 MuJoCo 启动 0，原生参考写入 0，真机 0。仅做本方软件、既有证据只读回放、无执行器夹具和通过 ISO 的隔离联调。禁止触发原生站立或模式切换、借用旧槽位、厂商驱动、训练、外部模型、控制线程插桩、改安装包、修改 MPC/WBC/RL/PD、保护、阈值、时钟、模型、原生 launch 或引入新控制写者。禁用远程应用推送。旧版计划与本机摘要供取证，绝不执行旧队列。遵守本机实际授权和更严格的适用约束。R20 及任何原生工作另议。

## A0　确认两条 Git 血缘

先在 WSL 的现有应用仓库核对 origin 为 Leo-6-maker/RUA4Loco-Manipulation，脱敏记录。读本机 AGENTS、NEXT（若有）、所有适用指引和未决任务状态。计划 SHA 从交办消息取完整 40 位值，不能用分支名代替。下列 bash 仅在已确认的仓库、同一子 shell 中使用。失败时查明原因，保留原树。网络不可用时仅在本机已有相同对象与可核实的跟踪分支时改为离线核对。

```bash
set -euo pipefail
: "${PLAN_SHA:?Set the pinned R19 planning SHA}"
[[ "$PLAN_SHA" =~ ^[a-f0-9]{40}$ ]]
git status --short --branch
git worktree list
ref=plan/sys0-r19-whole-body-admission
git fetch --no-tags origin "refs/heads/$ref"
test "$(git rev-parse --verify "$PLAN_SHA^{commit}")" = "$PLAN_SHA"
git merge-base --is-ancestor "$PLAN_SHA" FETCH_HEAD
test "$(git rev-parse "$PLAN_SHA^")" = 3f8caa848de17f13f7c2b9b6e3793b959abf2e62
plan_dir=$(mktemp -d)
git archive "$PLAN_SHA" AGENTS.md README.md ROADMAP.md docs | tar -x -C "$plan_dir"
check="$plan_dir/docs/plans/check_r19_plan.py"
python3 "$check"
python3 "$check" --list > "$plan_dir/design.jsonl"
base=82427b22d5b163bd615b8e268373eb3a2ddbac8a
test "$(git rev-parse --verify "$base^{commit}")" = "$base"
git merge-base --is-ancestor "$base" refs/heads/research/sys0-r18-xr-skill-handoffs
git merge-base --is-ancestor dea773b673f45ce1a70d07b9a73e8e557648120c "$base"
git show -s --format=fuller "$base"
git branch --list 'research/sys0-r1*'
```

1. 读导出的 AGENTS、CURRENT_STATUS、START_HERE、ROADMAP、ARCHITECTURE 及队列 files 所列文件。核对本机原始 gate_map、保护比较符、版本、配置和生效指引。本轮执行以本任务书和新版协议为准。冲突不扩大权限。只暂停冲突范围。
2. 应用从上述本地 base 建树。若原分支已前移，报告相关差异，仍以指定对象为基线。不得从公开计划导入应用、合并、覆盖、清缓存或重置旧树。首次执行仅在分支和目录都未占用时执行下段。已存在则核实血缘、版本、归属和 campaign 账本后续跑，不重复建树。无法核实则保留，只做确定可做的只读核查。
3. 本批独立输出到 `outputs/SYS0-R19/<campaign_id>/` 或本机指引要求的外部证据目录。记录完整计划、应用、上游及实际加载版本，保护原始封存目录。禁止提交生成文件。

```bash
branch=research/sys0-r19-whole-body-admission
dest="$HOME/projects/rua-sys0-r19-admission"
test ! -e "$dest"
if git show-ref --verify --quiet "refs/heads/$branch"; then exit 1; fi
git worktree add -b "$branch" "$dest" "$base"
cd "$dest"
test "$(git rev-parse HEAD)" = "$base"
```

## 执行顺序与交付

队列中 requires 要求前置能力已证实，after_terminal 等待结束或明确处置，允许 BLOCKED / NOT_RUN / FAILED / INTERRUPTED。先 AUDIT、TIME，再开展 CORE、LINEAGE 和两个分支的验证。各线只共享已核验输入。若某数据集缺失，单独标记，仍处理其他有来源的样本和纯软件工作。任何依赖被阻塞都要结清其后继状态。SCORE 和 Z 始终收尾，身份未核实则仅在外部保留诊断，不能修改应用。

### AUDIT　先冻结数据与评分方法

- 本机定位 SYS0-R18-XR 中的 SYS0_R18_XR.md、REPRODUCE.md、decision_card.md、matrix.csv、bridge.csv、counterexample.csv、manifest 及 WSL 原始事件。核对摘要、来源、采集时间、实际加载库、构建、修订和原始指针。Windows 精选与 WSL 原档去重，不能用复制件扩充样本。
- 对账 71 个原变体、64 个托管单元、20 个隔离单元、276 与 228 个目标核对的选择规则。首版 XD 的 40+8 修订复测分列，成对替换时保存原行及理由。追查两项未知及一项 marker 不可达，501 与 472 的测试差异按节点和选择集核对。保留 RTC 间歇失败记录，查实际调用路径。上述数字仅为本机摘要中的待核对项，不作为强制通过值。
- 先登记样本全集、范围、决策触发、标签来源、窗口约束、版本、截止时间及开发/验证划分。保留所有候选、未知和排除原因。锁定后才计算组别分数。对已看过的数据标探索性。J2 漏放逐项核对当时可见信息。原始索引有缺口时不得凑数。

### TIME　第一项有判别力的产出

逐个核实所报 15 个 DIRECT 前缀。先交一张含 B、写权、首次可提交、末次几何合格、首次失败、最迟允许决定、失效原因及不确定性区间的表。并列 INIT 反事实和原生资格，B 前无权限时禁用 INIT。按[协议 §2](../protocols/SYS0_R19_ADMISSION.md)输出可证与可能时间集合。即使交集为空也完成后续独立审计和软件测试，取消相同条件重试。G1/G2、同值 reset 和 J2 只按可比合同使用。

### CORE / HIST　开发并比较准入判断器

1. 搜索 R18 现有意图账本、监督、预览终检、标签、评分和回放接口，先列“复用 / 扩展 / 缺失”及对应测试。保留 XR Worker、IPC、Gateway、RAP、submit_skill 和 XC。RUA 核心只消费标准化观测，保持不导入 ROS、MuJoCo、XR 或模型依赖。
2. 先实现会失败的测试，再实现前缀提取、三值条件、区间交集、S0–S3 的只读输出、独立评分及配对汇总。给出本机实际模块、入口与离线复现命令。先做 P01/N04、U01、F02 的最小闭环，再覆盖矩阵全部行。缺适用合同的夹具标明原因，不捏造物理阈值。
3. 对 M07/M11 置换名称顺序并屏蔽 ID 提示，再只变授权历史。对 M09/M10 置换回执的存在、顺序和冲突状态，验证恢复。用两个“现在相同、未来不同”的前缀做泄漏测试。保留所有失败与修复版本。
4. HIST 在冻结的全量历史机会运行四组影子判决，分开主对照和条件分析。每个改变结论的样本都报告所用观测、首处分叉、对照状态及单项移除结果。设计行不等于历史样本。交付一对最短 P/N3 证据链或未取得的明确原因。

### LINEAGE / ISO / BRIDGE　核实 X11 边界

- 核对实际源码、安装端和运行库的差异。核查 [OCS2 上游回调](https://github.com/leggedrobotics/ocs2/blob/26386754b8bf31ab78b503971d0cbf4fdbcd7cb4/ocs2_mpc/include/ocs2_mpc/MrtObserver.h#L38-L83)、缓冲切换、两处 updatePolicy、最终 evaluate、命令和消费回执是否可见。只能旁读已有证据或使用独立测试夹具，不在原生进程新增探针。无接口时列出最少事件及其所属进程。
- 仅 ISO 核实专用图无执行器、无原生或硬件桥、无外部 DDS、无共享端点、无其他写者，且启动停止和退出可验证后，才进入 BRIDGE。域号单独不足。先零输出核查。身份变化、保护触发、超时或不明进程立刻按既有保护退出，停止相关后续测试。只清理本批拥有的进程和锁。不得在原生图回放故障。
- 复用 R18 固定 XR 版本及隔离配置。按[协议 §4](../protocols/SYS0_R19_ADMISSION.md)执行 B01–B04。无选择器时不声称 M10 实选已验证。没有完整链路，记录最深层与首个缺口，单独保留分层实验。不得将两个半链拼成成功。

### SCORE / Z　给出互斥判决并封存

- 正式比较按每个冻结版本、每个登记单元一次，严格记录顺序。每条路径首个可定位的本方缺陷可集中修复一次，版本变更重跑受影响的匹配组，旧结果保留。中断先查账本，未知写入不重发。不得靠反复采样选最好结果。运行前填写预算、实际截止条件、时钟和子进程退出策略。无合法运行期限的活动测试不启动。历史数据与软件测试继续。
- 在新应用树依本机 AGENTS 完成 `uv sync --locked`、`uv run ruff check .`、`uv run ruff format --check .`、`uv run pytest -q`，核查适用 mock、E001 与回放、无显示自检、E002 的入口只运行允许的非原生场景。XR 依赖独立。记录通过、跳过、失败、未运行、差异及构建。禁用会连接原生端的测试并单列原因。
- 交付协议要求的原始本地表、逐行证据、版本清单、复现命令、检查点、中文研究报告和唯一下一步决策卡。先运行 `python3 "$check" --ledger "$out/design_ledger.csv"`，其中 out 指向已核实的本批绝对输出目录。此检查只核对处置账目。即使失败，也应封存并报告差异。
- 更新本地 CURRENT_STATUS 和必要的 ROADMAP/NEXT。按阶段审查暂存差异并在新应用树本地提交代码、确定性小型夹具与脱敏摘要。原日志、外部代码、权重、凭据、生成物、私有绝对路径及启动器留在本机，不推送。复核冻结边界、原目录未改、退出和锁状态。
- 最终先给一行主判决。列完整 SHA、工作树状态、回归、设计处置与历史真实分母、共同窗口、P/N3、S2→S3 改善与恶化、策略可证层、J2 漏放及原生零次数。最后给出**一个**能改变结论的下一项实验、缺失接口及其权限，结束本轮。
