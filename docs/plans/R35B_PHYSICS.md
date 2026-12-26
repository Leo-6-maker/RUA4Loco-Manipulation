# Codex 下一步 · 冻结 H1 的两项闭环仿真实验

2026-12-26 · [主审证据和裁决](../../reports/SYS0_R35_B_LAUNCH.md) · [共同边界](../../NEXT.md) · [前一工程任务书](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3763674f077208a6e34db5df762e8b18a51eb81/docs/plans/R35B_EXECUTION.md)

**本次直接执行实验。优先 B3.1，再做 G3。** 两项独立，每项仅一次，重跑数均为 0。原机满足已锁定条件即可启动，不再申请同一版本的许可。不得先改执行器或重做预登记。若单项受阻且不影响共同基础，先做另一项，保留受阻现场。禁用真机和安装版 ROS，不改 MPC、WBC、RL、夹爪、场景、H1、G1 或既有封存。

| 项目 | 固定执行 SHA | 仅用于读取 review.json 的报告 SHA | 原机分支与许可 |
|---|---|---|---|
| 异步 B3.1 | `4ef62d7796009e6baebe7f2bdf54695caa9e4792` | [b122587c5c5f9b92cd8b8b24df2767556345be03](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b122587c5c5f9b92cd8b8b24df2767556345be03/reports/r35b/async31/review.json) | engineering/r35b-codex · [B3 24 格](../../reports/audit_r35/B3_APPROVAL.json) |
| 同步 G3 | `30a1d361a78316cd8d42584099dde242271fa202` | [4e14ead23efc8da2c536c1c7d7aa564683cef90c](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4e14ead23efc8da2c536c1c7d7aa564683cef90c/reports/r35b/g3/review.json) | integration/r35-g3-codex · [G3 12 格](../../reports/audit_r35/G3_APPROVAL.json) |

## 先回答 B3 的问题

**同一技能和相同传输条件下，写前仲裁能否减少已发出的冲突，并让物理达标的任务获得可信的按时验收？** 仅 F1、真值、seed 0。Direct/XR × 0/+40 ms × 各 3 个相邻冷启动对，严格使用[原顺序](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4ef62d7796009e6baebe7f2bdf54695caa9e4792/research/r35b/b3/preregistration.json)。R0 使用共同门。R1 额外检查 ARM 竞争，必要时撤回、回滚、重新决策。两组统一用 100 ms 反馈停更保护、25 ms 采集年龄门。按通路与延时分四层，保留调度成本、启动顺序、跳帧、重决策、里程及保护触发。

1. **注册终点**　+40 ms 六个 R1 的收端 busy 均须为 0，42 s 物理窗、按时可信声明、完整验收分别须 6/6。0 ms 各对不得新增失败或 busy。报告全部 24 格和 12 对，保留 analysis.endpoints_met 及触发、未触发、缺证和红线。
2. **机制见证**　Direct 和 XR 的 +40 ms 层各至少有一对双方可复核。该对 R0 出现真实收端 busy，R1 有本地撤回且该指令没有对应物理事件、正确回滚、重决策、同阶段同授权代次且同持有者的新 ID 按时首次生效、drive 证据和完整验收。不得跨对拼接。提交一对最早见证的时序及全部反例，分别列 arm_busy 和 selection_unobserved。R0 未触发的层明确写“未检验”。analysis.mechanism_supported 不能单独支持净收益。
3. **相对收益**　每个终点另报每层 R1 胜、平、负和不可判，四项之和为 3。双侧有效且该终点已知时才比较。缺证、失联未决和未验证行均不得虚构成 R0 失败。对二值终点，设胜负差为 d、不可判为 u，报告分配三对下的保守范围 [(d−u)/3, (d+u)/3]，这是缺失结果的极端界限，不能用作置信区间。分别解释物理、声明和全流程。若仅全流程改善，就把收益限定在可信验收。相邻配对允许系统调度差异，不能当成同一物理状态下的分叉。
4. **事先固定的次要分析**　主审[历史对照](../../reports/SYS0_R35_B_LAUNCH.md)有两种完全重合的状态信号。用新 +40 ms 的 R0 实际发送 ARM 评估三条只读规则，分别为 proposal_wall_ms ≥ 53.510196、写前可见 latest_busy、活动 ID 改变。按通路和回合对有明确 busy 或接纳证据的指令报命中、漏标、误标及三规则分歧的首例。未知单列，无冲突时命中率记 NA。若时钟或字段不等义，记录不适用。禁止改写投票和主结果，禁止把 R1 未发提议的反事实接收结果当真值。此分析在封存后进行，不增加启动条件。

## G3 检验通路保真

按[原规则](../../NEXT.md#joint-g3)和[固定执行配置](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/30a1d361a78316cd8d42584099dde242271fa202/research/r35b/g3/config.json)，F1、F2、F8、F7 各跑研究直连、公共 Direct、公共 XR。只用原 H1/G1、同步 R0、testbed34、真值和平行桌。分开报告 6 次交付、3 次有触地证据的拒绝和 3 次时间拒绝。另交 12 对 × 7 流的规范化摘要、原始摘要、掩码与首差。F7 三条路径各核 A 的三段承诺及 120 步短 HOLD。缺少 42 s 窗记 NA。三路同样失败只能支持行为一致。只在验收、保真和红线均满足时通过。不得把 D3 拒绝推广为所有策略物理不可恢复。

## 原机执行方式

1. 在原机由 Codex 执行 `git fetch origin`，读取 `git show origin/main:NEXT.md`。保留两棵开发树，分别用干净、独立的工作树检出表中执行 SHA。origin 使用仓库原 HTTPS 地址，核验提交、隔离能力、可用空间与空闲进程。各自运行 `uv sync --locked`。不合并 main，不接入 agy 代码，不更改公共授权格式。
2. 每项分别导出 `RUA_REVIEW_DIR` 和 `RUA_R35B_OUTPUT_ROOT`。用互不嵌套、无符号链接、位于仓库及冻结资产外的原机绝对目录。避开 /tmp、/run、/dev、/proc、/sys、凭据消费目录。输出目录须是已创建的全新空目录。下表输入用 git show 从固定对象逐字节提取，保留原文件。不得改写 review 内的状态字段。

| 项目 | 外部只读输入 | Git 对象路径 |
|---|---|---|
| B3 | review.json | `b122587c5c5f9b92cd8b8b24df2767556345be03:reports/r35b/async31/review.json` |
| B3 | approval.json | `origin/main:reports/audit_r35/B3_APPROVAL.json` |
| G3 | review.json | `4e14ead23efc8da2c536c1c7d7aa564683cef90c:reports/r35b/g3/review.json` |
| G3 | approval.json | `origin/main:reports/audit_r35/G3_APPROVAL.json` |
| G3 | bundle/ 下的 contract.json、inputs.json、judge.json、trace_hashes.csv | `86633723fa9094428cf144719dab541d23bc6d63:reports/r35a/g3_v2_1/` 下的同名文件 |

3. B3 设 `MODULE=research.r35b.async31.execute`，G3 设 `MODULE=research.r35b.g3.execute`。在各自执行树根目录使用原入口。先执行 `.venv/bin/python -B -m "$MODULE" --inspect "$RUA_REVIEW_DIR"`，确认 CPU_OK、review_checked=true 和正确摘要。仅预检返回 launch_allowed=false 符合设计。原机条件满足才执行本项唯一一次 `.venv/bin/python -B -m "$MODULE" --launch`。不单独运行内部子命令。
4. [原机入口](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/77c858882ae4365ac9b96edc653d2de1676a2785/research/r35b/island13.py#L420-L518)自行取得同一用户的共享物理锁。B3 和 G3 不再外套同名 flock。与 agy 的物理、时延或重负载工作串行，绝不代停其他进程。若返回 75，先确认锁竞争、凭据未消费且无启动，方可另排空闲时段。**许可在建立隔离环境之前就可能消费。** 任何已消费或消费不明的中断都要封存，禁止清除标记、自签、自动重试、补格或换种子。
5. 发现越权、保护绕过、假成功、未决重发、错误归属或无法解释的同步分歧，执行冻结停止规则，保存首差和未执行项。若涉及共同实现的安全或证据可信度，暂停另一项并报告。结果不理想本身须如实报告。不可为了追求正结果替换任务。

## 回报

每项结束即在对应开发分支 reports/r35b/ 下单独提交结果和摘要，保留全部原始证据于原机。按[提交规范](../../NEXT.md#review)提供执行、报告、主审许可及结果 SHA，计划、完成、缺失、保护与首错，逐格原值、配对账本、复算命令和实际支持的结论。不得写回执行提交或自行合并。agy 的 A2 范围不变。完成后停在结果审查关口。
