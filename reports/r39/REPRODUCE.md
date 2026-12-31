# R39 独立主审入口

[研究报告](REPORT.md) · [封存索引](physical/archive.json) · [逐格原件摘要](physical/sources.csv) · [公开材料校验](SHA256SUMS)

本轮已硬停。计划首行的上一轮审查与启动词属于授权树，分别见 [R38 主审](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b36d79205a1358f5e331c8f7b7d246d2614d7eef/reports/SYS0_R38_REVIEW.md)和 [M 版 NEXT](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b36d79205a1358f5e331c8f7b7d246d2614d7eef/NEXT.md)。以下命令取回版本、核对资料及离线复算，不启动任务、续跑批次或安装控制资产。分支 `research/r39-overlap-codex`。物理运行、停批和分析提交分列，以便主审排除看过结果再改执行代码的情况。

## 版本及时间线

- 授权 M [`b36d79205a1358f5e331c8f7b7d246d2614d7eef`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/b36d79205a1358f5e331c8f7b7d246d2614d7eef) 的 [NEXT](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b36d79205a1358f5e331c8f7b7d246d2614d7eef/NEXT.md)、[任务书](../../docs/plans/R39_LONG_RUN.md)、[条件许可](../../docs/plans/r39/CONDITIONAL.json)、[区组表](../../docs/plans/r39/blocks.csv)。登记表内的零不改写。启动依据为用户当次明确授权与 M 的约束。
- 唯一应用父线 H [`ce5e9ee3b8ccea31464380e492986865fbaae7d4`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/tree/ce5e9ee3b8ccea31464380e492986865fbaae7d4)。只引入计划、许可和区组表。G0 在独立、干净的执行提交运行，原控制器、H1、G1、对象、相机退化、XR、R1、物理评分和 HOLD 语义不变。旧目录的库适配仅用于识别 R39 的矩阵、封存、相机及只读调用方。旧实验保持关闭。
- 以下提交均在本分支，链接指向该提交的成功 CI。自动工作流的通用测试不计入 R39 物理任务。最终文档提交的 SHA 与独立 CI 由签收清单和交接消息给出。

| 内容 | Git 完整 SHA | GitHub Actions |
|---|---|---|
| G0 独立执行 | [`14a9bc534b64e863e897472d3edabe9c76e96e01`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/14a9bc534b64e863e897472d3edabe9c76e96e01) | [52510377268](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52510377268) |
| 保护停止与封存 | [`3227be8c382185e6f677d8c346f71d949fbb4c86`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/3227be8c382185e6f677d8c346f71d949fbb4c86) | [52512092103](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52512092103) |
| 主判和候选复算 | [`ce11abdb2cf10d70a4888d5cde23c4f937cc62ee`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/ce11abdb2cf10d70a4888d5cde23c4f937cc62ee) | [52515254594](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52515254594) |
| 两只时钟 | [`bdef1202cbbc4d981e48e2d9425438aafc8e79c5`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/bdef1202cbbc4d981e48e2d9425438aafc8e79c5) | [52516603061](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52516603061) |
| 固定旧档问题 | [`7ec08f82098aa56149a095fc432392482083928f`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/7ec08f82098aa56149a095fc432392482083928f) | [52517444251](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52517444251) |
| 旧档反例 | [`24a4b9d95ec0c0064a5a1e51e7bce2285da1dc2a`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/24a4b9d95ec0c0064a5a1e51e7bce2285da1dc2a) | [52518208284](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52518208284) |
| 放手时钟 | [`68953dc50cbb158db0344ad5065f70a263fd1bb0`](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/68953dc50cbb158db0344ad5065f70a263fd1bb0) | [52519889361](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/52519889361) |

2026-12-29 UTC。首次启动按 11:14:36 计，首次进程 11:26:13，最后进程 11:30:34，第 5 格原件 11:30:53.799 收妥，11:30:54.736 全局 STOP，11:30:54.740 监督确认锁已释放。启动前一次时钟差异和 Windows 待机已记入[预登记](PRE.md)，实验没有跨待机。G0 许可消费一次。批次完整标志为假，前 5 格的终态、原始证据和失败证明已封存。第 5 格以保护码 2 退出，缺少末窗，不能填补，确定保护判负。R39 新仿真总数为 5。

| SHA-256 校验对象 | 原字节摘要 |
|---|---|
| 条件许可 | `d7f092ca85e912bd2d2179d0c2cc825cdde487c378c63186274a5f6f7197d2e4` |
| 区组表 | `8950db9830a2375ccafa67a64446647adcb91e7cd80c033c63b82a17380f394b` |
| 冻结执行文件 | `56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7` |
| 原机核验 | `3258275e7f333a372aecfa74aac7a9a6d0a64279807d3c9b2c5382a97530076e` |
| G0 消费回执 | `bdce3fe567530b8f6938e549fc881b7ce17ac608b95a518f9eb6569eabe4f3ff` |
| STOP | `ce23ff793d9e85707e7612b5e3438800fe1cf1183702e748911084de4e815a29` |
| 原机批次封存索引，314 文件 | `c69bd10878ba36390ea7dcf11c64a91a54b2056940a97a465f471564354149b6` |
| 仅离线核对的监控候选 | `321569fbe85af90871353e490aa49ed4ae3207a7c467faf6caa227bfdf970c9e` |

## 无原机可复算的部分

在 Git 工作区根目录或解压后的公开资料根目录执行，保留原始 LF。三个模块均只依赖 Python 标准库。原机验证版本为 CPython 3.11.18。没有 Git 仓库时跳过前两条 Git 命令。

~~~bash
git rev-parse HEAD
git ls-remote origin refs/heads/research/r39-overlap-codex
sha256sum --check --quiet reports/r39/SHA256SUMS
python3.11 -B -S -m research.r39.recount
python3.11 -B -S -m research.r39.window_stats
python3.11 -B -S -m research.r39.release_clock
~~~

1. [主判复算](../../research/r39/recount.py)按位还原逐帧区间，通过独立实现重建终窗、抓放链、保护、实退和按时声明，再按任务号绑定动作、签收及区组。还复核离线候选、站姿、首抓和 F3。预期 G0 救回 0、退化 2、4 对未成对，P11 减 P01 为 null。
2. [时钟复算](../../research/r39/window_stats.py)复核 98 条历史中 95 个机会、6 次同拍和 13 段直接机会原运动。第三个模块读取 54 次实际恢复，按活动 ID 的空闲反馈分别检查 160 条放置动作与 2 次截止后才空闲的记录。
3. 校验通过说明公开物理区间、事件表、来源摘要与复算一致。仅凭摘要无法独立证明轨迹采集过程或重新积分动力学。核实原始状态到区间的转换需要原机封存。
4. [元数据修订](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/79568e14c4f98bfafed2e3e9caddfda56978d08f)把继承的观察截点改名为 `legacy_cut_s`，`physical_end_s` 改取实际记录步数除以 500，含排空。`observed_s` 只到主判截止或更早的停止。`wall_ms` 为进程时间，`cost_s` 计入逐格核对与封存开销。未改动原件、评分、保护或行动。原始 `online_status` 不代替独立裁决或结算后的 `public_status`。

## 原机只读全量复核

原机在独立干净版本上完成。需要完整 Git 项目、锁定依赖、原 R34–R39 只读档案与已核准的原机环境。不可调用 launch 或删除 STOP。R35 位于 `$HOME/rua-experiments/r35b`。R37、R38、R39 使用各自登记目录，R39 原件为 `$HOME/rua-experiments/r39-overlap-v1-39G0`，会话证明位于 `$HOME/.local/state/rua/r39-overlap-v1`。不得将私有控制资产或大轨迹上传。只在独立工作区执行，下列代码写入全新的临时目录，校验失败即退出。

~~~bash
set -euo pipefail
uv sync --locked
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 RAW="$HOME/rua-experiments/r36-j1-pilot32-v1"
export R34="$HOME/projects/rua-sys0-r34-decision/outputs/SYS0-R34"
p=.venv/bin/python
z=$(mktemp -d)
echo "audit output $z"
$p -B -S -m research.r39.recount
$p -B -m research.r39.evidence "$z/physical"
diff -qr "$z/physical" reports/r39/physical
$p -B -m research.r39.cuts "$z/cuts.json"
$p -B -m research.r39.diagnosis "$z/cuts.json" "$z/monitor"
$p -B -m research.r39.boundaries "$z/monitor/edges.json"
diff -qr "$z/monitor" reports/r39/monitor
$p -B -m research.r39.alarm "$z/alarm"
diff -qr "$z/alarm" reports/r39/alarm
$p -B -m research.r39.cohort "$z/history"
$p -B -m research.r39.perturbation "$z/loads"
cp --update=none "$z/loads/"F3*.csv "$z/history/"
diff -qr "$z/history" reports/r39/history
echo "Verified physical, monitor, alarm, history"
$p -B -S -m research.r39.window_stats
$p -B -m research.r39.window_physics "$z/window"
$p -B -S -m research.r39.window_stats "$z/window/stats.json"
diff -qr "$z/window" reports/r39/window
$p -B -m research.r39.pick_geometry "$z/descent"
$p -B -m research.r39.older "$z/descent/older.csv"
diff -qr "$z/descent" reports/r39/descent
$p -B -m research.r39.prior > "$z/nr03.json"
cmp "$z/nr03.json" reports/r39/NR03.json
echo "Verified window, descent, NR03"
$p -B -S -m research.r39.release_clock
$p -B -m research.r39.release_clock "$z/release"
diff -qr "$z/release" reports/r39/release
echo "Verified B recovery clocks"
~~~

在 `24a4b9d95ec0c0064a5a1e51e7bce2285da1dc2a` 的干净导出中，前述各目录直至旧档与 NR03 逐字节一致。新增放手时钟后又在 `68953dc50cbb158db0344ad5065f70a263fd1bb0` 的干净导出中独立重建该目录，逐字节一致，三项公开复算通过。两版本间未改动先前取证或执行源文件。没有重新积分或改写旧日志。

## 受影响回归

~~~bash
set -euo pipefail
uv sync --locked
export RUA_B4_PREFIX_B3="$HOME/rua-experiments/r35b/b3-ce7f2a28-run"
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -I -B scripts/check_r34_ledgers.py
uv run --locked pytest -q -rs tests/r35b tests/r36_j1_results tests/r36_joint tests/r36b tests/r37 tests/r38 tests/r39
~~~

- G0 启动前在独立执行版上通过 84 项受影响检查、5 次无物理后端 SDK 回环及 NR03 只读场景。首格启动时材料见[登记](PRE.md)。
- 放手时钟版本在原机干净目录中通过格式、静态检查，历史 404 条复核相符，986 项受影响测试通过，0 跳过。该次测试输出的原机 SHA-256 为 `6dc60506b48b9ee33c10fc2e244ca204f69136e0061f9b8705c85b10babb6550`，运行时间不要求逐字节相同。未在本地执行需要新增仿真的入口。完整通用 CI 见上表。
- 把封存证明与原始执行提交分开检查。主审可按 `git diff ce5e9ee3b8ccea31464380e492986865fbaae7d4..HEAD -- src research/r34 research/r36b research/r36_j1_results` 核对冻结实现无差异。授权快照、冻结终点、G0 证据、分析脚本及本轮报告的哈希见 [SHA256SUMS](SHA256SUMS)，清单不含自身。
