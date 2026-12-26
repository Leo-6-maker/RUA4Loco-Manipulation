# RUA 研究快照 · SYS0-R34 Stage 2

2026-12-26 · [跨账号交接与后续更新](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/main/HANDOFF.md) · [原始提交](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/5536db9b8805a9af9294975ee891f6697ef6140e) · [开发分支](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/research/sys0-r34-decision)

这个分支保留上述提交的应用、协议和已发布数据。交接层增加阅读入口和标准库复算工具，并对 L 型工位运行脚本做 Ruff 格式整理。原始实跑版本请按原提交及构建清单识别。这里不接收实验进程的写入。

## 第一次打开

从本分支根目录运行 `python3 -I -B scripts/check_r34_ledgers.py`。使用 Python 3.11 即可，无需安装 MuJoCo、启动 ROS、连接 XR 或读取私有路径。工具核对协议摘要、情景和方法的成对覆盖，并按照既有 CSV 标签重新计数。它不验证原始接触、驱动或轨迹。

| 模拟观测 | B1 交付 / 拒绝 | H1 交付 / 拒绝 | B1 / H1 综合正确 |
|---|---|---|---|
| 真值，64 个配对情景 | 48/48 · 8/16 | 48/48 · 16/16 | 56/64 · 64/64 |
| 噪声、延迟与丢帧，48 个配对情景 | 31/36 · 6/12 | 25/36 · 11/12 | 37/48 · 36/48 |

B 和 H 使用规则决策和状态/时间决策，后缀 1 表示相同的升级技能。真值组的 8 次净胜全部来自 F7。带噪组优先回看 F3、F4、F6 的反例和 F7 的拒绝。报告中的 deployable 是仿真观测模式。当前材料不支持实机部署、普遍安全或 H1 普遍提升交付率的结论。

## 证据与代码

1. [预注册协议](research/r34/PROTOCOL34.md) · [初步报告](reports/SYS0_R34_PRELIMINARY.md) · [R32/R33 复核](research/r34/AUDIT_R32_R33.md)
2. [真值 CSV](research/r34/results/confirm34_oracle_ledger.csv) · [带噪 CSV](research/r34/results/confirm34_deployable_ledger.csv) · [汇总与构建记录](research/r34/results/)
3. [决策与技能](research/r34/policies34.py) · [观测和运行环境](research/r34/common34.py) · [独立评分](research/r34/evaluator34.py) · [原始轨迹核验入口](research/r34/verify_r34_independent.py)
4. [R33 移动策略](research/r33/harness_mobile33.py) · [物理侧](research/r33/testbed/plant33.cpp) · [臂端求解](research/r33/testbed/solver33.cpp) · [核心适配器](src/rua/backends/go2x5_socket.py)
5. [R31](reports/SYS0_R31.md) · [R32](reports/SYS0_R32.md) · [R33](reports/SYS0_R33.md) · [早期 R33 交接原文](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/5536db9b8805a9af9294975ee891f6697ef6140e/HANDOFF.md)

Stage 3 在该提交仅有 [L 型工位](research/r34/run_lstation34.py) 与 [XR 配对](research/r34/run_xr_paired34.py) 的运行入口，不能登记为已完成。接续研究先检查开发分支和本机封存。历史文件可能有机器相关路径，实跑需要本地资产和有效权限。只读观察时请勿启动已有控制图、重复写入或重开历史批次。
