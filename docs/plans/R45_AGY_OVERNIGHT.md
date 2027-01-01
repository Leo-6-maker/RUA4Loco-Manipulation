# R45 ｜ agy 夜间自主研究任务书与一次性有条件仿真授权

2027 年 1 月 1 日至 2 日 · [机器可读参数](R45_AGY_OVERNIGHT.json) · [交接入口](../../NEXT.md) · [实验预登记](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/PROTOCOL.md) · [预锁复算](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/reports/r45/PRELOCK_AUDIT.md) · [R44 封存报告](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/REPORT.md)

**主审决定**　项目负责人已授权 agy 在原机 WSL 的隔离 MuJoCo 环境独立完成 R45。限一个批次 `r45-agy-v1`、一个执行版本、一个物理进程。允许自主修复运行器、离线验证、绑定版本、启动并顺序完成实验、分析与封存。通过下述条件即可启动，无需回传等待二次批准。提交到 GitHub 不会自动唤醒 agy。R44 及全部旧批永久关闭，保留旧 STOP 和全部原件。

**明早要回答的问题**　冻结底层后，利用末端真实下降进展和当时可见的物体位置，是否能比 V 多完成 42 秒安全交付？与简单的两次下降上限相比，有多少收益来自有选择地提前闭爪？少发指令后是否真的更早闭爪、重抬、放稳，在哪些状态反而丢失已能完成的任务？

## 1　时钟与优先级

| 事件 | 日本 JST | 北京 UTC+8 | UTC |
|---|---|---|---|
| 首次允许启动仿真 | 1 月 1 日 21:00 | 1 月 1 日 20:00 | 1 月 1 日 12:00 |
| 禁止启动任何新格，含区组内余格 | 1 月 2 日 08:15 | 1 月 2 日 07:15 | 1 月 1 日 23:15 |
| 全部结束并交接 | 1 月 2 日 09:00 | 1 月 2 日 08:00 | 1 月 2 日 00:00 |

以 UTC 为准。发布到 main 后即可开始离线工作，仿真从发布时间与表中最早时间两者较晚者起生效。早接手先离线准备，晚接手、重启、CI 排队均不顺延。按时间和门槛向前推进，无需等满各时段。预留最后 45 分钟结算与提交。

| 顺序 | 样本、通路和比较 | 上限 | 实验目的 |
|---|---|---:|---|
| M | 96 个 SL 区组 × V、V_Cap2、V_DS，真异步 XR | 288 | 主比较，优先完整三臂 |
| T | 20 个常规区组 × 同三臂，真异步 XR | 60 | 检测正常任务误触发与退化 |
| D | 16 个历史 V 状态 × 同三臂及 V_DS_Ratio，同步诊断 | 64 | 同一前缀的机制检验，需 D0 单独合格 |
| 离线探索 | 已封存原件、影子判断、失败复盘、R46 假设 | 0 | 充分利用剩余时间 |

**执行顺序固定为 M → T → D。** 这是对 P 中 `STAGE_ORDER` 的启动前修订。先保住 348 格新样本，避免 D 的回放问题阻塞迁移。按每张 CSV 自上而下及原臂序，上一阶段完整结算后才进入下一阶段。D 未合格可整段关闭，余额作废。时间不够则按原顺序截止，不跳组、不挑样。所有上限含初始化失败。禁止试跑、额外烟测、补跑、换臂、换种、换模板、重编号或跨阶段借票。

## 2　固定资产与权限边界

| 项目 | 绑定值 |
|---|---|
| 授权前 main | `a7dce962b1294631d78018c90e0f031fa6c47c99` |
| 只读 R44 | `3dfd2ff71423ec03203de43df089755569ca2c13` |
| R45 预锁 P | [`2cad49d41b984db2bc455fec6043d7d556a48c17`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/design.py)，[预锁 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/53109604341) |
| 冻结 plant SHA-256 | `56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7` |
| PROTOCOL.md SHA-256 | `87f0be1fe94fded7bbea6e80045dbc17344a42600ddff3f544648e7a65ef0d2b` |
| policy.py SHA-256 | `e6fffa874dcc75730806712edc831f592f791770ae074a8e58c8b501bba322e1` |
| M [blocks_m.csv](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/blocks_m.csv) | `fedce9d85ccd0db14d4382232b003e2ad5e3815bc9c49e95d1c068a9ba18943f` |
| T [blocks_t.csv](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/blocks_t.csv) | `a4c49996b2e33c60415296c6deeb29202034db451c235494a1000fd42aab7077` |
| D [states_d.csv](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/states_d.csv) | `ead005a5b9c1c86cb2e13dccb709033b2490e81e1533c13eb42aa63dba68f5c0` |

### A0　限定范围

- 先 `git fetch origin`，读当前 `origin/main:NEXT.md` 和本任务书与同名 JSON。核对工作树、授权、撤销、UTC、磁盘、实际进程、共享锁、冻结资产、全部历史 STOP 和本批票据。原机现有独立工作树分支为 `research/r45-agy`。不把 main 合入研究树，不重置本地改动。主审提交记为 C，即 main 首次发布本版任务书与参数的完整 SHA。文本与 JSON 必须匹配，后续撤销或更早停令优先。
- 仅在 `research/r45/`、`tests/r45/`、`reports/r45/` 开发、常规推送和提交研究 PR。P 中协议、策略和三张表逐字节冻结，原预锁材料保留。本授权更新 P 的待授权状态及阶段执行顺序。保留原有默认拒绝行为，授权只根据本批经核验回执动态生效。
- 冻结 System0、RL 步态、WBC、PD、OCS2/MRT、夹爪、G1、公共 XR/R1、感知流、原生保护、盲评和 42 秒任务时钟。不改 R34–R44。仅允许必要的接口适配、计票、时钟、离线检查、重放、结算、数据分析。禁止实机、安装版 ROS 整机、集群、外部模型调用、训练、自合并、强推或清理历史。原始轨迹、私有路径、凭据与二进制不上传。

## 3　先修预锁版本，离线贯通即开跑

**P 不可直接启动。** [预锁运行器](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/runner.py) 与实际接口有确定的差异。预锁 CI 未验证完整启动与结算。优先复用 [R44 已执行的运行顺序](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/research/r44/runner.py) 和 [回执校验](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/research/r44/design.py) 的实现方式，保留 R45 选择器、冻结配置、勘误与观测。严禁执行旧入口或读取旧授权来放行。

### A1　最小必要修订

1. **公共初始化。** M/T 与 D 均在 `authority.exclusive()` 内核验并原子写入本阶段 `assigned.json`，用 `tail.verify_build()["original"]` 核对实际资产，禁止调用不存在的 `island.linux.assets()`。P 中 `_freeze(root, cells)` 会在首票前抛错。[真实函数](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r41a/runner.py#L52) 用于单格物理封存，需传 `exit_code` 和 `summary`。
2. **M/T 单次启动。** 在隔离环境中创建 Runtime、Supervisor 和 socket，按 [实际接口](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r36_joint/launch.py#L51) 调用 `_exchange(run, child, spawn, key, folder, state, monitor=None)`。仅在 XR 就绪后通过该回调拉起一次受控 plant，取消预先 Popen。保留真实 session、首驱动、回执、归档及关闭顺序。检查 `island._enter` 返回值。将 `ok` 和完整 grade 分别传入 `should_hard_stop(row, ok)` 与 `summarize_cell(folder, cell, report, cost_s)`。
3. **实签收。** 沿用 [R44 结算](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/research/r44/runner.py#L77) 和 [原公共证据链](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r36b/g1/grade.py)。`_decision` 返回 TaskResult，对比字符串 accepted 会误判。执行 `evidence.archive`、独立验真、assessment、`_settle`、`reconcile`、调用方回执与重启查询一致性核对，落 `grade.json`。不得手写替代签收。声明拍以实际结算和 replay 交叉核验，策略内部 DONE 单列，缺证留 NA。仅 DONE 且 at42=0 计内部误报。保留 R44 共 161 条声明与 4 次内部误报的区别。
4. **截止和终态。** 恢复 WG v2 安全撤回终态不可核时全局停批，检查派发、真实接收、重复在途、保护、未决、撤权与证据完整性。按冻结语义保留 4192 截流、4200 起禁止主动受理。物理交付、实际撤臂、交付且撤臂、可信声明、完整验收和 J 独立落列。不得把缺失读成零。只读评分使用 `retreat.independent` 的 facts 与 exit 复核重抬和实退。

### A2　零物理启动的验收

- 复用已有测试、历史副本和临时目录，用无运动替身替代原生进程。实际走 M、T 首区组的初始化、分配、锁、票据、XR 就绪、单次 spawn 回调、归档、成功与失败结算、账本、复算和释放。保留真实函数签名，至少一个成功样例能真实穿过结算代码到 caller 与重启核对。证明异常、重复票、时间截止、错误版本、旧回执和 STOP 各自能阻止继续。模拟票与原机正式根目录完全隔离。不得为通过检查放松原入口。
- 确认 R45 的 V 在同一可见记录上复现 R44 V 的动作，Cap2 和 DS 仅在 B 桌重抓下降合规候选点分歧。检查 WG 优先、撤回回滚、阶段切换后实际闭爪、影子触发未生效和截止边界。独立复算三份分配表、412 个唯一 run_id、设备及策略摘要。已完成的 R44 勘误和 500 Hz 分析可直接复用。
- 先打通 M/T。D 离线问题不得拖住主实验，若无法在 E 前通过 D0，在回执中设 `D=false` 并记录原因。无需扩展通用平台或追求测试数量。

### A3　授权委托与唯一版本

1. 本次明确委托 agy **自行绑定首个符合上述门槛并写入回执的执行提交 E**。E 必须是 P 的严格后代，普通推送后核对完整 SHA、限定路径和冻结哈希，E 的 GitHub push CI 必须成功。绑定前可自主修复并重新验收。不得以 P 的 CI 替代 E 的 CI。
2. 直接在 E 上仅新增 `reports/r45/LAUNCH_RECEIPT.json` 并推送为 L。使用参数文件中的 receipt_schema。记录 C、授权前 main、P、E 完整 SHA，授权文件摘要、分支、批次、有效 UTC、原件与表哈希、启用阶段、限额、A2 和 D0 证据、CI 地址及匹配的 head SHA、锁与 STOP 检查。核实 L 的唯一父为 E，远端可读，只有回执文件有差异。C、E、L 均以 40 位 SHA 绑定，L 自身 SHA 写入运行票据，无需写回自身。
3. 在洁净 L 检出核验并执行。以同一个 E 完成所有仿真。未提供有效回执的入口继续拒绝，禁止单改 `LAUNCH_AUTHORIZED`、环境变量开闸或使用自选根目录。绑定后不得改执行代码、追加第二份许可或重新启用已关闭的阶段。阶段间只更新原机证据，结束物理后再提交结果。

### A4　每次实际启动的共同门槛

- Python 进程启动前设置 `OPENBLAS_NUM_THREADS=1` 和 `OMP_NUM_THREADS=1`。正式根目录限定 `$HOME/rua-experiments`，旧 `r44-agy-v1-STOP.json` 原样保留。本批所有入口共享 `r45-agy-v1-STOP.json`。进程内排他持有 `$HOME/.cache/rua/r35-physics.lock` 至全部子进程退出，禁止外套同名 flock。无其他原生仿真进程。
- 锁内确认 C/E/L、有效时间、无撤销、无 STOP、阶段顺序、分配、资产及历史消耗。按全批次、阶段、区组、唯一格四级核对。每次在派发前原子落盘启动票据，含 C/E/L、回执摘要、run_id、完整分配摘要和时间。实际 spawn 前重检时间、停止信号及原件。首张正式票即消费本批许可，初始化失败、无轨迹、移目录或中断均不退票。
- 每个区组开头及后续每格按剩余格数估时。保守单格秒数取 60 与最近最多 24 格耗时 P90 加 5 秒的较大值。距停开时刻须足够覆盖余格与额外 30 秒。时间不足就停止新启动并保留分母。跨过停开时刻不为凑齐区组加开。仅允许同版本、同回执、同窗口、无故障、已结算连续前缀的正常阶段衔接或计划暂停后继续，遇到未决票或不一致立即 STOP。

## 4　实验与裁决

### M　96 组三臂异步主比较

`SL` 携物滑落与放置扰动。0/40 ms 两档、四个相对 RL 相位、六个臂序各两次。按区组匹配任务种子，逐臂独立冷启动。V 维持正式基线，V_Cap2 为简单次数规则，V_DS 为下降进展与几何联合规则。固定 [policy.py](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/policy.py)，三臂只允许在 `REGRASP_B_DESCEND` 上出现设计内的策略差异。WG v2 及截止保护优先，禁用 RT、TV、MF。不改变 A 桌首抓、放置、步态、目标或低层运动。

- 按预锁规则，在已有两次确认下降且父策略仍提出继续下降时评估。DS 取最近负 dz 命令开始至本次决策的有符号实降量小于 2.5 mm，使用当时可见的垂直差不超过 24 mm、平面误差不超过 22 mm、支撑代理 4 和指垫代理 0。视觉代理不得当成实测接触。反弹使实降量为负也可能命中，保留原公式，单列反弹、视龄、期间其他指令与未产生实际闭爪的情况。
- 唯一主比较为 **M 的 V_DS 相对 V 的 at42 差值**。使用原盲评安全物理末窗，双侧精确 McNemar，按时延与相对相位分层、以完整区组为单位重采 20,000 次，种子 450045，报告配对差、95% 区间和胜平负。需 96 对主终点可判、全阶段合规、差值大于零且双侧 p 小于 0.05 才报告该分布的显著提升。无提前看结果停样或追加样本。未通过不作等效判断。
- 关键次比较为 V_DS 相对 V_Cap2，另列 V_Cap2 相对 V。只有通过简单基线的独立比较才能讨论进展与几何联合判断的额外价值。即使胜出，也未拆开进展和几何各自贡献。分报 `b_relift`、失持、实退、完整验收及 `J = at42 ∧ measured_exit42 ∧ full_acceptance`。只提速则报告效率。没有自动晋级，V 继续作为正式参照。
- 每次重抓均追踪两条下降的实际驱动、WG 判断、首次分歧提议、阶段切换、闭爪受理与首驱动、再抬升、最终脱垫、放稳、实退与声明。切至 CLOSE 当拍可能只发 IDLE。跨策略对齐首个实际驱动差异，注明是否先于干预。为全部净救回和退化提供逐对明细。提前分叉的异步记录保留在主比较内，因果解释另列。

### T　20 组常规迁移

F1、F2、F3、F4、F6 每模板四组，两档时延各两组。只覆盖相对相位 0 和 2。按任务报告所有触发、正常搬运失误、误拒、错误目标、额外恢复和时间代价。尤其核对未进入重抓下降阶段时是否零干预。不得将少量无差异外推为全面非劣。

### D0 与 D　16 状态四臂同步诊断

接受 agy 已冻结的 `states_d.csv`，以 V、V_Cap2、V_DS、V_DS_Ratio 共用前缀检验反弹、持续运动和停滞，替代早期 RT/TV 混合消融草案。Ratio 只在 D 中出现。D 的 0/40 ms 表示来源时延，分叉后是预设同步送达模型。不得冒充真实 XR 或进入 M、T 分母。

**D0 独立门槛。** [同步实现](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r45/d_replay.py) 的 16 条来源能读出尚不足以开跑。必须在 E 前零物理覆盖 16 条来源、四臂的首个分叉后非空动作、收发格式、退出与失败结算。缺任一关键证据则 D 整段不启用，保留原因。M/T 可独立推进。

1. 保持 [控制器 token 为 0](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/research/r36b/policy.py#L229)，仅出线包下标 8 注入会话值。用同一来源完整重演四臂到分叉，不可只拷白名单漏掉 `_last`、上一采样、目标、滤波历史、FSM、执行记忆或未决队列。核对全部历史同拍包、撤回、送达与受理，拒绝无法表示的同拍多包或跨叉在途。核验时钟连续，严格区分排队、实际出线和真实接收，禁止以队列时间伪造发送回执。
2. 仅回放分叉之前可见的记录，分叉后各臂独立闭环，禁用未来轨迹和评分真值。核对相同前缀各拍 FEED 的全部可比物理列、命令流和分叉状态，单调时钟单独核验。每个可比数值的最大绝对误差不超过 `1e-7`，离散量精确相同。未观测的隐态如实披露。若只发生可安全结算的前缀不符，标记不可归因，保留已烧票并结束 D。异常、中断或终态无法核验执行全局 STOP。
3. 核对退出码、原生接收与 token、真实重抬、实退和退出回执。D 的 `J` 及 `full_acceptance` 全部 NA。只在双方前缀可核实的配对中讨论条件效应，重点列出历史 041、109 的反弹和正常第三次下降遭截断的反例。禁止把富集状态的胜率当作总体效应。

## 5　停批、自由探索与交付

**全局硬停。** 任一原生保护、碰撞、失控、WG 撤回终态不可核、越权或撤权后写、重复未决指令、截止违规、公开假成功、真值泄漏、资产漂移、分配或证据完整性故障、票据后异常、隔离子进程失败、非正常退出、技术中断或撤销，立即按原生安全路径终止并锁内保存首因与 STOP。所有阶段停止新启动，保留已知物理成败，缺证项留 NA，只转离线工作。异常导致无法写 STOP 时未结票同样阻止重启。普通任务失败、合规拒绝、无保护的掉落或统计阴性按原分母保留。不得放宽保护、擦除标记或改名重开。

**剩余时间自主选题。** 可在已封存原件上分析与写离线工具，无新增物理预算。优先选择最能改变后续决策的一项，交出支持与反对证据、下一轮最简单对照和预测会失败的例子。

- 按统一事件定义核清 R44 报告中 R2 的 18 次与预锁分析中 20 次携物跌落差别。以 M 新样本独立检查偶数相位聚集，按区组分层，控制 shift、绝对相位、时延与模板的关联。三臂共享区组，勿当成三个独立种子。相位关联不等同于步态因果。
- 识别实降平台的竞争解释，核对参考、关节目标、实测角、限位、可观测力矩和环境接触。小 PD 误差与零指垫接触仍不足以确认优化器饱和。若无法观测求解器约束，写明边界。
- 若主实验没有增益，定位时间在等待、夹持、抬升、二次放置还是撤臂环节被抵消。可影子评估放置支撑判断或减速时机，不得把新规则带入本轮。

**交接最小集。** 仿真结束后在研究分支提交中文 `reports/r45/REPORT.md`、逐格账本与全量分配去向、配对胜负与首次差异表、回执与版本链、原始索引摘要、可重算命令、失败/停止记录及一页 R46 建议。用 `python3 -S -B -m research.r45.recount` 从公开记录重算。校验唯一 run_id、臂序、时延、相位与种子，区分未启动、已启动未判、已判失败及不可归因。缺臂不能静默跳过，零可判时输出 NA。报告完整计划分母上的已知对与最佳/最坏界，给出双侧精确检验和区间。核对原件、释放锁并确认无残留实验进程。普通推送，开或更新指向 main 的研究 PR，附完整 SHA 与 CI 状态，禁止自行合并。即使硬停或 CI 在截止时仍未结束，也要按时提交已知结果和待核项。
