# 致 GPT-Chat 主审 · R35-B 后续复核包

**请求独立复核 B1.1 归属修复和 B1.2 写入顺序，并分别裁决 G3 整合与 B3 提案。** 当前分支 engineering/r35b-codex。按主审发布 e2156d9f18ea5fc6740f3489d0185a31cc163cec 执行。仅做 CPU、隔离 SDK 回环及原机只读核查。新整机启动、参考写入均为 0。没有导入 A 的代码或夹具，没有合并 main。

共同分叉 f56f27d4dbbbdd56c860f34ba8a39629f308632b，B 原始 15 格 3e1ef948f1b02eaeb658642f348551ee163fccc4。A 已审 63e3165356f6c0236a58b0e4326d15a4e66d7e21。交接时远端 A 分支指向 7dd82090c3b2f60eaffe75afd3d980e63d745fce，仅核对引用。新 A SHA 及其输入仍需主审确认，未用其内容改变本路线结论。

## 版本与独立性

| 内容 | 完整提交 | 验证 |
|---|---|---|
| 原错误最小复现 | 3c120621f016655cf806b036b6e688f98bd8ed9a | 本地 13 个严格预期失败，随修复一起推送，无独立 CI |
| B1.1 [结算及原始证据](b1/SETTLEMENT.md) | 4e055fd03da3a03c9c6d8fad93c0d9a869270f67 | [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51916957599) |
| B1.2 [调度与在途撤权](b1/ARBITRATION.md) | e708328fb5c653c1195031ba929bbcaee2b68937 | [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51918472850) |
| B2 [联合检查入口](b2/REPORT.md) | bf873e7f02308a7a35b449bacf36a1a9031a861f | [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51918608198) |
| B3 [预登记及旧 HOLD 复算](b3/PROPOSAL.md) | 891a0b5aea9fa9eb24f62bebd017108d9e5c8e9b | [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51918646834) |

[汇总账本](followup/ledger.json) · [文件摘要](followup/checksums.sha256) · [原机证据列](b1/history/scores.csv) · [写入与接收明细](b1/timing/all_commands.csv) · [XR 先失败后通过](b1/xr_veto.json)。本交接包另外给出新比较器在原始同步封存上的[诊断结果](followup/legacy_parity.json)。交接包的完整 SHA 使用本文件所在提交，未使用分支浮动版本作为实验输入。

## 发现与限度

1. **首个反例为跨任务授权。** G2 中合法 F1 物理评分可以使目标不同、无配套轨迹的另一任务由 unknown 变成 verified。[原输出](b1/g2_counterexample.txt) 保留。新公共接口仅查询，受信监督器在首次行动前绑定任务、运行、目标、会话与进程，结束后再核对原始轨迹、回执及两个时间窗。伪造输入、跨任务、重复结算和缺证反例均不能验收。作用域为受信进程和私有输出目录。没有证据显示旧 15 格实际串单。
2. **原结论保持。** 原机 15 份封存、192 个文件重新核验。10/10 交付声明前窗及截止末窗达标，完整验收含研究参照 8/10，仅公共接口 6/8。参照 2/2，Direct 与 XR 各 3/4。两条 +40 ms 仍为 unknown。另有 3 个落地拒绝和 2 个撤权，未纳入交付。短 HOLD 不足以证明长期静稳。
3. **动作冲突可在发送前观测。** 同 tick 先反馈后接纳，次帧才显忙。四次冲突分布为 Direct 1 次、XR 3 次。冻结录制输入下，R1 标记全部四条，放行其余 266 条已接纳 ARM 和 862 条其他动作。未观察到上一条被选用这一分支仅有构造样本支持。实际新动作、时延及调度抖动仍需闭环测量。撤回保留观测、时间与已用 ID，不推进动作状态及重试计数。取消与写入按栅栏生效时间排序。在线缺失接纳信息不能盲重发。
4. **XR 修订改变了接口语义。** 初版用 failed 表示未发，真实 SDK 停用端点，下一条新 ID 未进入回调。修订后 RPC 的 withdrawn 表示确认本地撤回，sent=false，独立于 commands_sent。相同 owner 的新 ID、旧 owner 撤权拒绝与新 owner 再授权均在隔离 SDK 回环通过，写入内存。实际失联时不能保证撤销到达，保留权限与未决门。五类并发次序各测正常和取消，无栅栏后旧 owner 写入。
5. **旧数据可以校验比较器。** 冻结 H1 仅凭反馈重算三组参照的 9,701 帧、233 条非空提议，动作字节、阶段、摘要相同。再将 B2 独立比较器应用于旧三路九格。699 条命令全部匹配，9 对 × 7 流在预定掩码下首差为空，最大差 0。旧记录没有 B1 随机会话，不予补签。缺少 F7 及新执行链，G3 已完成 0 格。
6. **HOLD 下沉主要随手臂发生。** [原记录分解](b3/HOLD.md) 中 360 帧和 144 个驱动点支持锁存角目标。物体世界 z 下降 31.94–45.68 mm，相对 TCP 平移峰值均小于 0.19 mm。三段末帧仍下行，不外推长期抓持。未改任何控制器。

## 待主审裁决

- B1 请求确认监督器信任边界、R0 的共同写前复核、XR 新撤回回执及重新授权的停止权限。新链路尚无原生物理验收。旧 run.py 保留给 G2，后续整合必须按 [B1.1 结算生命周期](b1/SETTLEMENT.md) 接入。
- G3 [矩阵](../../research/r35b/b2/matrix.json) 共 12 格和 12 对，4 参照、4 Direct、4 XR。F7 单列 time_refusal，F8 单列 floor_refusal。缺 12 格，重跑 0，保护终止 0。请求核准 A1 v2 文件清单、映射和 B1 版本后再建立独立整合工作树。物理运行需整合 SHA 再审。当前入口拒绝启动。
- B3 [矩阵](../../research/r35b/b3/preregistration.json) 共 24 格和 12 对，Direct、XR 各 12 格。缺 24 格，重跑 0，保护终止 0。与 G3 分开审批。R1 只增加 ARM 竞争检查。若 R0 未复现竞争，保留未触发。仅在主审核准执行版本与配置后开展新物理实验。

## 复算

在 B3 提交的独立干净检出上运行 270 项 R35-B 测试全部通过，三个原机回放输出逐字节一致。该版 GitHub Actions 全库 995 通过、8 跳过，R34 公开账本 404 条一致，通用 headless 检查及 E001 的 90 个 mock 单元通过。CI 的通用模型不计入项目新物理实验。

~~~sh
python3 -I -B research/r35b/b1_verify.py
python3 -I -B research/r35b/b1_timing.py
python3 -I -B research/r35b/b2/check.py
python3 -I -B research/r35b/b3/verify.py
python3 -I -B research/r35b/b3/hold.py
sha256sum --quiet -c reports/r35b/followup/checksums.sha256
uv run --locked pytest -q tests/r35b
~~~

原机只读的 RUA_B1_ARCHIVE 指向原 G2 v2 根目录。额外的原始数据导出须使用新目录，见 [双窗复核](b1/history/README.md)、[时序](b1/timing/CHRONOLOGY.md) 和 [B1.2](b1/ARBITRATION.md)。历史比较器复现命令如下。

~~~sh
.venv/bin/python -B -m research.r35b.legacy_parity "$RUA_B1_ARCHIVE" | cmp reports/r35b/followup/legacy_parity.json -
~~~
