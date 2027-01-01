# R46-C 首轮独立复算 ｜携物起步与全程失效

**状态**　C0、C1 完成。C2 已实现单回合只读探针并用合成二进制夹具验证。C3 有只读候选函数，待接原机可见帧回放。C4 完成公开分层分析。没有启动新物理实验，没有在原机上验证候选，也未据此给出启动许可。**当前不建议直接扩样。**

[Codex 任务书](../../docs/plans/R46_CODEX_CARRY.md) · [可执行复算](../../research/r46c/ledger.py) · [全分层汇总](outcomes.csv) · [时钟探针](../../research/r46c/onset.py) · [候选](../../research/r46c/shadow.py)

## 研究发现

主问题是能否在冻结 System0 下通过一次携物起步编排增加全程安全交付。早期失持与最终失败可以朝相反方向变化。研究使用 R42-B C、R43 C、R43 M 和 R44 G2 的原始公开 CSV，固定 304 个区组、752 格分配，751 格可判、1 格未知。各轮分开分析。过缝跌落须同时符合中缝终止标签和落地标记，不能仅用 floor_drop。原始物理轨迹还需独立核验，文中“过缝”均指账本分类。

| 轮次 | 臂 | 偶数相位至少一臂过缝跌落 / 完整区组 | 奇数相位相同计数 | 未完整区组 |
|---|---|---:|---:|---:|
| [R42-B C](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1cf4e8577f15adf132212be45ece0cf4a323d055/reports/r42b/ledgers/C.csv) | B、V | 9/32 | 1/32 | 0 |
| [R43 C](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/ledgers/C.csv) | B、R2 | 11/32 | 0/32 | 0 |
| [R43 M](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/ledgers/M.csv) | V、R2 | 4/16 | 0/16 | 0 |
| [R44 G2](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/ledgers/G2.csv) | B、V、R2 | 28/71 | 0/72 | 1 个偶数相位 |

R44 的 G2_001 R2 为未启动原生进程的环境错误。区组层面保留未知，按臂层面保留同组 V/B 的真值。R44 的 57 次落地中，55 次属于过缝，另两次 G2_024 R2、G2_030 R2 已经在 B 桌有首次放稳记录。不同轮次臂数与构成不同，不能比较区组计数来给策略排名。

### R44 冻结 V 的失效分布

前五列结局互斥。at42 为末两列之和。J 要求 at42、实测撤臂与完整验收同时为真。每行以该层全部 V 分配为分母。首稳指账本 first_settled_ms 有记录。

| 相对 RL 相位 × 延迟 | 过缝跌落 | 其他未曾放稳 | 曾放稳后 at42 失败 | 交付未达 J | J | at42 |
|---|---:|---:|---:|---:|---:|---:|
| 偶数 0 ms | 9 | 1 | 4 | 0 | 22 | 22/36 |
| 奇数 0 ms | 0 | 2 | 6 | 14 | 14 | 28/36 |
| 偶数 40 ms | 9 | 1 | 5 | 10 | 11 | 21/36 |
| 奇数 40 ms | 0 | 0 | 19 | 13 | 4 | 17/36 |
| **偶数总体** | **18** | **2** | **9** | **10** | **33** | **43/72** |
| **奇数总体** | **0** | **2** | **25** | **27** | **18** | **45/72** |

奇数组过缝跌落少 18 次，曾放稳后交付失败多 16 次，交付未达 J 多 17 次。合计多 2 次交付、少 15 次 J。0 ms 时奇数组交付多 6 次，40 ms 时少 4 次。两组来自不同分配，不能把差额解释为同一台机器人换相位后获救或变差的数量。相位、收包调度、初始偏移和任务种子均可能参与差异，不能据此挑选相位、直接修改 RL 或断言某种步态导致跌落。

### 为什么探针要同时看时钟和夹持状态

[冻结 plant 先更新 dog.cmd](../../research/r34/testbed/plant34.cpp#L617-L639)，[再接收 WALK](../../research/r34/testbed/plant34.cpp#L806-L817)，[最后按相位推理](../../research/r34/testbed/plant34.cpp#L850-L894)。因此同拍推理仍可能读旧速度。首个可见持久新命令的理论间隔只有 4、10、14 或 20 ms。脚本以实际受理的携物起步为锚点。延后一次决策无法单独改变脚本相对起步的长度。历史 500 Hz 数据能核对时序与运动代理，无法从该记录格式直接恢复腿部电机首驱动。

## 复现

在项目根目录，以未改动 Git 对象复算。除复算所用版本，不需要合并 agy 分支。

```bash
git fetch origin research/r43-agy research/r44-agy
python -I -B research/r46c/ledger.py
python -B -m unittest discover -s tests/r46c
```

若只能取得四份原始 CSV，保留字节不变，文件另存为 r42bC.csv、r43C.csv、r43M.csv、r44G2.csv，运行 `python -I -B research/r46c/ledger.py --inputs INPUT_DIR`。两种入口执行同一 SHA-256 检查。按 `cohorts.*.by_delay_phase` 的 `arm_delayms_phaseN` 键读取全分层结果。输出含分母和未知，顺序由 outcome_order 给出。仓库中的 outcomes.csv 是按上述键排序的可读投影。

原机只读时序示例，目录应包含同一回合的 events.csv、ticks.bin、states.bin。传入该回合的绝对 phase 和 shift。需先按任务书核对来源，单回合探针不负责查找归档或判断执行权限。

```bash
python -I -B research/r46c/onset.py "$SEALED_RUN" --phase "$PHASE" --shift "$SHIFT"
```

若首条命令没有被受理、出现覆盖写、轨迹截断、脚本不一致或推理时钟矛盾，记录不可判及原因。不得更换其他回合以凑分母。

## 下一步

按 [C2–C3](../../docs/plans/R46_CODEX_CARRY.md) 在原机无竞争时读取封存副本，核对时钟并接入历史帧。若候选在相同任务上几乎从不触发或几乎一律减速，停止该版候选。若能区分状态，也只能提交独立物理试点建议。无论结果如何，不将离线票、影子触发及 R45 计划格数视作已完成的新物理实验。
