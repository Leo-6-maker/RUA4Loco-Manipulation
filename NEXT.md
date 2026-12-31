# R44 ｜ agy 夜间自主研究

[详细任务书与一次性有条件授权](docs/plans/R44_AGY_OVERNIGHT.md) · [机器可读参数](docs/plans/R44_AGY_OVERNIGHT.json) · [R44 预锁](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/f08390606af528a6230f57567ba7496b863df7da/research/r44) · [R43 勘误](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/dc184f9e665f170ebd9ce7e88ca8c3d7888c79c0/reports/r43/REPORT.md) · [当前状态](docs/CURRENT_STATUS.md)

**2027 年 1 月 1 日日本时间 09:00（北京时间 08:00、UTC 00:00）结束。** 日本时间 08:15 起只结算、封存和交接。此许可只覆盖 agy 原机 WSL 独立分支 `research/r44-agy`，不因重启或晚接手延后。

先解决异步回放与计数问题。按任务书绑定唯一执行提交和回执，在条件满足后自主推进 G2 三臂真异步主比较、G1 同状态机制诊断、G3 迁移，总上限 556 次启动。按证据自由探索一个可验证的 R45 假设。原生保护和全局 STOP 维持。R43 及此前批次均关闭。

## 给 agy 的启动词

> 在原机 WSL 接手 R44，先 git fetch origin，读取 origin/main:NEXT.md 与 origin/main:docs/plans/R44_AGY_OVERNIGHT.md 和同名 JSON。执行任务书的单次条件授权，自己修复、离线验证、锁定 E 与回执后直接跑，优先 G2。自主选择机制探索，不换臂、不补跑。日本时间 08:15 停开，09:00 前封存推送及提 PR。硬停后转离线，无需逐关等我回复。

## 历史记录

- [R43 原任务书](docs/plans/R43_AGY_12H.md) · [R43 初始分配审计](scripts/audit_r43_pairs.py) · [PR #3](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/pull/3) · [R35–R42 版本索引](docs/history/R35_R42_REFS.md)
- [R42-A](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/eae054e181a7dddbe18301a47ac6d6e751fe6e5d/NEXT.md) · [R42-A 原始报告](reports/r42a/REPORT.md) · [R42-B 原始报告](reports/r42b/REPORT.md) · [语言任务试点](reports/rua_llm/REPORT.md)
- [R41 复核](reports/SYS0_R41_REVIEW.md) · [R40 复核](reports/SYS0_R40_REVIEW.md) · [R39 报告](reports/r39/REPORT.md) · [R38 复核](reports/SYS0_R38_REVIEW.md)
- [R37 复核](reports/SYS0_R37_REVIEW.md) · [R36 复核](reports/SYS0_R36_J1_REVIEW.md) · [R35 结项](reports/SYS0_R35_RESULTS_R36_G0.md) · [跨账号交接](HANDOFF.md)

历次启动词、授权及完整审计历史均保留在固定提交，不能复用。
