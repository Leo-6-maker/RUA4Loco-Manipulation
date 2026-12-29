# R38 主审结项与 R39 研究依据

2026-12-29 · [R38 交接](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/REPORT.md) · [复算说明](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/REPRODUCE.md) · [逐条新增分析](audit_r39/r38_early_windows.csv) · [R39 任务书](../docs/plans/R39_LONG_RUN.md)

**接受 R38 的阴性结论，维持全局 STOP。** 不补 NR03、不启动 NR04，不选旧 PICK。无证据证明 A2 或 REC 提高交付率，也没有等效结论。R38 未实施 OPEN、四臂消融和独立留出。

固定版本 `ce5e9ee3b8ccea31464380e492986865fbaae7d4`。按 [原任务书](../docs/plans/R38_LONG_RUN.md) 对齐 52 区组、112 格及臂序。24 格进入已分配批次，22 格启动，21 条完整，1 条技术中断。11 个已启动区组中 9 对同成、1 对同失、1 对未知。未知对的 C2 已交付，REC 未到干预点。已知救回 0，已知退化 0。

独立核对公开分支 65 个清单文件的 SHA-256，检查 397 项原机原件索引的名称和摘要格式。重建公开区间里的抓放、末窗、撤臂几何与声明前窗，21 条完整记录与账本一致，19 次安全交付、18 次交付兼实退、18 次可信声明。没有独立读取库外原件或重新积分。末窗观察让 NA07 C2 从未知变成已交付但未保持实退，让 NR02 C2 从未知变成已知失败。保留该观察条件。远端 [CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52503243498) 为 1706 通过、9 跳过，本机 1707 通过、8 跳过为执行方报告。

## 第二次撤臂前能观察到什么

只读 [逐拍命令](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/groups/38R1/commands.csv)、[物理区间](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/groups/38R1/physical.jsonl) 和 [首次核验](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/verification.csv)。三个组 38A1、38A2、38R1 均采用下列算法，本次是事后探索。

1. 每个完整回合由 waves.csv 的 release_b 锚点定位首次 B 放手，在对应 exits 中取第二个正向 submit。用 run_id 和受理步关联实际 RETRACT 命令，取其提议拍 t。k = 5t，所有区间右开。
2. 检查 [k−100,k) 每步均有 B 支撑、无垫、速度合格且位置超限，再检查 [k−25,k) 全在首次放手对应的 geometric_spans 内。用首次 verification 的 tick 减 t，再乘 10 得到毫秒差。裁判真值只用于离线发现机会。
3. 21 条中 18 条满足连续 200 ms 稳定偏离，13 条同时满足 50 ms 撤离几何，覆盖 8 个区组，距核验 880–1100 ms，中位 1040 ms。去掉人为重复图压力组，13 条原流完整轨迹中有 9 条满足。将两个窗口整体平移 ±1 物理步，交集仍为 13。稳定窗改为 250 或 300 ms，交集降至 10 或 9。

**关键限制**　这 13 条中 11 条原已成功。另两条均来自一个 NR02 区组。它们的提议拍都是 3132，图像源拍却是 3128，旧图不能满足 3 拍新鲜度条件。提前量只是观测机会，不能当作可节省的时间。不能把 13 行当作 13 次独立救回。

## 为什么要同时比较时机和资格

- **NA04**　A2 少一次下降，提前 440 ms 张爪，却多花 11.74 秒并重抓。第一次状态差在 2.194 秒，远早于 22.90 秒的选择差。原流 4 对没有同输入策略分歧。停止扩样。
- **NR02**　31.32 秒机械臂空闲，原决策在 32.20 秒，余时由 10.68 降至 9.80 秒。两者都低于 H1 的 10.8 秒。[末窗](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/NR02_boundary.json) 中 REC 100 帧位置合格、双垫夹持、无支撑且速度均不合格，C2 100 帧有支撑但不对准。原流 11 次常规仅臂恢复从再次张爪到放稳窗口结束为 348–390 ms，中位 370 ms。仅把最后 350 ms 核验平移掉，原过程仍要到 41.70 秒才空闲。这只支持检验更早的决策，不能断言提前一定交付。
- **NR03**　[中断摘要](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/ce5e9ee3b8ccea31464380e492986865fbaae7d4/reports/r38/NR03_STOP.json) 中的 42 个站姿点与原判据吻合。404 拍在写入前触发站姿异常，当时 36.755 mm/s，421 拍才重新满足条件。两次离线移动向量相差约 12.11 mm。候选 1023 没有写出，已发 22 条缺收端证据。不能将退出超时解释为持续失稳或把技术中断归因于 REC。

将站姿异常处理作为两臂共同基础。主实验只改变恢复交接时机，恢复资格由另一因子独立控制。正式强基线确认仍待有效候选。
