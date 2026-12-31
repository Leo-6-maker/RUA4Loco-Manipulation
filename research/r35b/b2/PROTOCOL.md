# B2 · G3 同步保真预登记

主审任务来自 [固定 main](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e2156d9f18ea5fc6740f3489d0185a31cc163cec/NEXT.md#joint-g3)。B 从 `3e1ef948f1b02eaeb658642f348551ee163fccc4` 追加。此版本只做 CPU 检查。启动权限、A1 输入 SHA、B1 运行器 SHA、联合提交和映射摘要均待主审。执行者不得用诊断参数自行解锁。

## 预检与角色

从仓库根执行。第一条只需标准库，第二条沿用项目测试环境。第三条预期退出 1。

```bash
python3 -I -B research/r35b/b2/check.py
.venv/bin/python -m pytest -q tests/r35b/test_b2_joint.py
python3 -I -B research/r35b/b2/check.py --launch
```

`provider.provider(request)` 是研究直连与公共 Direct、XR 共用的原 H1 工厂。它校验原 R34 两份源码，固定 G1、平行工位、4200 tick、3 次恢复。实际决策只读取登记目标和当前帧。工厂不加载 A 文件、扰动、裁判或矩阵。只有仿真器可获得事件脚本。四行 F7 来自冻结的 [R34 定义](../../r34/dev_calibrate34.py) 及 [确认轮场景](../../r34/run_confirm34.py) 的原始第 0 组。主审确认的 A 输入必须与其一致。策略绝不接收历史指令、标签或 v1 摘要。

新整合树需要主审先锁定 A1、B1、允许导入的四个文件及映射、运行器依赖和已审版本。只读导入后，记录整合 SHA 再申请运行决定。联调入口只能运行 R0，同步、零外加延时，保留原保护与 B1 结算。B3 仲裁、A2、延长 HOLD、L 工位和感知噪声不在本组。每格只启动一次，Codex 独占整棵进程树的共享锁并检查旧实验，独立缓存、隔离网络和设备、全新输出。顺序为 F1、F2、F8、F7，每组依次研究直连、Direct、XR。每组三对全部比较，先解释首个同步差异再推进。缺失、错误归属、越权、错误验收、重复未决写、绕过保护均停止受影响路径并保留失败。

## A v2 对接边界

以下仅为 **B 侧候选映射**，不预设 A 的文件结构或真实数据。独立复核可执行以下只读命令。没有获准映射时，这些参数只产生诊断结果，不授予联调资格。

```bash
python3 -I -B research/r35b/b2/check.py --bundle "$V2_DIR" --review "$B_MAP"
python3 -I -B research/r35b/b2/check.py --bundle "$V2_DIR" --review "$B_MAP" --runs "$RUN_ROOT"
```

- `B_MAP` 包含完整 `a_sha`、`b_sha`、`integration_sha`、`matrix_sha256`、`files`、`selectors`、`trace_columns`。文件摘要以原始字节计算。`files` 仅含 contract.json、inputs.json、judge.json、trace_hashes.csv。主审需在映射之外锁定映射自身及来源，命令行提交的摘要无法替代这项决定。
- `selectors` 中路径是对象键或数组下标组成的非空列表。contract 提取整数 version=2。inputs 提取 opaque_id、script、goal_xy、phase、shift、seed、layout、obs_mode、arm、scene_sha256。judge 提取 judge_id、reason、origin_step、tick、step、hold_steps、remaining、estimate。缺省值与静默格式变换一概拒绝。A 有额外字段时不会将其投影给策略。
- `trace_columns` 把 id、stream、start、end、columns、count、order、sha256 映射成四号文件的具体表头。绝对步半开，双精度小端行序拼接，order 记 `<f8`。必须有物理状态 [5750,21435) 与 [21435,21555) 列 0:63，控制 [5750,21435) 列 0:3 与 4:24。控制时钟以 400 Hz 匹配。不能用延长尾段摘要替代原 120 步，也不比较 A 与 R34 在 HOLD 中语义不同的控制目标列。跨 A/B 若仅有摘要，失配定位到截段，逐帧首差仍需双方原机只读原始记录。
- 当前没有 A v2 实物。遇到字段语义、掩码、切片或不可用命令与候选映射不兼容，保留缺失并交主审调整版本。禁止从四舍五入事件还原命令。模拟映射仅在测试临时目录创建。

## 运行档案与比较

以 [matrix.json](matrix.json) 的不透出任务类别的 run_id 命名外部目录。根目录 `runs.json` 逐项列出 run_id、cold_start、start_ns、end_ns 和 seal。seal 是该目录 hashes.json 原始摘要。序号、顺序、独立启动和串行边界都要检查。每格保存原 G2 档案结构，inputs.json 另写矩阵单格字段、fixed、sha、dirty、matrix_sha256、review_sha256、dist、judge、assets、scheduler。review_sha256 使用有序紧凑 JSON 的 SHA256。公共路径另存 B1 的 binding.json 与 settlement.json。结果要保存每条完整回执、实际发送时钟、XR 终态及新鲜来源。原始凭据禁止公开。

先从状态与控制逐帧复算保护、抓持、首次应用和支撑，再读策略结果。四个时间点分别记录提议、写前最新帧、接收、首次应用。tick 4200 不允许还有新运动。原语和事件按有序 ID、内容、会话、owner、写前 epoch 与动作后 epoch 核对。公共接口另比对 B1 任务、会话、来源、程序版本、请求和回执摘要。行走和指夹沿用证据等级，间接推断单列。

同组每对比较七个流，起点为绝对物理步 5750。保留文件原始 SHA256，规范摘要排除 feed 的生产时钟和到达时钟、决策的到达与决策时钟、事件的 mono_ns、控制列 3 和状态列 63。策略列 8 必须已清零。二进制保留其余字段原始 IEEE 字节，文本按原表头顺序用 NUL 隔列、LF 隔行。markers 另核 END。差异报告首步、首列、行数及数值最大绝对差，字符串差异仅比内容。F1、F2、F8 另核对 G2 原同步参考状态摘要。保真和每格验收分开计。

- 交付六格逐帧检查物理相对步 [20900,21000) 和声明 t 的 [5t−100,5t)，此前已有双指抓持、脱离支撑并抬至 580 mm。每帧 B 桌支撑，无指垫接触，水平误差 ≤15 mm，速率 <15 mm/s。声明 t≤4200。F2 另核第 2409 tick 的重抓决定。
- F8 三格检查实际触地、拒绝理由、无成功声明、交权、短 HOLD 与末段支撑。
- C34 F7 s0 三格单列 time_refusal。核对 tick 3137、步 21435、余时 10.63 s、估时 10.8 s、D3 理由、全过程未触地、B 桌支撑、未夹持、无成功和 120 个原版 HOLD 步。时间拒绝只能证明该规则的复现，无法据此推断物理上不可恢复。
- 短 HOLD 的 42 s 窗记为空，不借用早停前末窗。全组通过需要 12 对等价、12 格目标与回执全过且无红线。CPU 运行、缺失和任何诊断输入都不能升级为联调通过。


B1.2 复核候选为 e708328fb5c653c1195031ba929bbcaee2b68937。公共结算的 scheduler 必须是 R0。逐 ID 复查写入门的时钟、所有者、代次、零帧差与真值采集年龄。非空撤回、外部撤权或缺失写前记录均无法授予同步保真。B1.2 的源文件摘要已加入清单，候审版本不授予启动资格。
