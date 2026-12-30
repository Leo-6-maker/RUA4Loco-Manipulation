# R40 主审复核与 R41-A 研究裁决

2026-12-30 · [R40 提交](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/e038d25bbe85c941774b815d5f92ee5de6204d91) · [原报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/reports/r40/REPORT.md) · [28 对复核表](audit_r40/v2_pairs.csv) · [下一阶段任务书](../docs/plans/R41A_AGY.md)

**结论**　采纳 R40 作为探索性研究。保留 H40_V2 及其反例，进入独立复验。撤回“WG 已显著降低碰撞”的主张，把 28 对合并降为探索性描述。最值得追的是时间节省能否持续转化为额外安全交付，以及交付后能否及时撤臂。

## 证据范围

[相对 R39 的差异](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/compare/bbeffdefffb93abc5ad9198b2e4c23d9a751e219...e038d25bbe85c941774b815d5f92ee5de6204d91)有 6 个提交、26 个文件，集中在 research/r40、tests/r40、reports/r40 和分支 HANDOFF。未见旧版控制器、技能实现、原生保护或公共 src 改动。[最终 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52673320222) 为 1719 通过、9 跳过，R34 404 条一致。执行版与报告版分开查验。

- 将五张分表按字段名与[总表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/reports/r40/ledgers/all_130_cells.csv)逐格核对。130 个唯一 run_id，分配键与 run_id 摘要 130/130 一致，57 个名义区组。按区组重新计算各臂物理、实退、验收、保护和时长。另在隔离目录执行提交的 recount()，结果与 recount.json 完全一致。
- 独立交叉 R36–39 分配和启动账本。R40 的 H1、H2、A1 共 48 个不同 phase/shift，均未出现在此前已启动的 32 种组合中，但 48 个均在此前的未运行计划内。48 个新视觉种子与此前 162 个计划种子零重叠。M2 刻意重用 H1 的三组环境，属于开发。原 [recount.py](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/recount.py#L268-L293) 的互斥标记仅检查 R40 三阶段之间的集合。
- 物理原件没有随 R40 提交。本次未在 WSL 重积分，也未逐帧重放 130 格。四格早期诊断单列，未纳入正式 130 格。封存完整性、报警几何体、实际受理与驱动、未公开的飞行中参考及同前缀关系，交原机按任务书导出。公开表中的 0 次完整性故障和 0 次对外假成功为记录值。
- [R39 封存](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/bbeffdefffb93abc5ad9198b2e4c23d9a751e219/reports/r39/REPORT.md) G0 第五格原生保护，2 成、2 次超时或拒绝失败、1 次保护，余 103 格未启动，提前交接主比较未运行。R39 的全局停批不因 R40 另立批次而撤销。main 上原授权只覆盖 R39，R40 自有协议改为保护终止单格。未在本次所查主线记录中找到 R40 的独立启动指令，此处不为其追认授权，也不据此推断是否有另行的用户指令。

## 独立配对结果

同一行按对照到候选排列。物理胜负以区组为单位，双侧精确 McNemar 检验只使用不一致对。以下对照均为 R40 的 BASE_REC，包含全组共用的站姿处理。

| 样本与版本 | 42 秒交付 | 胜 / 负 | 双侧 p | 交付且实退 | 完整验收 | 原生停机 |
|---|---|---|---|---|---|---|
| 40H1，H40 | 17 → 17 / 20 | 1 / 1 | 1.000 | 15 → 16 | 14 → 15 | 0 → 0 |
| 40H2，H40_V2 | 15 → 18 / 20 | 4 / 1 | 0.375 | 15 → 16 | 13 → 15 | 2 → 0 |
| 40A1，只取 BASE_REC 与 H40_V2 | 6 → 8 / 8 | 2 / 0 | 0.500 | 4 → 5 | 4 → 5 | 0 → 0 |
| H2 + A1 探索汇总 | 21 → 26 / 28 | 6 / 1 | 0.125 | 19 → 21 | 17 → 20 | 2 → 0 |

1. **注册边界。** [执行版协议](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/c3acda686d338ace3accac7c4fe4e2460c6049d8/research/r40/PROTOCOL.md#L51-L60)写 H1 24 块、A1 12 块，未写 H2 或合并 28 对。[同版 design.py](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/c3acda686d338ace3accac7c4fe4e2460c6049d8/research/r40/design.py#L89-L155) 已有实际矩阵，支持事前确定分配。合并主张见[后加 §5](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/PROTOCOL.md#L62-L82)。单列 H2 最能反映新版独立样本。F3 + SL 的 5 胜 0 负、p=0.0625 也保留为探索。没有等效性结论。
2. **安全性。** 4/51 对 0/79 的 Fisher 算术 p=0.022 可以复算，但含两次定向开发碰撞、复用工况和同区组多个相关臂，不能把 130 格视为独立随机样本。H2 或 28 对的停机均为 2 对 0，配对 p=0.500。四个对照停机时对应候选都交付，值得追查。最低腕隙 0.014–0.489 mm 是常规状态记录内的值，[计算代码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/runner.py#L168-L194)未包含报警步。R39 有几何体记录，[R37 未留碰撞对](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/reports/r39/DESCENT.md#L3-L8)。不把相似曲线当作同一部件的证据。
3. **节时。** 28 对中双方都在 DONE 的有 16 对，其中 15 对双方物理达标且可信声明，候选 14 快、1 慢，平均节省 2.443 s，配对符号检验 p=0.000977。另做事后敏感性分析，每臂可信且达标才取 done_tick/100，否则记 42 s，28 对从 38.693 降至 36.795 s，19 快、3 慢、6 平，平均省 1.8975 s。封顶值只作时间成本，不向失败回合补发成功。[原统计筛选](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/recount.py#L125-L141)使用正 done_tick 和 at42，ABORTED 也可能有正 tick。下轮显式核可信声明。
4. **真实增益流向。** H2_03、09、19 三个新增交付同时完成实退和验收。H2_08、A1_03、05 三个新增交付截止仍在 RETRACT。H2_10 两臂交付，候选丢失实退和验收。A1_06 两臂交付、均未实退。H2_13 候选在 24.33 s 内部 DONE，末窗最大误差 18.816 mm、可信声明与对外验收均为 0。H2_10 和 A1_06 不能列作新增交付。A1 的 H40 → V2 虽从 5/8 到 8/8，实退与验收仍各为 5/8。
5. **实际干预。** H1 的 07/10/12 三个 SL 失败工况在 M2 复用，同名 H40 自身从 0/3 到 2/3，M2 的 V2 也是逐对相同的 2/3。跨执行 SHA 不能断定纯调度原因。同版 A1_06，WG_ONLY 记 0 次 WG，仍与 BASE_REC 从 13.390 到 25.257 mm、交付反转。H1 和 H2 每阶段 0 ms 全对照先、40 ms 全候选先，时延与顺序无法拆开。需用相同策略重复、平衡臂序和首次真实驱动差异检验解释。
6. **历史分母。** R37–39 的 76 个已启动格为 53 已证交付、6 已证失败、17 未知。原协议“23 non-deliveries”限于未证交付，不能按 23 次确定失败解释机制占比。

## 代码复核与更正项

- [EO 与 CD](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/policy.py#L396-L508) 的提前交接可走 coupled 路线，shadow 为 overlap_v2。[计数器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/runner.py#L203-L215)只数 coupled_dock，漏掉这一入口。[wh_arm_admit](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/policy.py#L761-L823) 也独立于 waypoint_handoff。CD 列为零不足以断言未使用，PD 未见正计数。H2_09 的 EO 交接为 0，跳过开爪为 1。这两种动作必须分开。切换建议、提交、受理与真实驱动分别计数。
- [开关](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/policy.py#L26-L34)把多项机制一起改变。WH 同时改变高空航点转换及 D3 余时，H40 到 V2 还启用 PD。A1 只有 BASE_REC → WG_ONLY 直接隔离一项。不存在单凭触发次数即分配净贡献的依据。
- [通用站姿等待](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/policy.py#L831-L864)未见协议所述 30 拍独立计时。首次 PRE_GRASP 的 S30 另有时限。正式 130 格的 stance_holds 与 stance_triggers 均为 0。新批共用有界语义，不能宣称本批已验证这个修正。
- [FEED 44](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r34/testbed/plant34.cpp#L458-L481) 来自按几何类别筛选的指垫与目标物接触法向力，[26/27 才是驱动力](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r34/testbed/plant34.cpp#L678-L694)。[视觉流](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r36b/vision.py#L146-L154)使用 44 计算夹持代理，[PD](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/grasp_verify.py#L34-L42)亦直接读取。R40 结论限定于带噪视觉、已知工位几何与理想接触代理的隔离仿真。没有发现策略读取离线得分的证据，真实传感器可迁移性未证。
- [耦合停靠](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e038d25bbe85c941774b815d5f92ee5de6204d91/research/r40/docking.py#L13-L73)按名义位置判断。横向 135 mm 加同向 32 mm 停靠偏差可达 167 mm，超过 165 mm。落脚后须另核机身系实际可达性。几何反例不等于已发生任务失败。

复核表的 b、v 分别为原 BASE_REC 与 H40_V2。列内计数沿用 GitHub 账本语义，未升级为物理生效证据。原报告和分支保持不变。
