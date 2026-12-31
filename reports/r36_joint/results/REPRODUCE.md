# R36 J1 复算与封存说明

[主报告](REPORT.md) · [机制与反例](MECHANISMS.md) · [原件指纹表](evidence/raw_index.csv) · [运行绑定与现场信息](evidence/provenance.json) · [复算源码](../../../research/r36_j1_results/)

**只允许离线读取。** 这一批在第 22 格触发原生桌碰保护。许可已经消费，不能继续、替换、重启或通过旧入口重新申请。同一原始分配仍有 138 格未执行。以下步骤没有启动器、签发、消费、覆盖原件或物理重放操作。

## 1　从固定提交追到实际进程

原机 WSL2，联合分支 `integration/r36-joint`。接续 72916f10 后已经存在的 `3645c7819cbb64d9563543cbed85f516515f9d12`。B 为祖先，A 的必要文件只读按 Git blob 和原字节提取，未合并 A 或 main。主审 [R36_NIGHT](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/34134040553ef248398bae335af6165c7078a038/docs/plans/R36_NIGHT.md) 和[许可原件](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/34134040553ef248398bae335af6165c7078a038/reports/audit_r36/J1_CONDITIONAL.json)共同约束本批。准确执行版为 E。Q 的父提交只有 E，全部修改为八份证据及一份绑定，采集时远端联合头为 Q。后续报告提交仅供复算。

| 版本 | 完整 Git SHA | 启动时核过的 GitHub push CI |
|---|---|---|
| M 主审 | `34134040553ef248398bae335af6165c7078a038` | [51963292972](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51963292972) 成功 |
| A 真实 H2 v2 | `a614740bacc8ec641f329bbf538db3e7d5f4ccd5` | [51961161281](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51961161281) 成功 |
| B 公共路径 | `d98116924d6a40409aaf771e6c9e65cf9da667de` | [51960201049](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51960201049) 第 2 次成功 |
| E 执行 | `641cb64f34b5495aa064413d1d08fbabdb8294a4` | [51968582820](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51968582820) 成功 |
| Q 验收 | `686c2040e73bca95d0be435ac08a90ee9d55b1c9` | [51969367452](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51969367452) 成功 |

从洁净 detached E 调用 M 原版入口，沿用 B 的 `authority.py`、`allocation.py`、票据、独占标记和共享锁。没有构造 v1 批准文件。E 的[执行锁](../execution_lock.json)记录原始设计、准确依赖及唯一历史命令。禁止重新调用历史命令。下列命令只读 Git 和摘要，可在带齐这些对象的完整仓库运行。

~~~bash
set -euo pipefail
M=34134040553ef248398bae335af6165c7078a038
A=a614740bacc8ec641f329bbf538db3e7d5f4ccd5
B=d98116924d6a40409aaf771e6c9e65cf9da667de
E=641cb64f34b5495aa064413d1d08fbabdb8294a4
Q=686c2040e73bca95d0be435ac08a90ee9d55b1c9
test "$(git show -s --format=%P "$Q")" = "$E"
git merge-base --is-ancestor "$B" "$E"
git diff --name-status "$E" "$Q"
git diff --exit-code "$M" "$E" -- scripts/r36_j1_gate.py
git diff --exit-code "$B" "$E" -- research/r36b/g1/authority.py research/r36b/allocation.py
git diff --exit-code "$A" "$E" -- research/r36a/g1/{selector_h2_v2,contract_v2}.py reports/r36a/g1/{inputs,expected,params_v2}.json
git show "$M:reports/audit_r36/J1_CONDITIONAL.json" | sha256sum
git show "$E:reports/r36_joint/execution_lock.json" | sha256sum
git show "$Q:reports/r36_joint/acceptance/binding.json" | sha256sum
~~~

### 八组联合验收

[Q 绑定](../acceptance/binding.json)列出组摘要及许可计数。每项记录有来源、命令或原始投影。以下八项全部通过，才允许在 E 采集。早期 B 占位选择器结果没有抵扣。

| 组 | 复算结论 |
|---|---|
| [sources](../acceptance/sources.json) | 核 A 终版、B 原件和历史。A3 8 格不依赖旧的常量翻转字段，重判 0 个翻转，原两种 H1 状态均选择 ARM。B4.3 十二格和 G3 F2 一格有四格 busy 失格，十三格旧调用方签收均缺，保留未知 |
| [parity](../acceptance/parity.json) | 终版 FX01–05 的 B1/H1 10/10 逐拍匹配，H2 5/5。FX03 含最后增加的 7 拍。前 3 例 H2 在 2629、2055、2307 拍开爪，后两例在 2740、3000 拍交权。五臂 160 格、四层、原顺序与脚本完整。H1、H2 各 32 对在首次仲裁分歧前匹配 |
| [h2](../acceptance/h2.json) | 真实共同视图调用终版选择器，D2 和 D3 可达。R34 可见前缀 F3 s0、F6 s1、F3 s2 分别在 2538、3706、2237 拍由非空移动变为空，F1 s2 在 1840 拍由夹爪变为移动。分歧后不计成物理救回 |
| [xr](../acceptance/xr.json) | 主环境 35 个真实 SDK 无 plant 隔离会话，103 个请求、99 个实际发送、252 项负向重放。另 35 次 Nehalem 仅作数值诊断，对照 2110 个候选的记录有 12 处标量差、最大 1 ULP，未变更序列。含起始、放置、竞争与撤权 |
| [blind](../acceptance/blind.json) | 22 个终态案例，含交付正控与非 EOF、丢 ACK、缺记录、保护、错目标、短窗、跨任务及重复命令等负控。匿名物理先封存，后做执行结算。真实保护收口缺项另见本批 [incident](evidence/incident.json) |
| [controls](../acceptance/controls.json) | 25 ms 本体门、100 ms 反馈停更、4198–4201、45 拍忙、首次驱动和代理、F4 更新及下一次闭爪边界均复检。SL 配置 210 步，脚本实际预计覆盖 209 步，未改脚本，实际批次未到 SL |
| [host](../acceptance/host.json) | 临时证明测试锁继承、原子消费、重复拒绝、时限、挂起、异常封存和生产凭证尺寸。真实原机资源、用户、干净检出与 GitHub 精确版本在锁内再查 |
| [independent](../acceptance/independent.json) | `joint_readonly` 独立只读子任务，从 E 完整导出核字节，另算五个 FX、两条 45 拍压力流、七个几何、过期事务、F4、缺终态及真实历史首差。脚本和输入摘要可追溯。该证据来自独立计算，未冒称 agy 或外部同行签字 |

E 原机 A 独立回归 24 通过，联合与 B 相关 185 通过，完整 1610 通过、7 跳过。分别跳过外部原生 MJCF 未启用、参数集空、R10 固定输入或规划器缺少三项、R11 输入与轨迹各一项。Ruff、R34 的 404 条和 E001 的 90 个 mock 通过。E、Q 的远端各 1608 通过、9 跳过，CI 默认简表未列各跳过原因。CI 的通用 headless 环境检查和 mock 均不计作 J1 数据。不同命令的重叠测试不相加。

### 时钟、资源和数值环境

- WSL2 x86-64，Python 3.11.18，NumPy 2.2.6，OpenBLAS 0.3.29，SkylakeX，OMP 与 BLAS 各一线程。锁含 1442 项源文件、11 个冻结资产、30 个缓存文件及 35 项 ELF 依赖。实际 SDK 使用 1123 文件稀疏档案，版本自报 `6865484ca739228f814a6a1485e0d66db23846c5`。归档指纹 `0caf81ea6931dc8dbb6611bca34296f0698f37a0d687cf17985a4e354c884a68` 可核对，不能据此证明完整上游 Git 历史。
- 锁内可用 CPU 8 个，1 分钟负载约 0.174，可用内存 20,062,703,616 字节。B3 和 B4.3 的历史单格峰值分别为 19,613,253 和 19,651,352 字节。用四倍历史峰值加缓存与 96 MiB 取大，乘两份和 160 格，另留 8 GiB，共 40,802,189,312 字节。WSL 和底层存储分别至少有 946,479,034,368 和 106,727,972,864 字节可用。
- 单协调器、串行、继承同一锁 FD。独立父进程以墙钟、单调钟和含休眠时钟取先到者，并与 GitHub HTTPS 时间交叉检查。首格前预留采集 9600 s、分析 2700 s。每格看守上限 150 s，绝对截止前另留 45 s 收拢，分级取消、排空和隔离进程组停止。监督期间记录的最大绝对漂移低于 0.088 ms，未触发时钟、超时或失锁停止。

## 2　唯一许可与异常时间线

时间均为 2026-12-26 北京时间。毫秒位截取自监督日志、占用记录和复核材料。物理步以每个任务自己的起点计时，不能与墙钟直接相加。

| 北京时间 | 事件 |
|---|---|
| 23:34 | 原机保存[补充测量口径](MEASURES.md)，在消费前已留摘要，事后随报告公开。它没有预注册第 22 格的机制假设 |
| 23:39:30.998 | 洁净 detached E 在锁外完成一次完整只读预检 |
| 23:40:24.059 | 共享锁内重核 Git 版本、五个 push CI、原件、时钟、隔离、资源和独立验收 |
| 23:40:24.915 | `r36-j1-pilot32-v1` 独占消费，原标记 1579 字节，只读原位保留 |
| 23:40:26.017 | 第一格 P01 · 01 进程启动。原 160 格分配已先行保存 |
| 23:58:36.753 | 第 21 格 P05 · 11 通过封存后独立复查 |
| 23:58:37.728 | 第 22 格 P05 · 01 启动。任务相对 37.766 秒触发桌碰，物理子进程退出码 2 |
| 23:59:21.809 | 保存第 22 格已有物理、命令及异常原件 |
| 23:59:21.810 | 第 22 格复核拒绝下一格。物理违规已确认，执行关联另报 `unbound termination` |
| 23:59:21.830 | 外层监督记录 `stop and retain evidence`，协调器非零退出。无第 23 格，无补跑，无剩余许可 |

总计 22 次 begin、22 次进程启动、22 次逐格封存及复核，21 次正常完成和重读，1 次保护后保留原件。公开表保留第 22 格所有未知项。停批时共享锁已释放，自有采集进程退出。没有改动原记录、冻结控制器、真机、安装版 ROS 或并行工作树。

### 原件摘要

原机保留原批目录及经逐字节比较的私有副本。占用标记仍在原位，未复制进交付目录。原批目录有 1362 个文件、573,815,912 字节。[全量索引](evidence/raw_index.csv)给出相对路径、字节数和原文件 SHA-256，包括缓存。正式批封存清单覆盖 70 个顶层条目，逐格封存清单合计 631 项。另一套独立程序排除两份宿主权限与预检记录后核对 68 项顶层记录，主程序另查完整绑定。私有权重、动态库、大轨迹、令牌和本机绝对路径均不随公共报告发布。

| 对象 | 原字节 SHA-256 |
|---|---|
| M 条件许可 | `82f105b75fa2f85cb3bcd6b39440ab2b61a2d22bbec3c33e2cfcef85d0a86e20` |
| M 与 E 的入口 | `eed2d6c2a2755de2653a7a63fe2b33c73d037ab244be55464dab9d5c04bd6e97` |
| [分配原件](../../r36b/inputs/PILOT32.csv) | `41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a` |
| E 执行锁 | `78d6d4687c16398d845f2b6b020cb0507bbd97def8ac41e4230b38f131d895cb` |
| Q 绑定 | `ada4770b58e159644df220db9a630bdd0442d1ffdde9106e84d4cce66fb925ee` |
| 补充测量口径 | `15678a7b6aab441a7ce591225abcf16d59c1d55cba5471841e2c7586f6ac5caf` |
| 已消费标记 | `21ad0e63981ca0f8b8fb446d345bfa166f6d77888ed50fd7bbdaf48bc5d3ca6b` |
| 监督日志 | `de51e844973aea709a2ec02acc425393189b340e631ae9a35b24988b453d472b` |
| 原始 batch-seal.json | `50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182` |
| 全量 raw_index.csv | `60e29c781286074a0e71fd33a2f8ebc28bcde13f7dac33bda8f1b14b841a7091` |
| 独立物理复算 independent.json | `96eec477ac5f6bd10ebf8be2630a6f94f49db565aa46994607d3418fbbe9b3b9` |
| 逐格 ledger.csv | `42ad4394b29bab24d4610a5805c8c04a291d50820175848cf5017072e5346a55` |
| 逐区组 paired.csv | `445f897e994191bba2c6d890aecf6c8ec144f3b48b03e97b58ee971b95104d0d` |

## 3　公开账本复算

在结果提交或保留目录结构的解包根目录运行。只需要 Python 3.11 及以上的标准库。保留文件原始 LF 行尾。不要在表格软件中另存原 CSV。`arm` 须按文本导入，尤其是 `00` 和 `01`。CSV 用 NA 表示未知，布尔值为 0 / 1。JSON 保留原始类型，未启动格有些列省略。

~~~bash
P=reports/r36_joint/results
sha256sum --check --quiet "$P/SOURCES.sha256"
(cd "$P" && sha256sum --check --quiet SHA256SUMS)
python -S -B -m research.r36_j1_results.recount
~~~

Windows 也可直接运行 `py -3.12 -X utf8 -S -B -m research.r36_j1_results.recount`。程序自行校验两份清单，按原 CSV 重建 160 格顺序、身份与种子，再核原件索引、独立判定、[逐格表](evidence/ledger.json)、全部配对和敏感性表、发送与撤回、H2 视龄、支撑混淆表、写前余量和历史对照。[源码清单](SOURCES.sha256)相对仓库根，[成果清单](SHA256SUMS)相对此目录。核准摘要仍应以实际 Git 提交为锚。公开复算不需要外部网络，不能验证未公开的逐帧物理原件。

期望五臂已启动数为 4、4、4、5、5，交付数 4、4、4、4、5，完整验收数 3、3、3、4、5，签收数 4、4、4、4、5。唯一非平的实测主对照是 11 − 01 的 1 胜 4 平。最后显示 `STOPPED / 22 sealed / 138 not started / reduced data only`。

## 4　原机原件复算

完整仓库保留 M/A/B/E/Q 对象及结果提交。使用原机项目的 .venv、历史档案、原目标、原物理量与同一数值环境。下列七个只读环境变量须指向原先的文件或目录。原机交接副本另附本地路径。任何原件缺失或摘要不一致都应停止核验，不得用新试验补齐。

| 变量 | 指向 |
|---|---|
| RAW | J1 的 `r36-j1-pilot32-v1`，包含原分配和批封存 |
| WATCH | 监督器的 `watch-641.log` |
| SPENT | 原位 `r36-j1-pilot32-v1.spent` 文件，只读 |
| R34 | 原 SYS0-R34 输出根，含 `cache_template`、确认组及 XR 历史 |
| B3、G3、B43 | 原 R35 三个独立已封存的实验输出根 |

~~~bash
set -euo pipefail
export RAW WATCH SPENT R34 B3 G3 B43
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
bash research/r36_j1_results/reproduce.sh
~~~

[完整脚本](../../../research/r36_j1_results/reproduce.sh)仅在系统临时目录独占创建新输出，不写原路径。先按匿名物理记录复算，再核执行、回执、时间监督和封存。随后读取历史、重建策略可见前缀和原始反馈，生成图表。脚本末尾将全部 36 个公开证据文件、交互 HTML 和两份 SVG 与本次归档逐字节比较。原机已经验证完全一致。最后一行应为 `Exact evidence and visual match. Original archive unchanged.`

三份独立程序用单独解释器运行。需要分别检查时可单独执行以下命令。它们不读本报告的结论或作者生成的表。

~~~bash
set -euo pipefail
D=research/r36_j1_results/review
F=reports/r36_joint/results/evidence
P=.venv/bin/python
"$P" -I -B "$D/independent_recount.py" "$RAW" --repo "$PWD" | cmp - "$F/independent.json"
"$P" -I -B "$D/geometry.py" "$RAW" "$PWD/research/r34" | cmp - "$F/geometry.json"
"$P" -I -B "$D/readonly_stop.py" "$RAW" | cmp - "$F/terminal_review.txt"
~~~

[第二套复算](evidence/independent.json)先按步重建物理，再查执行，最后与封存裁判核对。21 份完整复读的命令数为 2354，保护格另核原始 110 包。与主复算的实际启动、主终点、可信声明及完整验收一致。独立程序另用行走或宽限期内双垫夹持、无支撑、高度达标并跨 y=0.45 m 作辅助携物见证，得到 22/22。主报告另查位移、持续接触和进入 B 桌投影，结果同为 22/22。两套携物定义不要混为同一项测量。几何检查只读取静态 XML 和姿态。三项均未重新积分。

## 5　按问题定位材料

| 复核问题 | 直接材料 |
|---|---|
| 每个分配位置发生了什么 | [ledger.csv](evidence/ledger.csv) 按 order 排序，run_id 为原目录索引。分配、启动、完成、缺窗、获证和剩余格各自有列 |
| 区组内谁赢，缺失如何处理 | [paired.csv](evidence/paired.csv) 覆盖 32 区组 × 7 个对照 × 11 项指标。credit 为已获证差，known 标记各项是否齐全，physical_delta 是该行指标的实测差。lo、hi 是未知项取值的精确界。[汇总](evidence/summary.json)与[分层及删模板敏感性](evidence/sensitivity.csv)分列 |
| 第一次在何处改变行为 | [首差](evidence/first_differences.csv)、[同前缀替代策略](evidence/shadow.csv)、[状态切换](evidence/phases.csv)、[所有命令](evidence/commands.csv)。空提议、撤回、已写、接收、驱动和可能作用分别对齐 |
| 实际接触、重抓和稳定如何判定 | [抓放链](evidence/attempts.csv)、[实际扰动](evidence/disturbances.csv)、[所有合格窗口](evidence/windows.csv)、[主动放手](evidence/release_support.csv)、[原始稳定源](evidence/stable_sources.csv)、[支撑代理](evidence/support_proxy.csv) |
| H2 的实际选项和时钟 | [选择器](evidence/selector.csv)、[可见字段与时钟](evidence/clock_sources.csv)、[额外源龄敏感性](evidence/age_sensitivity.csv)。总源龄与沿用龄分别保留 |
| 上行指令为何仍有风险 | [放置段](evidence/placements.csv)、[策略当时所见](evidence/placement_view.csv)、[求解器参考](evidence/reference.csv)、[门前摘要](evidence/prewrite.csv)、[逐拍可用余量](evidence/descent_checks.csv)、[夹持与脱垫比较](evidence/rise_checks.csv) |
| 哪些旧档可以反驳单一判据 | [历史来源](evidence/history_sources.csv)、[历史首撤臂](evidence/history_retraction.csv)、[可见前缀](evidence/history_checks.csv)、[组别汇总](evidence/history_summary.json)。历史数据只用于反例 |
| 如何检查画面与原始事件 | [离线互动页](index.html)、[接触时序](contacts.svg)、[支撑时序](support.svg)、[碰撞几何](evidence/geometry.json) |

### 回放的采样边界

将 `index.html` 保存到本机，用现代桌面浏览器直接打开，不需要网络或本地服务。可在第 22、21、19 格之间切换，从任务起点或按末次撤臂对齐。可跳至候选风险、重新接触、重抓、放手、脱垫、实际撤臂、最后姿态和对照。账本支持筛选与下载。手机窄屏与桌面版都做过交互检查。

三组画面分别含 619、762、769 个选定关键帧。只显示实测姿态和由记录关节作前向运动学得到的几何，缺失腿关节不绘制步态。将原始第 k 行的 TCP、臂部和接触，与第 k−1 行的底座和物体、第 k−2 行的夹爪位置对齐。抽取前核对正向运动学与已记录位姿，位置残差 <10⁻¹¹ m。一般段按 100 ms 抽取，在关键事件和撤臂段加密至 2 ms。帧间显示上一实测帧。第 22 格可视姿态在 37.764 s 截止，37.766 s 仅有报警事件。末窗评分使用全部原始 2 ms 步，不从网页倒推。

### 结果代码回归

在完整仓库及受支持的开发环境执行。测试使用内存合成数据、公开记录和已有 CPU 测试，不设置外部仿真选择开关。

~~~bash
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -I -B scripts/check_r34_ledgers.py
uv run --locked pytest -q -rs tests/r36_j1_results
uv run --locked pytest -q -rs
~~~

本批结果代码的本机 Ruff 和 404 条历史账本通过，针对性测试 14 通过。挂载原 B1 档案时全库 1623 通过、8 跳过，同时指定只读 B3 原件（将变量 `RUA_B4_PREFIX_B3` 设为上述 `B3` 目录）后全库 1624 通过、7 跳过。后者跳过项与 E 的本机结果相同。两次回归是不同的档案覆盖范围，不能相加。

如需核对结果提交，在仓库根执行 `git log -1 --format=%H -- reports/r36_joint/results/evidence/ledger.csv`。当前执行许可从未授予任何后续结果版本。结果分支和开发回归均不得用作第二次试验的许可。

### 检查 P05 两臂的外生抽样

账本里的 `exogenous_sha256` 覆盖实际到达的非保护帧。P01–P04 每臂均有 4260 帧，包含 60 拍排空，同区组摘要相同。P05 第 21 格 4260 帧，第 22 格仅 3777 帧，不能直接比较长短不同的摘要。截到共同的 3777 拍时，原件中的源拍、间隔、沿用龄和丢失位逐项相同，均有 209 次丢帧。用下列固定 NumPy 环境的离线程序从分配种子重建抽样，两个长度的摘要都与原账本对应。末个区组的共同前缀为 `a7268d24db267467374a76d23bb4dcb99f9f09737d9c8ae35bd983c981bd3fd1`。真实状态、可选反馈拍以及事件触发时间仍会随各自轨迹而异。

~~~bash
.venv/bin/python -B - <<'PY'
from pathlib import Path
import hashlib, json
import numpy as np

root = Path("reports/r36_joint/results/evidence")
obs = [r for r in json.loads((root/"ledger.json").read_bytes()) if r["started"]]
for block in sorted({x["block_id"] for x in obs}):
    rows = [x for x in obs if x["block_id"] == block]
    assert len({(x["phase"], x["shift"], x["vision_seed"], x["xr_added_ms"]) for x in rows}) == 1
    rng = np.random.Generator(np.random.PCG64(rows[0]["vision_seed"]))
    tape = np.empty((max(x["frames"] for x in rows), 11), dtype="<f8")
    for i, a in enumerate(tape):
        a[:10] = rng.standard_normal(10)*[.0025,.0025,.0015,.004,.004,.004,.015,.015,.015,.015]
        a[10] = rng.random() if i >= 3 else -1.0
    for x in rows:
        assert hashlib.sha256(tape[:x["frames"]].tobytes()).hexdigest() == x["exogenous_sha256"]
        assert sum(tape[3:x["frames"],10] < .05) == x["dropped_frames"]
    n = min(x["frames"] for x in rows)
    print(block, len(rows), n, hashlib.sha256(tape[:n].tobytes()).hexdigest())
PY
~~~
