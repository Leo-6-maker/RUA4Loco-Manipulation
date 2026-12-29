# R36 J1 独立复审与 R37 的可检验假设

2026-12-29 · [联合研究结果](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c96a32a1418bb014a66586560719bb211b25f24/reports/r36_joint/results/REPORT.md) · [机制附录](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c96a32a1418bb014a66586560719bb211b25f24/reports/r36_joint/results/MECHANISMS.md) · [R37 计划](../docs/plans/R37_12H.md)

## 封存裁决

接受 `2c96a32a1418bb014a66586560719bb211b25f24` 作为保护早停的开发试点。J1 许可已消费，原生保护在第 22 格的 37.766 秒触发，原分配 160 格中 21 格交付、1 格判负、138 格未启动。21 个已知结算含 18 个完整验收与 3 个诚实失败，另一格缺正式终态。旧记录不补写，永不启动第 23 格。

公开包与固定提交核对了 45 项成果、57 项源码及输入、分配顺序和 2,464 条配对行。可在 H 的公开包运行 `python3 -S -B -m research.r36_j1_results.recount`。本主审未对私有原件重积分，控制器与完整原件的陈述以原机封存为限。

- 前四个完整区组 20/20 交付。P05 仅 11 胜 01，两者实际驱动于 70 ms 已不同，H2 在自身前缀上首次改变选择到 21.87 秒才发生。没有受控的独立救回证据。
- P02 在额外 40 ms 下两对同策略仲裁对照均改善验收，物理交付持平。拒忙本身会影响验收。11 的五次运行中，H2 改动与 R1 撤回同时出现 0 次，7 次 D3 全沿用 ARM。不能宣称联合干预提高物理可靠性。
- 第 21 格的二次放手前六个稳定源之间 26 帧全无桌面接触，最终交付。第 22 格对应放手在源、决定、写前、开爪、脱垫时均有桌面接触，随后桌碰。接触、承重、可安全撤离需分开测量。报警步碰撞体 ID 仍未知。

## 复算线索

[放置表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c96a32a1418bb014a66586560719bb211b25f24/reports/r36_joint/results/evidence/placements.csv)按 order、attempt 对齐[受理参考](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c96a32a1418bb014a66586560719bb211b25f24/reports/r36_joint/results/evidence/reference.csv)和[可见估计](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c96a32a1418bb014a66586560719bb211b25f24/reports/r36_joint/results/evidence/descent_checks.csv)，用 order、cid 连接。估计偏差为 proxy_margin_mm 减 up_target_margin_mm。39 段全部偏高，最小、中位、最大约为 1.678、14.431、18.730 mm。首下降实测 TCP 与旧参考起点差的中位数为 14.503 mm，撤臂写前至绑定期间 TCP 变化幅度均低于 0.139 mm。历史 44 段可算样本有 42 段偏高。不能用固定校正量当作保证。

第 22 格第二次放置首接触为 34.194 秒。1103–1108 总参考下降 94.857 mm，从 1103 绑定到开爪 TCP 只降 4.343 mm。以该拍高度不变并给满 140 mm 纯上升作静态比较，第五次下降 1105 的写前估算还有 +10.46 mm，真实绑定后为 −5.60 mm。第六次估计才转负。140 mm 是三维步长上限，无法据此预测真实撤臂。首撤臂 1110 的实际参考终点比 TCP 低 69.640 mm。故优先测试开爪之前的决策。

39 段中分别有 10、22、5、1、1 段受理 2、3、4、5、8 次下降。唯一超过 5 次的就是保护段。[冻结策略](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2c96a32a1418bb014a66586560719bb211b25f24/research/r34/policies34.py#L676-L742)中 B1 的迭代上限为 5，H1 为 8。迭代和受理并不恒等。历史 52 次负余量中 42 次来自旧 G0 技能，带噪 G1 的 111 段中有 10 次负余量，只有 1 次在下一动作前桌碰。R37 要直接挑战五次上限和单步停滞两个简单对照。修复终态或减少 busy 都不计为净物理收益。
