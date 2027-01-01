# R45 ｜ agy 夜间自主研究

[一次性有条件授权与完整任务书](docs/plans/R45_AGY_OVERNIGHT.md) · [机器可读参数](docs/plans/R45_AGY_OVERNIGHT.json) · [P 预锁分析](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/2cad49d41b984db2bc455fec6043d7d556a48c17/reports/r45/PRELOCK_AUDIT.md) · [R44 结果](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/3dfd2ff71423ec03203de43df089755569ca2c13/reports/r44/REPORT.md) · [当前状态](docs/CURRENT_STATUS.md)

**2027 年 1 月 1 日 21:00 至 1 月 2 日 09:00 日本时间**（北京时间 20:00 至次日 08:00）。发布后可先离线准备。次日 08:15 JST 停开，09:00 前封存交接，迟接手不延时。仅 agy 原机 WSL 隔离 MuJoCo。R44 的 STOP 永久保留。

研究 B 桌重抓下降时，按实际进展提前闭爪能否提高 42 秒安全交付。预锁 P 为 `2cad49d41b984db2bc455fec6043d7d556a48c17`，存在运行接口和签收错误，不能直接启动。主审委托 agy 自主修复、零物理验证并绑定一个已推送、CI 通过的执行 SHA 与回执。通过任务书门槛后按 M 主比较 288 格 → T 迁移 60 格 → D 合格时同步诊断 64 格执行，合计最多 412 次。无额外试跑。禁止直接翻开关。

## 给 agy 的启动词

> 在原机 WSL 的 research/r45-agy 接手 R45。先 git fetch origin，用 git show 读取 origin/main:NEXT.md、origin/main:docs/plans/R45_AGY_OVERNIGHT.md 和同名 JSON。按 A0–A4 复用 R44 已跑通的执行结算链，修好预锁 P 后离线贯通，自主锁定 E 和仅回执提交 L。时间与授权条件满足后直接运行 M → T → D，D0 不通过就关闭 D，硬停转离线。无需等我逐关回复，1 月 2 日日本时间 08:15 停开、09:00 前提交结果和 PR。

## 历史记录

- [R44 已关闭的任务书](docs/plans/R44_AGY_OVERNIGHT.md) · [R44 PR #4](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/pull/4)
- [R43 原任务书](docs/plans/R43_AGY_12H.md) · [R43 初始分配审计](scripts/audit_r43_pairs.py) · [PR #3](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/pull/3) · [R35–R42 版本索引](docs/history/R35_R42_REFS.md)
- [R42-A](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/eae054e181a7dddbe18301a47ac6d6e751fe6e5d/NEXT.md) · [R42-A 原始报告](reports/r42a/REPORT.md) · [R42-B 原始报告](reports/r42b/REPORT.md) · [语言任务试点](reports/rua_llm/REPORT.md)
- [R41 复核](reports/SYS0_R41_REVIEW.md) · [R40 复核](reports/SYS0_R40_REVIEW.md) · [R39 报告](reports/r39/REPORT.md) · [R38 复核](reports/SYS0_R38_REVIEW.md)
- [R37 复核](reports/SYS0_R37_REVIEW.md) · [R36 复核](reports/SYS0_R36_J1_REVIEW.md) · [R35 结项](reports/SYS0_R35_RESULTS_R36_G0.md) · [跨账号交接](HANDOFF.md)

历次启动词、授权及完整审计历史均保留在固定提交，不能复用。
