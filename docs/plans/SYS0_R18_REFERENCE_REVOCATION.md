# SYS0-R18 ｜ 参考撤销与下一技能准入

**本机 Codex 长程任务书 · 2026-12-23 · 只发布计划**

[研究判断与新探针](../research/SYS0_R18_R17B_REVIEW.md) · [实验协议](../protocols/SYS0_R18_VALIDATION.md) · [任务依赖](SYS0_R18_QUEUE.json) · [隔离判别用例](SYS0_R18_CASES.json)

## 研究目标

给同一个脚本 Agent 两次明确的技能请求。第一次请求在活动或在途时被取消。旧包迟到，系统要能明确回答旧技能还可能在哪一层生效、现在允许做什么。随后用有效的新请求证明系统没有永久锁死。用原接收器与冻结 MPC 复现负例，并把候选能证明的最远一层写清。同步准备下一次有价值的原生空载实验。

本批默认原生整机启动 **0**，不继承 R16、R17 或 R17B 的名额与权限。允许在执行器不可达的独立环境做软件、节点、冻结求解器和历史回放实验。若另有明确适用于 R18 新监督器的站立授权，按协议的 G 附件执行，最多两个冷启动。无额外授权时自动完成其余工作并封存。不得将任务书、测试通过、旧 G2 回放或用户要求发布任务视作原生授权。

## 先读远端任务，再从本地实现建树

计划分支继承公开 R16 计划树。应用从本地 `research/sys0-r17b-reference-handoff` 的 `dea773b` 开始。两个提交分别记全长，不合并、不切换原树、不从远端应用代码起步。先确认当前仓库、origin 身份、AGENTS.md、NEXT.md（若有）、状态、启动说明、路线图、适用协议及本机授权。保护已有未提交工作，输出中去掉个人路径和凭据。

在 WSL 本地项目仓库中使用交办消息给出的完整 `PLAN_SHA`。以下只取得计划与核验基线。

```bash
set -eu
git status --short --branch
git worktree list
: "${PLAN_SHA:?supply the assigned 40-character R18 commit}"
test "${#PLAN_SHA}" -eq 40
git fetch --no-tags origin refs/heads/plan/sys0-r18-reference-revocation
test "$(git rev-parse --verify "$PLAN_SHA^{commit}")" = "$PLAN_SHA"
git merge-base --is-ancestor "$PLAN_SHA" FETCH_HEAD
for p in docs/plans/SYS0_R18_REFERENCE_REVOCATION.md docs/research/SYS0_R18_R17B_REVIEW.md docs/protocols/SYS0_R18_VALIDATION.md docs/plans/SYS0_R18_QUEUE.json docs/plans/SYS0_R18_CASES.json
do
    git show "$PLAN_SHA:$p"
done
base=$(git rev-parse --verify 'dea773b^{commit}')
git merge-base --is-ancestor "$base" refs/heads/research/sys0-r17b-reference-handoff
git show -s --format=fuller "$base"
git rev-parse refs/heads/research/sys0-r17b-reference-handoff
```

若源分支前移，先只读比较增量，保留更新的事实与限制，不能重复已执行试次。基线不唯一、关联缺失或存在未决动作时关闭受影响的执行路径，继续独立的只读分析。已存在 R18 时核实其计划、血缘、工作树及账本，按已封存检查点续作。禁止覆盖、重置或重复建树。确认无已有 R18 后在同一 shell 执行一次。

```bash
: "${base:?verify the local R17B commit first}"
dest="$HOME/projects/rua-sys0-r18"
test ! -e "$dest"
git worktree add -b research/sys0-r18-reference-revocation "$dest" "$base"
cd "$dest"
test "$(git rev-parse HEAD)" = "$base"
git status --short --branch
```

用 `git show` 读取同一计划提交中的五份文件，逐份记录 blob SHA。执行协议与本地适用保护有冲突时保留保护并分列依据。只提交本方代码、小型原创建模用例、协议与审核过的摘要。原始证据存本机新的 `outputs/SYS0-R18/<campaign_id>/`。不上传源码包、日志、原始数据、运行脚本或生成物。不推送本地研究提交。

## 按证据推进的任务

| 阶段 | 要交付的工作 | 停止或切换条件 |
|---|---|---|
| A0 核对 | 找回 R17B 报告、清单、handoff_events、window_timing、physics、troubleshooting 和 G2 快照。确认安装路径、摘要、配置、控制图、权限和停止状态。提取旧 14D 的最短因果序列 | 只核查会影响本轮的差异。历史缺测要留空，不用已知结果伪造输入 |
| A1 隔离 | 验证无控制桥、无执行器、无整机与外部转发的专用测试图。记录隔离检查、节点、端点、QoS、原参数和进程退出 | 不可证明隔离则只做纯软件及离线取证。禁止向原生图注入 |
| R0 对照 | 核对原版 A。在安装版复现迟到 JSON，并补测空 start 及跨代状态。保存新请求正常通过的正对照 | A 未命中先检查输入和证据范围，不宣称修复。能做的 B、F、D 和 H 继续 |
| R1 实现 | 先写失败测试，再实现本方请求账本、来源校验、撤销确认、最终发布复核和证据返回。用一个有实际执行能力的隔离候选 B 完成请求生命周期 | 无合法原所有者扩展点，做隔离原型并交最小接口差异。禁止把原型标成安装版修复 |
| R2 对照 | 先对 X01、X02、X03、P01、P02 做 A/B，再扩展其余可判别项。分别记录回调、实际发布和真实 MPC 策略目标 | 一处反例足以否决对应承诺。保留其他独立正负对照。缺求解器时保留接收端成绩 |
| F 反馈 | 复用 G2 原始输入检查预览计算中反馈持续更新，以及过期结果、断流、超时和撤销并发。完成提交时复核与独立停止测试 | 不为缩短首包再做调度扫参。缺原生资格时继续隔离验证 |
| H 后继 | 同一事件流喂给旧影子判断和新 Harness。脚本 Agent 演示请求、取消、查询、拒绝旧代、显式新请求、结构化返回 | 必须报告错放、漏放、未知及覆盖。无物理运行时只计协议层决策 |
| D 运动准备 | 只读核实 DIRECT、INIT、实际采用证据、停止净空和资格依赖。冻结一个最有判别力的后续原生试验或指出最小缺失事实 | 不重复静差普查。无合法写口也要交付可运行的判定和最小反例 |
| G 站立附件 | 仅凭独立站立授权与全部相应条件进入。新参考模块零输出，走原图的单次冷启动站立 | 缺授权直接记未运行。不能阻塞其余任务，也不等待回复 |
| Z 封存 | 核验结果、回归、只读回放、中文报告、下一项决策、本地提交和清理 | 任一分支阻塞仍应执行。遗留不明请求只允许查询和适用停止 |

A0 后 R1、F、D 独立推进，R0 先取得最小负例再冻结 B。H 先用固定用例，随后自动重放全部可用真实隔离记录。正式隔离 A/B 使用相同初态、时钟、输入、候选外配置和观察合同。每条路径首个可归因的本方缺陷允许一次集中修复和定向复验，原失败保留。若证据充分，停止重复同一构建。研究预算优先给可执行候选和成对验证，其次给回归、决策和报告。不得在报告或 Studio 上另起长期开发。

## 交付要求

- 运行本机 `uv sync --locked`、`uv run ruff check .`、`uv run ruff format --check .`、`uv run pytest -q` 和受影响的测试。按本机入口复跑无显示 MuJoCo 自检、E001 及回放、E002。与 R17B 已报 501 项等分开列出实际通过、失败、跳过和未运行。仅对新工作树做修改，检查冻结文件与加载库前后身份。
- 本地保留 baseline.json、owner_map.csv、cases.csv、handoff_events.jsonl、feedback.csv、decisions.csv、route_gates.csv、trials.csv、physics.csv、manifest 与复现命令。记录各表证据指针、版本、缺测及退出。复用 Studio 在原生退出后只读展示旧 A 与候选 B 的关键帧。旧 G2 只能作标明来源的历史回放，不把隔离事件画成新运动。
- 分阶段本地提交失败用例、候选、验证与结论。更新本地状态、必要的路线图及 NEXT.md。报告完整应用 SHA、计划 SHA、新分支、提交、未提交状态、实验分母和证据位置。清理本轮自己的进程与锁，保留证据，不触碰其他工作树或自动恢复请求。

**报告首页回答五个问题**

1. 原版在哪种顺序下让旧意图复活，候选在哪一层阻断，有没有遗漏出口？
2. 新鲜请求是否确实被接受、绑定并由冻结求解器携带？哪些能力只存在于测试原型？
3. 相同记录上，错误后继放行是否减少，损失多少合格机会？
4. 独立主管实际验证到哪一层，有几次新的原生启动、写入及运动？无实测填 NA。
5. 指向下一个获准动作，或给出能改变决策的最小接口、证据或授权。不得把“继续等待更快首包”作为下一轮默认任务。
