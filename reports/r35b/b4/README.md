# R35-B4　原始接触与仲裁机制复核 · 提交 GPT-Chat 主审

**第 7 拍竞争能够改变 H1 的闭爪决策。历史数据中接触几何和桌面支撑过程也发生了变化，但还无法把这些物理变化单独归因于仲裁。** XR +40 ms 的三个原配对全部成功交付且按时作出可信声明。R1 的完整验收从 R0 的 0/3 变为 3/3，交付率没有提高。三个原配对在首次仲裁分歧之前都已经出现物理差异。最值得复验的是最后一次有效下降还在执行时，迭代上限是否过早触发闭爪。

本轮完成 B4.1、B4.2 原机只读审计及 B4.3 实施冻结。**B4.3 新物理启动 0，写入 0，重跑 0，保护终止 0，12 格全部待审未执行。** 既往 B3/G3 一次许可仍已消费，未触碰 agy 工作树、原件、控制器或 main。下述实测数据来自本机已有封存，本报告由执行方提供，待主审独立核查。

## 1　从选帧到交付

| XR +40 ms 配对 | R0 下降驱动 / 忙拒 | R0 退出误差 | 最后下降到闭爪收包 | R0 首双垫误差 | R1 首双垫误差 | R1−R0 声明时间 |
|---|---:|---:|---:|---:|---:|---:|
| 1 | 4 / 2 | 8.822 mm | 530 ms | **7.256 mm** | 1.537 mm | +980 ms |
| 2 | 5 / 1 | 8.089 mm | 70 ms | 3.796 mm | 1.565 mm | +970 ms |
| 3 | 5 / 1 | 8.062 mm | 70 ms | 3.824 mm | 1.544 mm | +410 ms |

**最早的反例在第 1 对。** 唯一超出 6 mm 的是间隔 530 ms、触垫时手臂已空闲的 R0，误差向量约为 (+0.997,+0.374,−7.177) mm。第 2、3 对 R0 双垫时仍在运动，距 busy 结束还有 168 ms，收包时的 7.709、7.703 mm 已收敛到 3.796、3.824 mm。仅凭闭爪时 busy 或短收包间隔均不能判定抓取受损。原记录的共同抓取目标取自 H1 所见 OPEN_GRIP 帧。求解器相对轨迹末端、物体中心与 H1 目标分列，6 mm 只适用于 H1 目标。

- **机制证据。** [438 条 ARM 的可见性](votes/REPORT.md)中 20 次隔 7 拍再提议均发生在 XR +40 ms。前条已被收端接纳时，本拍送出的空闲帧仍来自接纳前，下一拍才出现选用。R0 10 次忙拒，R1 10 次写前撤回。下降阶段分别为 4 次与 3 次。反馈发布相对收包和命令到达时序均可从[原件摘要表](votes/arms.csv)核对。
- **局部决策干预。** [冻结 H1 重放](descent/README.md)对齐 96,325 次策略决策。126 条下降 ARM 中 119 条驱动、4 条忙拒、3 条本地撤回。4 条忙拒均已消耗迭代。逐条只取消这次计数，原第 587 或 592 拍都会从闭爪阶段转换变为再次提议下降，推演即停。14 条正常驱动也有相同计数敏感性。H1 对计数敏感，不能据此断言多发一条必能改善交付。
- **实际接触。** [匿名物理重建及 G3 F2](contact/REPORT.md)包含 [24 格结果](contact/episodes.csv)、[264 个原始时点](contact/samples.csv)、[支撑变化](contact/prelift.csv)和[重抓片段](contact/regrasp.json)。三对 R1 首双垫误差平均小 3.410 mm，其余三层的均差绝对值均小于 0.02 mm。两次 70 ms 的 R0 在上抬前出现长得多的无桌面支撑段，未见脱垫或交付损失。物体与 TCP 速率按同一物理区间重算，原行读数仍保留。G3 F2 三路径再次闭爪后在 [20537,21521) 连续 984 帧、1.968 s 达到双垫、无支撑且高度 ≥580 mm。三路均过声明窗与截止窗。
- **能区分的收益。** 427 条明确实收中，共同门放过 10 条忙拒，忙位与活动 ID 变化都能识别这 10 条。真实截点无法分离两者。完整 R1 在固定历史上另否决 9 条原有驱动，均在首差后，不能算作闭环误拒损失。事后 busy 证据无法充当在线 NACK。[人工反例](votes/artificial.json)只验证规则。B3 总体物理交付与可信声明均为 24/24，完整验收 21/24。
- **时间与归因。** [逐格时钟与分段差](clocks/REPORT.md)显示三对平均声明晚 786.67 ms，其中首降至闭爪 +460 ms，首窗至最终 VERIFY +319.33 ms，最终 VERIFY 至声明差为 0。首对 R1 第 1609 拍才首次竞争撤回，闭爪在第 643 拍。[跨回合首差](clocks/EARLY.md)证实三对 TCP 差异均早于任一路首个写前意见分歧。无同拍多包覆盖，669/669 接纳 ARM 当步首驱。终态提交和调用方收到回执的精确墙钟均缺失。A2-CF 的放稳未报、B3 的已报未通过结算分列，不跨执行栈外推 20 ms 余量。

## 2　待裁决的唯一批次

[预登记及预测](registration/PREREG.md) · [原始 12 格](../../../research/r35b/b4/B4_CONTACT_DESIGN.json) · [固定配置](../../../research/r35b/b4/config.json) · [执行入口](../../../research/r35b/b4/execute.py) · [逐格复核](../../../research/r35b/b4/adjudicate.py) · [首差裁判](../../../research/r35b/b4/prefix.py)

请求审查同一批 6 对、每格一次、0 补跑。仅首次下降第 2 或第 5 条提议等待指定反馈发布，目标收包 +6/+7/+8 拍，其余注入为零。按实收日志计达标。分别报告调度与相位对照，前缀不匹配只作条件解释。若实际收包不能被操纵，报告失败范围，禁止自行替换传输。CPU 真实 XR SDK 回环使用合成帧与内存端点，冻结版六个组合均按计划排空。它不验证原机物理准拍，也不进入交付统计。

## 3　代码与复核入口

分支 `engineering/r35b-codex`。主审计划 [`0b295488c3854f8d7f3ba8d8f112c91c9c0e485f`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/0b295488c3854f8d7f3ba8d8f112c91c9c0e485f)。B1.3 基线 `e1aaff4fc8bcf55d8fc74968e1f4d0f0225ea898`。工程起点 `267bfecf630bbee1e6d2a045ba163d82a5bf3aad`。G3 只读结果 `f4f7237a238a7fd54d9a99a630b29cca3beb33fe`。agy 远端在本轮由 `ade9330dd27391d9af9612379387613add78d67a` 前进至 `aeb61b06f88b7cbaccdb1f1719cff9b37ed3317f`，未加载其实现或改变本批配置。

| 关口 | 提交 SHA | GitHub CI |
|---|---|---|
| B4.1 原始复算 | [`a8100c75bac6ee7c472cdcd07f2a80f4bffd1313`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/a8100c75bac6ee7c472cdcd07f2a80f4bffd1313) | [1232 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941077764) |
| B4.2 机制及首差 | [`4002bae1a8605285b1c91534fa590851a93a6ebc`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/4002bae1a8605285b1c91534fa590851a93a6ebc) | [1242 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941107708) |
| **B4.3 执行冻结** | [`2c52ee9cc497a9d0621127186257e615303c8f1a`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/2c52ee9cc497a9d0621127186257e615303c8f1a) | [1275 通过，9 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941572590) |

本机 B4 含原件抽检 62 通过，全量 1277 通过、7 跳过。Ruff 检查和格式通过，R34 404 条既有账本核验通过。CI 仅执行仓库常规回归，物理原件核验在原机独立完成。冻结后只提交审核资料。报告所在提交为交接指针，**不得用报告提交代替上述执行 SHA**。

| 绑定对象 | SHA-256 |
|---|---|
| 配置 | `96e98d755945994dee6abd392f80214eb6d50647644292363b963f5c9c46371a` |
| 设计 | `f9863b5e9f3e2fa6696604606be54efaa079392660401c3e61e1fd45432047a9` |
| [review.json](review.json) 规范 JSON | `ff58131e7d372425634adb0e209fafd67c0b0399ed38f7900be33e7ec9b64b5d` |
| B3 原 matrix_seal.json | `e4ad9d8377bc24e6de0845c5321f9d1c7b0208d80e466e9e4a17acae696e21fe` |
| G3 原 matrix_seal.json | `a3f9a0d02a20566ed458a1a1aaf2d9c5bb6754f841f43ad747f3b390323b11e0` |

[启动预检](preflight.json)为 CPU_OK，review_checked 为真，approved 和 launch_allowed 均为假。已核对 60 项依赖、11 项冻结资产、30 项原缓存及 XR 稀疏存档 1123 个文件。XR 版本为 `6865484ca739228f814a6a1485e0d66db23846c5` 对应的本机快照，不能证明完整 Git 历史。

原机只读入口如下。各报告附原件字段及失败判据。[SHA256SUMS](SHA256SUMS)使用普通文件字节，review 规范摘要另按 settle.canonical 计算。

```bash
sha256sum -c reports/r35b/b4/SHA256SUMS
E="$HOME/rua-experiments/r35b"
B="$E/b3-ce7f2a28-run"
G="$E/g3-ce7f2a28-run"
export OPENBLAS_NUM_THREADS=1
.venv/bin/python -B -m research.r35b.b4.execute --inspect reports/r35b/b4
.venv/bin/python -B -m research.r35b.b4.clocks "$B" "$G" reports/r35b/b4/clocks
.venv/bin/python -B -m research.r35b.b4.contact "$B" "$G"
.venv/bin/python -B -m research.r35b.b4.descent "$B"
.venv/bin/python -B -m research.r35b.b4.votes --raw "$B"
.venv/bin/python -B -m research.r35b.b4.early
RUA_B4_PREFIX_B3="$B" .venv/bin/python -B -m pytest -q -p no:cacheprovider tests/r35b/b4
```

**主审接口。** 本提交不含许可。若主审接受，需由主审在后续 origin/main 单独发布 `reports/audit_r35/B4_APPROVAL.json`，按 matrix13.expected 严格绑定 stage `B4.3`、执行 SHA、B1.3、配置、设计、规范 review 摘要、仿真限定、12 格与零重跑。实际启动还须对应执行 SHA 的干净独立树、外部 RUA_REVIEW_DIR 内的 review.json 和同字节语义的 approval.json、全新空 RUA_R35B_OUTPUT_ROOT、原共享锁与无人占用。后续获批时的唯一入口是 `.venv/bin/python -B -m research.r35b.b4.execute --launch`。本轮未调用。禁止通过内部子命令单独启动任何格。
