# R47 ｜ 两条路线，一次完整移动操作

本分支入口为 [R47 联合任务书](docs/plans/r47/README.md)。[启动与交接](docs/plans/r47/START.md) · [agy](docs/plans/r47/AGY.md) · [Codex](docs/plans/r47/CODEX.md) · [实验设计](docs/plans/r47/STUDY.md)

当前进行无动作开发、历史回放和联合集成。新增物理和真机许可为零。以下为历史基线原文，旧批次全部关闭。

---

# R43 ｜ agy 接手原机 WSL

[12 小时任务书](docs/plans/R43_AGY_12H.md) · [运行分支](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/research/r43-agy) · [分配表](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4b1a85425ef1fc86b98ba9f50a8c0c1043707cb9/research/r43/blocks.csv) · [独立复算](scripts/audit_r43_pairs.py) · [版本索引](docs/history/R35_R42_REFS.md)

**唯一执行者为 agy。** 先读当前 origin/main 任务书，从已有 `research/r43-agy` 工作树衔接。该分支正在独立开发，原基线为 `eb258470`。不合并新 main 到已冻结的批次，不另起第二个进程、批次或 12 小时窗口。以原机授权、实际票据和 STOP 为准。主审管理 main 和最终 PR。

**当前任务**　区分物理放稳、实际撤离与完整签收。核实偏航指令链与首格故障，按原矩阵完成 Y/S/M/C/X 的可执行部分，M 比较 V/R，C 比较 B/R。输出分层配对、实际受理与反例，结束时交付研究 PR。

**原窗口**　北京时间 2026-12-31 15:15 至 2027-01-01 03:15，02:30 前已有额外的启动余量检查。最多 264 格，仅原机隔离仿真。到时或硬停后只能离线复核，R42-B 及更早批次都已关闭。

## 给已有 agy 会话的交接词

> 接手 R43。先 git fetch origin，使用 git show origin/main:docs/plans/R43_AGY_12H.md 读取任务书。保持研究分支、原时钟、既有授权、锁与 STOP，核清 Y01 实际启动和受理。按原矩阵推进 M 的增量与 C 的总效应，分开报告交付、实退和签收。若已停批只做复算。保留失败和未启动，阶段封存后推送，最终提一个 PR，勿自合并。

## 历史记录

- [R42-A](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/eae054e181a7dddbe18301a47ac6d6e751fe6e5d/NEXT.md) · [R42-A 原始报告](reports/r42a/REPORT.md) · [R42-B 原始报告](reports/r42b/REPORT.md) · [语言任务试点](reports/rua_llm/REPORT.md)
- [R41 复核](reports/SYS0_R41_REVIEW.md) · [R40 复核](reports/SYS0_R40_REVIEW.md) · [R39 报告](reports/r39/REPORT.md) · [R38 复核](reports/SYS0_R38_REVIEW.md)
- [R37 复核](reports/SYS0_R37_REVIEW.md) · [R36 复核](reports/SYS0_R36_J1_REVIEW.md) · [R35 结项](reports/SYS0_R35_RESULTS_R36_G0.md) · [跨账号交接](HANDOFF.md)

历次启动词、授权及完整审计历史均保留在固定提交，不能复用。
