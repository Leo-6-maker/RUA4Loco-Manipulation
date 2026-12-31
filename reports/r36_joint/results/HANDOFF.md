# R36 J1 联合研究交接 · 已停批

**本批在北京时间 2026-12-26 23:59:21.830 停止。请保留原件，不得启动第 23 格。** 唯一许可于当日 23:40:24.915 消费。首格于 23:40:26.017 启动。第 22 格在相对 37.766 s 触发桌碰。原保护生效，批次按协议封存。138 格未启动。

[中文主报告](REPORT.md) · [离线三维回放与账本](index.html) · [逐步机制复核](MECHANISMS.md) · [准确版本与复算命令](REPRODUCE.md)

## 主审首先核对的三件事

1. **主终点。** 原分配 160 格，启动 22，安全交付 21，已知失败 1。四个完整区组内五臂全平。P05 只有 11 和 01 运行过，前者交付，后者受保护。11 对 01 的观察对为 1 胜 4 平 0 负，双侧精确 p=1。不可外推联合方案在完整矩阵上的交付增益。[逐格](evidence/ledger.csv) · [逐对](evidence/paired.csv) · [独立复算](evidence/independent.json)
2. **结算与签收。** 21 个已知结局有可信声明，18 个通过完整验收。调用方收到 18 个核准交付和 3 个诚实失败。P02 的 R1 两臂在写前撤回 9 项，R0 三臂在发送后收到 10 次拒忙，五臂都已安全交付。第 22 格的物理失败证据独立成立。异步保护没有绑定正式终态时间，缺少的结算、发布和签收证据维持未知。[终态](evidence/incident.json) · [收发证据](evidence/terminal_review.txt)
3. **干预边界。** 五对实际出现 H2 改动的对照均在改动前就有毫米级物体差。第 22 格的重抓与抬升成立，第二次放置后，撤臂目标仍低于实测 TCP 69.640 mm。最后可见腕部距桌面的几何估计为 0.220 mm，没有报警步的碰撞体 ID。建议下一项只验证放手至撤臂的参考、支撑和净空交接，先独立修复保护终态证据。未授权后续试验。[接触时序](contacts.svg) · [稳定与支撑](support.svg) · [历史反例](evidence/history_retraction.csv)

## 版本与封存

| 角色 | 完整 Git SHA | push CI |
|---|---|---|
| M | `34134040553ef248398bae335af6165c7078a038` | [51963292972](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51963292972) |
| A | `a614740bacc8ec641f329bbf538db3e7d5f4ccd5` | [51961161281](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51961161281) |
| B | `d98116924d6a40409aaf771e6c9e65cf9da667de` | [51960201049](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51960201049) |
| E | `641cb64f34b5495aa064413d1d08fbabdb8294a4` | [51968582820](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51968582820) |
| Q | `686c2040e73bca95d0be435ac08a90ee9d55b1c9` | [51969367452](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51969367452) |
| [研究结果 R](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/388bcdb5dd239e5a4b21b971472614c50671a6ad) | `388bcdb5dd239e5a4b21b971472614c50671a6ad` | [51983589293](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51983589293) |

固定顺序为 E → Q → R → 交接。M 是主审来源。CI 均核对准确提交，B 为第 2 次成功。R 的工作流为 `.github/workflows/ci.yml`，事件 push，分支 `integration/r36-joint`，第 1 次成功，[远端任务](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51983589293/job/160725449035) 1622 通过、9 跳过，404 条 R34 复核、通用箱体 headless 检查和 90 次 mock 通过。原机含历史原件 1624 通过、7 跳过。没有用 CI 模拟结果填充试点。此交接提交只加本页并更新成果清单，执行、许可及试点数据不变。

- [原始封存索引](evidence/raw_index.csv)共 1362 项，批封存原件 SHA-256 为 `50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182`。私有副本只读核对。保留原 WSL 路径、占用标记、干净 detached E 和全部旧树。
- 结果 R 中的 `reports/r36_joint/results/SHA256SUMS` 摘要为 `4e79ac21161be6e81e20a324c89603a3608ea5df1e9fe28ef0235ffe19ccd1ae`。交接版[成果清单](SHA256SUMS)另覆盖本页。[源码与输入清单](SOURCES.sha256)不变。授权及本机时钟摘要见[来源表](evidence/provenance.json)。
- 在保留路径结构的项目根执行 `python -S -B -m research.r36_j1_results.recount` 即可用标准库核对脱敏证据。完整原件复算另见[说明](REPRODUCE.md)。任何既有入口或历史命令都不授予新的执行权。
