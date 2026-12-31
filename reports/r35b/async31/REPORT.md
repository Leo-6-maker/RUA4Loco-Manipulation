# B3.1 异步执行与独立裁判候审报告

**申请独立裁决。物理运行 0/24，参考写入 0。尚无调度收益、任务交付率或开销的实测结果。**

- 分支 `engineering/r35b-codex`。执行 SHA `4ef62d7796009e6baebe7f2bdf54695caa9e4792`，主审 `b3763674f077208a6e34db5df762e8b18a51eb81`。[配置](../../../research/r35b/async31/config.json) SHA256 `47e2677a7d433090ad1512a714cc485af421cc08279157137ca6b00d8f4a8478`。
- [原预登记](../../../research/r35b/b3/preregistration.json) SHA256 `6298150d621d7a8c056650776797d96ab00d07fca5075e2a74a6a494a72c88fb`。原文件未改。相同 B1.3、testbed34、H1/G1、F1、真值、seed 0。锁定 46 项依赖、11 个冻结资产及 30 个缓存模板文件。独立于 G3 与 A 的输入。
- Direct/XR × 0/40 ms × 3 对 × R0/R1。每对相邻冷启动，R0、R1 各先 6 次。调度差异仅限 R1 在 ARM 写前复查竞争。延迟仍在授权分发后、唯一写点重观测前注入。采集年龄 25 ms。反馈到达后的墙钟停更阈值 100 ms 是 B1.3 提出的工程选择，两组均用，待主审确认。调度开销和保护冲突须保留。

## 证据、反例与可证伪条件

[裁判口径](votes.md) 和 [逐票重建代码](../../../research/r35b/async31/judge.py) 从所有提议开始复算，含未进入 sent 的撤回。写前锁内可见帧、观察提取、授权与栅栏分开取证，按会话、任务、owner、epoch、ID 及原始包核回执。撤回不得对应物理事件。时间边界分别核提议、写前、收端和首次生效。无 4200 拍真实观测则不能补声明。失联未决只读对账，即使事后找到效果也不能追认成功。两段 100 步物理窗和完整验收分开报。合成未决、保护、短窗、迟到、同拍、跳帧、上一 ARM 未见选用及撤权交错覆盖见 [裁判测试](../../../tests/r35b/test_async31_judge.py)。

[配对汇总代码](../../../research/r35b/async31/execute.py) 固定 24 格与 12 对分母。四层均给 3 个配对方向、逐格原值、失败、缺失、实际触发和各时钟延迟分布。+40 ms 六个 R1 均须收端 busy 为 0，且物理、按时可信声明、完整验收各 6/6。+0 ms 要求配对不新增失败或 busy。缺证不能当零，覆盖不全不能判达标。未知命令、越权、伪成功、重发或归属矛盾按证据区分，红线停止并保留首差。

判断机制采取保守的配对口径。未触发的层明确记为 untriggered。即使数值达标，两个 +40 ms 层各自至少需要一对双方都可复核、R0 真 busy、R1 有撤回与回滚、同阶段新 ID 生效并完整交付。替代动作要求 drive 证据。把 busy 与替代拆到不同对、取消替代证据或撤销任一侧可复核性，机制结论均不成立。此项解释约束不改变预登记数值指标。+0 ms 的无触发不支持该层消除竞争。仅描述同种子的调度波动，不把逐条动作当独立样本。

[旧档固定输入](../b1/gate_replay.json) 原机重新复算与封存逐字节相同，4/4 busy 被标出，已接纳 266 条中误拦 0。首差为空。R0 旧 +40 ms 两格仍 unknown。旧档缺少锁内可见时刻，不代表旧任务受新门保护，也无法推断实时重新决策后的效果。

## CPU 与复算

本机 R35-B 专项 489 项通过，含异步独立裁判 30 和整合配对 30。[执行提交 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924694221) 为 1,214 通过、8 跳过，Ruff、R34 的 404 条账本核验通过。外部候审记录 CPU_OK，review_checked=true、launch_allowed=false。配对层的成功、缺格、重排、四层各主指标退化、无触发和混配反例均为合成输入，见 [测试](../../../tests/r35b/test_async31_execute.py)。

~~~sh
uv sync --locked
uv run --locked pytest -q tests/r35b
python3 -I -B research/r35b/b3/verify.py
.venv/bin/python -B -m research.r35b.async31.execute
# 以下在附加报告提交上执行
.venv/bin/python -B -m research.r35b.async31.execute --inspect reports/r35b/async31
# 以下仅在具有历史原件的机器上
.venv/bin/python -B -m research.r35b.gate_replay "$RUA_B1_ARCHIVE" | cmp reports/r35b/b1/gate_replay.json -
~~~

## 审查边界与启动条件

[review.json](review.json) 为候审输入。[manifest.json](manifest.json) 列执行提交、配置、矩阵和证据摘要。review 的规范摘要按完整对象排序、紧凑 JSON 取 SHA256，用于独立裁决，与原始文件字节摘要分列。本次只核验程序和输入。共享补丁 `77c858882ae4365ac9b96edc653d2de1676a2785` 继承 [B1.3](../b13/REPORT.md) `e1aaff4fc8bcf55d8fc74968e1f4d0f0225ea898`，共同起点为 dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77。已知 agy 最新 `b78796169bc1774bc322add61b70daf04f564dd4`，未改动其工作树。冻结资产与缓存模板的只读核验见 [assets.json](../b13/assets.json)，逐项摘要已列入本线配置。

为防止预检误启动，我增加了机器可读的主审发布条件，提请 GPT-Chat 确认。将来的授权需由后续 origin/main 的 `reports/audit_r35/B3_APPROVAL.json` 单独给出，内容须与 [matrix13.expected](../../../research/r35b/matrix13.py) 的阶段、执行版本、B1.3、配置、矩阵、完整候审输入摘要、格数、零重试及仅仿真条件精确匹配。现在没有该授权。启动时只能使用干净的执行提交，不能用附加报告后的提交替代。不得本地自签。审批记录仅在指定文件和外部只读副本一致时生效。若主审采用其他格式，需先适配再审。

通过审查后仍要求原机独占锁、进程排空检查、一次性消费凭据、独立命名空间、只读输入及冻结资产、私有缓存、全新输出目录。许可消费后即使技术中断也不得自动补格。每格保留 intent、start、原始流、结果、封存及逐格再审记录，批次留 runs、首错、缺失和二次摘要。中断到来时文件可能不完整，此时只能保留缺证，不能补签。绑定依赖受控本地进程、真实系统时钟和受信 Git 对象。新启动路径的隔离、冷启动和端到端时序仍待授权验证。
