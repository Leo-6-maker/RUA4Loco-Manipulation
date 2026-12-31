# R38 主审复算说明

[回到结论](REPORT.md) · [逐格](ledger.csv) · [逐对](blocks.csv) · [实际监督时间线](supervision.jsonl) · [公开文件散列](SHA256SUMS)

## 版本及停止状态

研究分支 `research/r38-effects-codex`。本页所有日期为 2026-12-29 UTC。T0 为 09:35:29，原上限为 20:00:29 起不开新格、20:05:29 前退出仿真、21:35:29 前交接。用户启动与[原任务书](../../docs/plans/R38_LONG_RUN.md)共同生效。全局 STOP 已于 10:08:07.647263 落盘，监护记录在 10:08:07.655553 确认释放共享锁。未用额度作废。以下只读命令不启动试验。

|角色|不可变 SHA|用途|
|---|---|---|
|计划 M|`748a998b4e6cf303ead0db06742315189a52a65a`|取启动时 main 的 [NEXT](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/748a998b4e6cf303ead0db06742315189a52a65a/NEXT.md)、[AGENTS](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/748a998b4e6cf303ead0db06742315189a52a65a/AGENTS.md)、计划和区组|
|唯一应用父线 H|`9f1532b6b86e9fe0854a58782d9107fa1ab83f2b`|保留 R37 证据及[冻结判据](../r37/ENDPOINTS.md)，不合并 main|
|A 执行|`a16d1b16c7f41b7d204e23a44daad89994988d02`|[登记](PRE.md) · [CI 52494591520](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52494591520)|
|R 执行|`03471fc1b6b50a31c996b6c0c64a7afa37be8152`|[登记](REC.md) · [CI 52496942577](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52496942577)|
|OPEN 离线准备|`4ffa6502121423850a78712a3bb6cfa847ec0e5c`|[登记](OPEN.md)，未部署|
|首抓中断核对|`37d15ca29d9e93954df0d46feb9a90afdf15f731`|[NR03 受损前缀](NR03_STOP.json)|
|极值勘误|`f967c0fa5140f1f237b85d6d077a4884cb99c5f6`|只读勘误，未用于原始执行|
|报告前代码与证据|`4d07720717a9a06805f633d2c867b9bde1856e8f`|[CI 52501812984](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52501812984)|

开发组在各自已提交、已推送、洁净的分离检出中执行。完整 CI 依计划与开发组并行，未等同于物理验收。组开始前核验同一版 M、H、远端执行提交、资产、独占锁、隔离、相对时间、三路时钟和剩余量。按每格至少 75 秒加 300 秒余量，三个八格组各预留至少 900 秒。另一个开发树没有接入在跑的进程。没有发布留出版本。

|组|消费 → 归还锁|封存 / 分配|原机 batch-seal.json 的 SHA-256|
|---|---|---:|---|
|[38A1](groups/38A1/stage.json)|09:48:52 → 09:55:49|8 / 8|`af14d7e22dc36a3f4feaf018a1e5d4ebecbc6639abcbe7aac2650d199d609619`|
|[38A2](groups/38A2/stage.json)|09:56:07 → 10:03:01|8 / 8|`dd294427f4a8fb56b43e7b494013c4d1831ebeb1feacd357a3dab35231e80a2d`|
|[38R1](groups/38R1/stage.json)|10:03:16 → 10:08:07|6 / 8，含中断|`8727cb99f1dd55e6d3f6b399f15b5a205472879f31ba81e711f1a17798d25740`|

第一格于 09:48:53 启动。每组 `stage.json` 保存执行版本、矩阵、消费票据和九份摘要的散列。原始索引按 [38A1](groups/38A1/index.csv)、[38A2](groups/38A2/index.csv)、[38R1](groups/38R1/index.csv) 分组。每组 `commands.csv` 分开提议、写前、撤回、发送、接收、直接驱动与代理。`attempts.csv` 和 `waves.csv` 保留各次抓放及扰动，`decisions.jsonl` 和 `chains.jsonl` 记录选择与首差，`physical.jsonl` 为物理谓词区间。未完格保留空包。`pairs.csv` 的 `c_` 表示候选，`r_` 表示 C2。`NA` 表示未观测或不适用，具体原因看 `disposition` 和状态。

## 运行边界及来源

- [原表](../../docs/plans/r38/blocks.csv)的 SHA-256 为 `837311ea43b9115d2bd9e0b67609065adf661faf1e572f50220beb8dd69c22b2`。主判文件为 `fb6e7472bea56744e40fd4de4e4a18881e53ad97410a17404b2fcd3d833d2bb7`。会话摘要为 `2541377f3da56fca1ffe811adb7e89f429814cd9959402d34ef7bc55dd0fc30a`，STOP 为 `d570f6be9071e24e883f0de6179bae3798f235e1d46b7f53b04350e4a3c719ca`。
- [构建证据](build.json)包括原版、同工具链重新构建版、观察版。原版可执行文件和复建版逐字节相同。观察版沿用同一求解器目标文件，仅在仿真副本改变交权退出计数与报警后只读接触记录。[改动](../../research/r38/tail.py)保留交权后至少 120 步和原总上限，仍由原保护优先退出。[读出](../../research/r38/readout.py)对同一记录按原 120 步截断再判，未重跑短迹。
- [原测试台](../../research/r34/testbed/plant34.cpp#L735-L890)与[求解路径](../../research/r34/testbed/solver34.cpp#L143-L171)保持腿部 RL、臂端 OCS2/MRT、WbcBridgeCore 位姿路径、关节 PD 和夹爪限速。仅适用于这套隔离仿真副本。R38 在本分支复用 R37，六个接入模块为 design、join、replay、runtime、sdk、seal 模块。保留原旧批台账与入口限制。对照始终使用原 `stall`。[决策](../../research/r38/policy.py) · [观测](../../research/r38/camera.py) · [余时](../../research/r38/recovery.py) · [OPEN](../../research/r38/opening.py)
- [首轮检查](CPU_A.json)含 7 个隔离 SDK 记录，完整本地回归 1,678 通过、8 跳过。R 受影响检查 49 通过，未上线的 OPEN 受影响检查 63 通过。收尾本地回归 1,707 通过、8 跳过。Ruff 检查和格式检查通过，R34 的 404 行不变，E001 的 90 条模拟记录、通用无界面落箱和一次失败后恢复及持续失败两个演示符合预期。这些均不计 R38 交付。收尾本地日志 SHA-256 为 `16076441986607f3ad6d794f629d542f502e9e2fec902f4d4909bd44c977d368`。

## 任意洁净检出上的只读复算

在该分支本报告所在提交的仓库根目录使用 CPython 3.12。按原字节检出，保留文件行尾。仅需标准库。`recount` 读取每一格的区间证据，利用[独立位集实现](../../research/r37/witness.py)还原 42 秒末窗、末次抓放与安全结果，对照命令和账本并重新计算整表。`effects` 检查恢复耗时、首差和受力摘要。此步骤能发现汇总不一致，原始逐帧测量仍须原机验证。

```bash
(cd reports/r38 && sha256sum --check --quiet SHA256SUMS)
python3 -B -S -m research.r38.recount
python3 -B -S -m research.r38.effects
```

应得到 112 格、24 分配、22 启动、21 完整、19 已交付、2 失败、1 未知、18 实退兼交付、18 成功签收。候选首差为 NA04 第 2290 拍与 NR02 第 3220 拍。[完整复算表](recount.json) · [时长与接触](effects.json)

## 原机封存轨迹复核

在原机的项目环境中，保留既有 R37 与 R38 原件、场景和依赖。使用已按 `uv sync --locked` 建好的环境，在仓库根目录执行。下列程序从只读输入重算到全新临时目录。包括三组封存验证、原始物理与已生效目标复核、可见前缀、历史反例及图表重建。路径用项目已有约定，不发布私有资产。`38R1` 最后一个启动格按中断读取，不创建假回执。

```bash
set -eu
P=.venv/bin/python
D=$(mktemp -d)
Y=reports/r38
printf 'Read-only outputs %s\n' "$D"
for g in 38A1 38A2 38R1; do
    "$P" -B -m research.r38.extract "$g" "$D/$g"
    diff -qr "$D/$g" "$Y/groups/$g"
done
$P -B -m research.r38.history "$D/history"
$P -B -m research.r38.prefix > "$D/history/wait-prefix.json"
$P -B - "$D/history" <<'PY'
import sys
from pathlib import Path
from research.r37.records import data, save
from research.r38.prefix import probe
dest = Path(sys.argv[1])
q = [probe(name,"REC",t) for name,t in (("D08",2785),("D22",3274),("V10",3238))]
save(dest/"rec-prefix.json", q)
for f in sorted(dest.iterdir()):
    other=Path("reports/r38/history")/f.name
    assert data(f)==data(other) if f.suffix==".json" else f.read_bytes()==other.read_bytes(), f.name
    print(f.name,"matched")
PY
$P -B -m research.r38.incident "$D/NR03_STOP.json"
$P -B -m research.r38.timing "$D"
$P -B -m research.r38.contrast "$D/prefix_comparisons.csv" 38A1 38A2 38R1
$P -B -m research.r38.verification "$D/verification.csv" 38A1 38A2 38R1
$P -B -m research.r38.motion "$D"
$P -B -m research.r38.impulse "$D/impulse.csv"
$P -B -m research.r38.alternatives "$D/alternatives.csv"
$P -B -m research.r38.boundary "$D/NR02_boundary.json"
$P -B -S -m research.r38.recount "$D"
$P -B -S -m research.r38.effects "$D/effects.json"
for f in "$D"/*.csv "$D"/*.json; do cmp "$f" "$Y/$(basename "$f")"; done
"$P" -B -m reports.r38.trace "$D/NR02.svg"
cmp "$D/NR02.svg" "$Y/NR02.svg"
printf 'Summary files matched\n'
```

已在全新临时目录执行以上全部复核。三组目录相同，历史 JSON 值相同，顶层 CSV、JSON 及 NR02.svg 与本分支逐字节相同。此流程不调用启动器，不重积分、重发动作或修改 STOP。
