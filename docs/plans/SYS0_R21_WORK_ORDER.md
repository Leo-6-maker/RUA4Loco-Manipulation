# SYS0-R21｜提前生效的双路保护与单点 I7 交接

2026-12-24 · 本机 Codex 长程任务书 · 计划发布不启动实验。收到本机执行指令后自主完成 BASE 至 Z。R20 旧槽已封存。R21 尚无原生结果。

[深度审核](../research/SYS0_R21_R20_AUDIT.md) · [实验协议](../protocols/SYS0_R21_EARLY_GUARD.md) · [矩阵](SYS0_R21_MATRIX.json) · [队列](SYS0_R21_QUEUE.json) · [核账器](check_r21_plan.py) · [只读快照探针](probe_r21_goal.py) · [配对评分](score_r21_pair.py)

**目标**　先获得一次有真实保护、合格几何、有效独占许可、可信 reset、可辨求解变化及正停止余量的 I7 交付。条件成立就做同版 N/I 对照，比较原 reset 锚和安装目标下的物理偏差。静态和原运动条件均成立时，在本批预算内继续原 H/C。若阻塞，交付最早缺证或最小冲突及可运行的验证实现。不得以重复历史复算或写另一份计划结束。

**权限**　沿用用户已扩大的仿真研究范围。本机明确交办本任务书后，以此新批为限，纯软件、历史回放、隔离图及独立无硬件的空载原生 Go2-X5 MuJoCo。最多 6 次静态加 4 次条件式运动对照的独立冷启动，非零任务最多两次；上限不是启动指标。保护、看门狗、原评分和现场独立有效约束保留。禁止改冻结控制器、模型、时钟、保护、原安装目录或原 launch，禁止另起控制写者、原生故障注入、同图再启用、旧包重发、硬件、带物、主动底座运动、在线 I14、训练、外部推理与应用推送。原生运行串行，隔离图先退出，关闭在线可视化。

## BASE｜核对两条血缘

从现有 WSL 应用仓库开始。先确认 origin 为 Leo-6-maker/RUA4Loco-Manipulation，隐藏凭据。读 AGENTS、NEXT（如有）、当前任务、工作树和未决账本。本机应用基线必须是 R20 实际封存对象。公开计划树只读导出，不导入公开应用代码，不合并、不重置。以下命令由交办消息传入精确 PLAN_SHA，在同一 bash 子 shell 执行。无网络时仅可用本机已验证的同一对象与跟踪引用。

```bash
set -euo pipefail
: "${PLAN_SHA:?Supply the R21 planning commit}"
[[ "$PLAN_SHA" =~ ^[a-f0-9]{40}$ ]]
git status --short --branch
git worktree list
ref=plan/sys0-r21-early-guard-i7
git fetch --no-tags origin "refs/heads/$ref"
test "$(git rev-parse --verify "$PLAN_SHA^{commit}")" = "$PLAN_SHA"
git merge-base --is-ancestor "$PLAN_SHA" FETCH_HEAD
test "$(git rev-parse "$PLAN_SHA^")" = 675b67cc2042d7263757c2f1e943b47bfa0895ac
plan_dir=$(mktemp -d)
git archive "$PLAN_SHA" AGENTS.md README.md ROADMAP.md docs configs/experiments/E003.json | tar -x -C "$plan_dir"
check="$plan_dir/docs/plans/check_r21_plan.py"
python3 "$check"
python3 "$check" --list > "$plan_dir/design.jsonl"
base=7deccf4beadc3e23118ca00c4075d72f8699633b
test "$(git rev-parse --verify "$base^{commit}")" = "$base"
git merge-base --is-ancestor "$base" refs/heads/research/sys0-r20-static-handoff
git merge-base --is-ancestor f657486019023a547e2eaa52ef66e1947d4c7457 "$base"
git show -s --format=fuller "$base"
git branch --list 'research/sys0-r*'
```

读导出目录的 AGENTS、README、ROADMAP、CURRENT_STATUS、ARCHITECTURE、START_HERE 和新队列 files 所列文件。以本任务书和协议管理新批范围，旧批开工命令及槽位不复用。若 R20 分支前移，记录差异，仍以固定 base 建树。首次且分支与目录未占用时执行下段。若已存在，先核查血缘、归属、已用预算与未决操作再恢复，禁止重复启动或销毁原树。身份未验证时只做可确认的外部只读工作。

```bash
branch=research/sys0-r21-early-guard-i7
dest="$HOME/projects/rua-sys0-r21-early-guard"
test ! -e "$dest"
if git show-ref --verify --quiet "refs/heads/$branch"; then exit 1; fi
git worktree add -b "$branch" "$dest" "$base"
cd "$dest"
test "$(git rev-parse HEAD)" = "$base"
```

生成独立 campaign_id。将 out 设为已核实的本机 outputs/SYS0-R21/<campaign_id>/ 绝对路径或等价本地专用目录。冻结计划快照、应用、工作区、依赖、实际进程加载文件与配置摘要。原始材料只读。检查点和预算按槽持久化，进程启动前占槽，中断和未发参考的已启动槽仍占用，未决写入只查询和适用停止。

## 第一步｜AUDIT、GUARD、CLEAR

三条线不互相阻塞。任务队列 requires 是硬能力依赖，after_terminal 仅等处置完成，阻塞或未运行时也应结清。保护和独立清理优先于实验。

1. **AUDIT**　核实本机 SYS0-R20 中 SYS0_R20.md、decision_card、manifest、design_ledger、physics、e002_handoff 及原始事件。核对 710 项、376 个来源指针的实际覆盖、重复摘要和版本。按 12+10+60 重新对账，不把 73 实测称为 73 个合格。复核 E002 的旧请求执行边界、真实位移、合法请求、耗时与终点。可只重算，不重复全部 E002-Handoff。至少独立抽取原生 N1 的实际 reset、禁用态发送、B、预检和 HOLD，核对[审核记录](../research/SYS0_R21_R20_AUDIT.md)各项。缺 Windows 副本则走 WSL 原档。
2. **GUARD**　找出首次 enabled 到保护真正可用期间每个等待点的调用栈和时钟，先写能失败的测试。将监督初始化与业务预览分离，尽早启动独立只读反馈及原停止通道。实现明确的预热、双路就绪、同代有效、故障锁存和终止条件。核心不导入 ROS、XR 或 MuJoCo。真实保护必须在拟申请目标之前就能阻止提交和调用既有停机路径。不得只把日志时间改早。
3. **CLEAR**　提前开展几何与停止核查，分别给 N 和 I7 的适用性。优先从实际 MJCF、几何和关节界、既有停机流程与记录构建可复算的最小余量表。列最紧几何对、相对运动界、时钟和误差余量、扫掠覆盖。缺上界时指出是缺哪一项量、需要哪个实际接口。不得把“没有发生碰撞”填成余量证明。旧 N1 没有动作干预，不能借其停止曲线替代 I7 新风险。

## 第二步｜LAB、LOCK

- 在应用树中复用 R18 XC、XD、R19 准入与 R20 原始适配器。先无写预览，再无执行器图。对 QOS、共享内存、桥接、原生或硬件端点、其他目标写者和退出能力做零输出核查。未证实隔离时只做纯软件。许可绑定 boot、mode、owner、request、一次性用途、有效区间、快照版本和授权范围。撤销先于交付则零发送，已交付则独立追踪在途。
- 重放 R20 开发前缀及所有可用同版历史。按两个时间轴分别回放当时真实监督与候选提前监督。给出新增可证重叠时长、机会数及最先失败条件。原来 1556 ms 前没有保护，历史结果不能被回写为受保护样本。不要用 100 ms 看门狗阈值当作交接等待预算。
- 核对本机源、安装件、运行件及模式。仅当文件与快照摘要匹配时，可用 `python3 -I -B "$plan_dir/docs/plans/probe_r21_goal.py" "$node_file" "$pose_file"` 复现方法级探针。两个变量指向已核实的 ee_trajectory_node.py 和 ee_trajectory.py。摘要不同应记录差异，按实装独立重建夹具，不能改校验值绕过检查。该探针不具备任何运行资格。
- 在真实隔离接收器与冻结 MPC 上逐项运行 L01–L08，先 L01、L02、L03、L05。保持相同初始状态，记录求解器输入或策略改变的数值和可区分依据。分别验证首次和自动刷新。无执行器消费时止于求解层。来源字段、末次校验或撤销接口缺失时实现本方离线原型和最小接口差异。不得用原型结果宣称已保护原生版。
- **锁定研究设计。** 输出 route.json。冻结触发条件、时钟及对齐误差、可辨噪声依据、场景、唯一写者、终止和预算、观察区间、评分、反事实及对照顺序。S2/S3 继续影子判断，不需要先有真实 N3。N_READY 只需要原生自然站立、提前保护及适用退出边界；I_READY 另需协议规定的所有者与停止证据。缺失其中一条时结清状态，另一条仍可执行。

## 第三步｜STATIC、TRANSFER

按[协议 §4](../protocols/SYS0_R21_EARLY_GUARD.md)进行。N1 是新的提前监督控制组，计算同一 I7 候选并记录拟交付时刻，全程不发新任务参考。若 N1 满足对应验证且具备原生 I_READY，直接进入 I1，无需反复询问是否开展新阶段。此前批准的实验范围不允许真实设备或取消原保护。

只允许原所有者的单点静态接口。I1 必须在实际机会重新检查，不回放 N1 的时刻或坐标。没有合法机会则记 MISSED，未发；接收、暂存、再次发布、求解、实际应用和物理作用逐层记录。I1 没有实际干预时停用后续重复配对，保留其他独立结果。若可辨变化已经发生但未改善偏差，仍应按协议完成可比静态对照。若全部条件成立，在同批次内继续 H/C，按已冻结标准评分。没有新的同代权利不得自动重发。

## 第四步｜SCORE 与 Z

先复算每次实测 TCP 与安装座分量、HOLD 前后物理时间线，再按块输出 N/I 的三种 RMS、两种差值、估计误差、入口余量和完整 H/C 预检。辅助计算命令为 `python3 "$plan_dir/docs/plans/score_r21_pair.py" "$pair_json"`。输入格式见协议。未接通、未知、已发未决等不填零。条件式 H/C 另用原评分。按优先顺序只给一个主判决，分开报告是否形成静态交付、是否改善原目标、是否打开入口、是否达到运动资格：

1. **STOPPED**　共享保护、控制权、隔离或退出异常。核对首个异常。
2. **UNVERIFIED**　关键输入不可信，导致以下主结论无法核实。无关支线缺测单列。
3. **GUARD_GAP / CLEARANCE_GAP / OWNER_GAP**　选择最先且足以阻断 I7 的一项，其他阻塞并列记录。缺净空证据与证实净空不足分开。给出最小能改变判决的事实。
4. **NO_DELIVERY**　具备试验范围但实际交付点无机会、未发或未能合法安装。标明首次失效及最小冲突。已发送但结果不明按 UNVERIFIED。
5. **EQUIVALENT**　只出现等价处理，没有可辨的有效求解变化。不得称为控制器对干预无响应。
6. **REPEATED_C / C_FAILED**　原运动实测优先。两次满足 C 且对照归因成立才为 REPEATED_C；有可证原评分失败则 C_FAILED。只有一次通过则按下一项并注明。
7. **ENTRY_OPEN**　已验证新的合格静态入口，但重复运动资格不完整。列复现次数和未完成项。
8. **STATIC_ONLY**　有效处理且可核实，但没有合格入口。副结论区分原锚物理误差改善、仅换目标得分变化、两者皆有、无改善、证据不足。若仅 7D 目标有效但底座贡献仍大，下一步只推荐一个可辨的新干预或更成熟技能后端，禁止相同条件刷次数。

**输出。** manifest.json、budget.jsonl、audit.csv、guard_timeline.csv、opportunities.csv、clearance.csv、goal_lineage.jsonl、route.json、native_trials.csv、pair_metrics.csv、stop_trace.csv、design_ledger.csv、中文研究报告、复现命令和 decision_card.md。每条记录关联构建、独立启动、代次、意图、时钟、原始证据、活动层、失败原因和缺项。额外诊断和修复版本单列。历史与新数据不混用。允许退出后只读 Studio 回放。

核账器 --list 产生固定设计键。CSV 表头 `scope,case_id,arm,status,started,evidence,reason`，开始或占槽后用 OBSERVED、FAILED、INTERRUPTED 和 1，未开始用 BLOCKED、NOT_RUN 和 0。已开始必有证据，非 OBSERVED 必填原因。未发但已启动的原生试次必须占槽。运行 `python3 "$check" --ledger "$out/design_ledger.csv"`。通过只表示账面齐全。

按本机 AGENTS 执行 uv sync --locked、uv run ruff check .、uv run ruff format --check .、uv run pytest -q、相关 mock、无显示基础自检、E001 及回放、原 E002。核实套件不会额外启动控制图，跳过项单列。软件每条路径首次本方缺陷可集中修正并定向复验，版本变更保留旧结果；禁止用修版换原生补跑。收尾复核冻结依赖、原树、退出和锁。只在新应用树本地提交本方代码、小型确定性测试与脱敏摘要，更新 CURRENT_STATUS 和必要的 ROADMAP/NEXT。原始日志、外部源码、私有路径、权重与生成物不进 Git。即使阻塞也执行 SCORE/Z。最后给主判决、实际启动与写入数、原锚与新锚结果、最大可证层、完整 SHA、回归、未决项以及唯一下一步。
