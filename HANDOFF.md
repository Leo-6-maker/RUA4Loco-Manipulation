# RUA 研究快照 · SYS0-R34 终版

2026-12-26 · [跨账号交接与后续更新](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/main/HANDOFF.md) · [原始提交](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/16d58043c920a9d83d7629c7e8a712540fb0acad) · [开发分支](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/research/sys0-r34-decision)

此分支保留 R34 终版的全部研究源码、协议、图表与结果。交接维护只更新说明、CI 和独立计数脚本。可在此审查封存结果，新研究从已核准的研究提交另开工作树。

## 第一次打开

在仓库根目录运行 `python3 -I -B scripts/check_r34_ledgers.py`。使用 Python 3.11 标准库即可，无需 ROS、MuJoCo 或 XR。完整单测需要 Git 历史，请保留完整克隆。新脚本按协议摘要、情景配对、既有标签和 XR 汇总进行检查。原始物理轨迹复算另需本机资产，见 [复现条件](research/r34/REPRODUCE.md)。

| 模拟观测 | B1 交付 / 正确拒绝 | H1 交付 / 正确拒绝 | B1 / H1 综合正确 |
|---|---|---|---|
| 真值，64 个配对情景 | 48/48 · 8/16 | 48/48 · 16/16 | 56/64 · 64/64 |
| 噪声、延迟与丢帧，48 个配对情景 | 31/36 · 6/12 | 25/36 · 11/12 | 37/48 · 36/48 |
| 90° L 型工位真值，20 个配对情景 | 10/10 · 5/10 | 10/10 · 10/10 | 15/20 · 20/20 |

B1 和 H1 共用 G1 技能。真值组与 L 型组的净胜全部来自超时拒绝。带噪组优先看 F3、F4、F6 的反例和 F7 的拒绝。deployable 为模拟观测。404 条记录含 256 条四组真值、96 条双组带噪、40 条 L 型及 12 条 Direct/XR，其中 Direct/XR 包含三对同步、两对异步与两次 XR 撤销。

## 证据与代码

1. [预注册协议](research/r34/PROTOCOL34.md) · [终版报告](reports/SYS0_R34.md) · [R32/R33 复核](research/r34/AUDIT_R32_R33.md)
2. [真值 CSV](research/r34/results/confirm34_oracle_ledger.csv) · [带噪 CSV](research/r34/results/confirm34_deployable_ledger.csv) · [汇总与构建记录](research/r34/results/)
3. [决策与技能](research/r34/policies34.py) · [观测和运行环境](research/r34/common34.py) · [独立评分](research/r34/evaluator34.py) · [原始轨迹核验入口](research/r34/verify_r34_independent.py)
4. [R33 移动策略](research/r33/harness_mobile33.py) · [物理侧](research/r33/testbed/plant33.cpp) · [臂端求解](research/r33/testbed/solver33.cpp) · [核心适配器](src/rua/backends/go2x5_socket.py)
5. [R31](reports/SYS0_R31.md) · [R32](reports/SYS0_R32.md) · [R33](reports/SYS0_R33.md) · [早期 R33 交接原文](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5536db9b8805a9af9294975ee891f6697ef6140e/HANDOFF.md)
6. [L 型账本](research/r34/results/confirm34_lstation_ledger.csv) · [Direct/XR 记录](research/r34/results/xr_paired34_summary.json) · [图表](research/r34/results/figures/) · [下一步](NEXT.md)

历史复现说明包含本机专用路径。远端提供汇总和代码，完整原始日志、权重与外部控制栈保留在实验环境。全部结果限于仿真。
