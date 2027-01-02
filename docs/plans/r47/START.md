# 启动与交接｜两人各用一棵工作树

[总任务](README.md) · [agy](AGY.md) · [Codex](CODEX.md) · [实验设计](STUDY.md)

从原机已有仓库执行。先读 origin/main 的 AGENTS.md、NEXT.md 和现有 STOP，旧任务的运行窗口均不继承。此计划以 `origin/review/r47-joint` 为共同起点。首次启动记录完整 PLAN SHA，两人必须一致，整个周期固定。若已有同名任务分支或目录，先核对 git worktree list 与远端历史，复用正确的独立工作树，不重建、不重置、不强推。

```bash
git fetch origin
git worktree list
PLAN=$(git rev-parse origin/review/r47-joint)
echo "$PLAN"
git show "$PLAN:docs/plans/r47/README.md"
git show "$PLAN:docs/plans/r47/STUDY.md"
```

### agy 首次创建

```bash
git worktree add -b research/r47-agy-skills ../rua-r47-agy "$PLAN"
cd ../rua-r47-agy
python3 -S -B -m unittest discover -s tests -p test_r47_contract.py -v
```

### Codex 首次创建

```bash
git worktree add -b research/r47-codex-planner ../rua-r47-codex "$PLAN"
git worktree add -b integration/r47-joint ../rua-r47-integration "$PLAN"
cd ../rua-r47-codex
python3 -S -B -m unittest discover -s tests -p test_r47_contract.py -v
```

### 如何联调

- 双方在自己的研究分支提交，文件限各自目录。禁止共改接口、控制器和共享根目录。若共同接口确有缺项，先用本地适配转换。确需改公共字段时由 Codex 在联合分支新增向后兼容的小版本并通知另一方，不直接改对方代码。
- 先提交可导入的最小实现和合成测试，后续补真实只读适配。双方用 GitHub 分支上最新可用的提交互相发现，不依赖自动唤醒。推送后注明 PLAN、研究 SHA、入口命令、已有证据和已知缺口。看不到另一方提交时继续使用样例，不做额外研究轮次。
- Codex 在联合工作树 fetch 两个研究分支，核实两者均从同一个 PLAN 派生，仅含各自责任区。按 SHA 正常合入 A 与 C，在联合目录完成绑定。不得把一名 agent 的分支合入另一人的开发分支。以最新集成提交 E 为准，纯报告回执另行记录。
- 专项测试在各自工作树执行。联合版本统一运行 `uv sync --locked`、`uv run --locked ruff check .`、`uv run --locked ruff format --check .`、`uv run --locked pytest -q`、历史账本和既有 CPU CI。原机禁止额外启动 System0、原生试跑和抢占物理锁。CI 原有无任务烟测不计研究物理格数。不要把历史输入、主机路径、控制资产或凭证推到远端。
- 集成完成的第一项验收为一条可运行的 `python -m research.r47_joint.demo`，在无设备条件下输出同一个绑定的意图、菜单、路线、反馈、目标变更与终态。另提供只读回放命令。无真实动作的结果必须带证据类型，禁止把它记进物理分母。第一轮以能立即申请 D 的版本或明确的科学否决结论为终点。

## 直接复制

**agy**

> git fetch origin，从 origin/review/r47-joint 固定 PLAN，读 docs/plans/r47 的 README、START、AGY 和 STUDY。按计划独立建 research/r47-agy-skills。接管 A 起步和 B 恢复两个节点，先推可联调菜单与适配器，再做原机只读覆盖、分叉执行和效果验证。优先一条完整任务。停止 A7 单点扩展。主动与 Codex 的集成分支对接，提交可用 SHA 和 D 就绪情况。当前不启动新物理或硬件。

**Codex**

> git fetch origin，从 origin/review/r47-joint 固定 PLAN，读 docs/plans/r47 的 README、START、CODEX 和 STUDY。独立建 research/r47-codex-planner 和 integration/r47-joint。先让一条 RUA 请求经过两次路线选择并如实结算，再做预测、独立评分和 A/C 联合集成。停止 C7 单点扩展。先用合成接口，收到 agy 可用 SHA 后立即合入联合工作树。提交 E、CI 和 D 就绪裁决。当前不启动新物理、硬件或付费模型。
