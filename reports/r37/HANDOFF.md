# R37｜交接给独立主审

**本轮已结束。D、V 两张票各消费一次，全局 STOP 有效。不得恢复、补跑、发新票或续跑 R36。** 独立分支 `research/r37-progress-codex`，唯一操作者 Codex。没有改写 main、修改原控制器、重写历史结论、启动安装版 ROS 或接入硬件。物理运行仅限隔离的公共异步 XR + testbed34 MuJoCo。旧分支和未提交工作保持原状。合并及新研究授权归主审。

[中文研究报告](REPORT.md) · [物理机制](MECHANISM.md) · [旧样本反证](historical/README.md) · [逐格总账](ledger.csv) · [配对](paired.csv) · [首差](first_differences.csv) · [例外](exceptions.csv) · [复算命令](REPRODUCE.md) · [原始帧复核](G4.md) · [校验索引](manifest.json) · [核查记录](validation.json)

## 关键结论

|阶段|全分配 / 启动 / 正常 / 未启|C0 / C1 / C2 / C3 已证交付兼实退|已知物理失败 / 未知|判读|
|---|---:|---:|---:|---|
|D|32 / 32 / 32 / 0|5 / 4 / 6 / 5|0 / 12|C3 修改 2 个任务的动作。1 个被简单规则复现，另 1 个仅余 80 ms 声明余量|
|V|96 / 17 / 16 / 79|3 / 3 / 3 / 3|1 / 83|已运行的 16 个正常任务没有额外放置干预。第 17 格在首次抓取阶段触发原生保护|

独立 42 秒交付没有被任一组的验收补分。D 与 V 的可信按时声明、完整验收、签收的成功结算均分别为 20 和 12。全部结算签收分别为 32 和 17，包含短拒绝和保护。两批实际接收命令 3,620 和 1,729，直接首驱证据 944 和 416，其余是夹爪或步行代理。未发撤回 19 和 14。未证实 C3 胜过 C0、C1、C2。运行中没有无执行层的对照，也未证明策略等效。

## 版本与准确 push CI

均为完整 SHA。核对 GitHub 事件的仓库、分支、head_sha、工作流路径及结论。未对失败任务重发运行。

|角色|Git 提交|CI|
|---|---|---|
|M，主审授权| `0966b6017a98f16559a4295efe35fbfff68f886d` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52425160738)|
|H，唯一应用父线| `2c96a32a1418bb014a66586560719bb211b25f24` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51983846454)|
|D 执行 E| `f745ef91167a1109774c2d00bd3f9407a488bb01` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52433225457)|
|D 验收 Q| `223fb3af0fb6aded004a9891141073d3b2563087` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52433889284)|
|D 结果| `36c7526329cba0f3aeac6afdca16ff9b0c6a5199` |[失败，保留](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52438854762)|
|G2，保持 C3-A| `d4347b7611527a55f4495dc173f58c03f51fc854` |与 V 执行版同次推送|
|V 执行 E| `f61284a9623ca158092d3fa530c096a2f4e95315` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52439409586)|
|V 验收 Q| `ffef419d83a721606ed165b9e158b54b9f416be0` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52440006875)|
|V 不完整批次及结果| `b574e6536e0d50538ad8854d3b2463e5c6fe6c7f` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52442519723)|
|G4 进一步只读核查范围| `3cd28420bbd5b92d8641d2381be3cbf64de1c8f8` |与 G4 结果同次推送|
|G4 结果、代码与报告| `727e4c877560715357e73b3c37403b0067db6a72` |[通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52450917000)|

本交接、G4 独立二进制核验、最终核查记录和清单为末提交。末提交自身的 SHA 与 CI 在提交后才能取得，见本分支当前版本、[推送记录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/workflows/ci.yml?query=branch%3Aresearch%2Fr37-progress-codex)及会话终报。固定结果由上一行 G4 SHA 标识。复核本交接版可用 `git log -1 --format=%H -- reports/r37/manifest.json`，核对父提交与本页一致。

## 时钟、耗用和结束

所有时刻为 2026-12-29 UTC。北京时间加 8 小时，东京加 9 小时。用户首次启动为 **01:43:37 UTC，东京 10:43:37**。机器启动时钟的首个可测样本、含休眠计时和外推说明见 [G0](G0.md)。按绝对截止和含休眠经过时间取更早者。12:08:37 停新增格、12:13:37 前退出仿真、13:13:37 冻结、13:43:37 前结束。没有滚动延期。

|UTC|记录|
|---|---|
|02:34:23.771|锁内核实 M、D 的 E/Q 与九组证据，消费 D|
|02:34:25.814|D 第 1 格派发，按顺序串行运行|
|03:00:40.157|D 封存完成|
|03:00:50.211|D 监督返回 0，锁已释放|
|03:20:52.256|V 重新核实完整 D、G2、E/Q、九组证据，消费 V|
|03:20:54.502|V 第 1 格派发|
|03:34:08.010|V 第 16 格封存。随后 V05 第一臂第 17 格进入准备|
|03:34:11.821|第 17 格创建隔离进程|
|03:34:23.050|原生 table_collision 后 STOP 落盘|
|03:34:23.147|V 按不完整批次封存，17 个实际目录，最后一条不允许继续|
|03:34:25.909|外层返回 1，原生保护码 2，锁已释放。自此仅只读分析及提交|
|04:53:06|完成研究、原件重建与结束核对。之后仅提交、核验远端和交付|

已用预算为 D 的 32 格和 V 的 17 格。V 后续 79 格未启动且不可恢复。原生保护是科学试点结束原因。离线交付按任务书第 1 节在全部工作完成后提前收束，未用时间无额外试验权。最后一次时间核验和实际退出时刻在用户会话终报中记录。

## 证据链和失败记录

- [M 的 14 个文件](g0/M.sha256)及父提交 `34134040553ef248398bae335af6165c7078a038` 已核实。对 H 的更改全为新增。除计划指定的 6 个逐字节导入文件，新增均在本轮研究、测试、报告三处。两次 Q 都只有对应 E 一个父提交，各只新增 9 组验收与 1 份绑定。[D 绑定](acceptance/D/binding.json) · [V 绑定](acceptance/V/binding.json)
- G1 在[独立副本](review/PREFIX_REVIEW.md)还原 20 条历史策略前缀。每次放行前均另做真实 XR SDK 合成反馈回环 11 个，覆盖 0/40 ms、异常和边界。D 和 V 各经过锁定回归 1,655 和 1,660 项通过，各跳过 7 项，另核 R34 的 404 条、E001 和通用无头检查。见 [D](acceptance/D/independent.json)、[V](acceptance/V/independent.json)。行为摘要完全相同，修订 0 次。
- D 结果提交的额外 CI 在旧 R35b 的 `test_in_flight_orders[True-lost_ack]` 发生 `feedback_stalled`。原断言保留，本地聚焦检查五次均通过，主因仍未确认。见 [G2 原记录](G2.json)。M 及两批消费必需的 E/Q CI 在各次消费前全部成功。未以其他提交的通过替代该失败。
- 本轮结束回归在 Python 3.11.18 下通过 1,666 项、跳过 8 项。原件可选的 B3 用例单独设置原机输入后通过。其余 7 项依次为外部原生 MJCF 未启用、1 处空参数、3 项 R10 本地固定输入、2 项 R11 本地轨迹或固定输入。Ruff 和格式、公开 R34 404 条一致。早期离线导出中发现的列名、跨版本累加末位与依赖加载问题已记录并修正，未改原评分、标签或控制行为。
- 从 G4 的干净 Git 导出本地重新安装锁定环境，逐字节重建 112 份文件，另比对两份原监督记录。原件最终检查、共享锁无占用、实验进程清理和 GitHub CI 字段见 [validation.json](validation.json)。原有 R36 票据及 1,362 项校验保持不变。R37 原件由原用户在原机持有。外部可独立复算公开小表，完整轨迹、设备路径及控制资产不上传。

|保留对象|SHA-256|
|---|---|
|原条件许可| `f79de6d2432626c647512e487908ac034a759121ff3f6e072e2b7b736d462244` |
|本次会话| `0f699d9e9c5294d60848f48d24ceca5ee9c6e57fc828d61910799b95a723c4d4` |
|D 消费| `1a9bc5d071cf24de3130ab31dff1647a2e9c125ca86fb97437f331ecdc3c8683` |
|D 完整批封| `f8b7b86b2b2d18dba8c1f74cfbca3df2665cf8a23ebb239e7dfce3b5999548c2` |
|V 消费| `0610c914e954dfbafc151b5b1fe9490a55d3ea5ded686108ad718f088f9229ae` |
|V 不完整批封| `a9bfdf603d2a677f06d9f2c1daea7e0b52bc41907a94346feb9c4537dad9278a` |
|STOP| `6eddd15fa7536783f66349e84b2c0fb523294225756f1a531a2bb1c7ee6e3a0b` |

[D 原件索引](D/raw_index.csv)和[V 原件索引](V/raw_index.csv)用相对名称和 SHA-256 定位。D 的 [监督记录](D/watch.jsonl)与 V 的[监督记录](V/watch.jsonl)分别结束于已归还的共享锁。没有删除或解锁任何历史封存。
