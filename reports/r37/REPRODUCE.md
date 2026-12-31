# R37 复算说明

全局已停批。以下入口只校验、读档、统计及绘图。**不启动旧任务、不进行动力学重积分、没有新票、不得恢复物理。** 从研究分支的最终提交根目录运行。版本和时间见 [交接](HANDOFF.md)。请先对照 Git 提交与清单哈希，避免将公开小表当作原始传感流。

## 一　无原始轨迹也可完整核对的部分

使用 Python 3.11 或 3.12 标准库。无需下载模型、安装控制器或提供实验权限。代码里的单位为米、秒，导出列按名称标明 ms 或 mm。CSV 的 NA 为未知或不适用。不要把 00 等字符串当浮点数。

~~~bash
set -e
git rev-parse HEAD
sha256sum reports/r37/manifest.json
python3 -I -B scripts/check_r37_plan.py
python3 -S -B -m research.r36_j1_results.recount
python3 -S -B -m research.r37.recount_g0
python3 -S -B -m research.r37.recount
python3 -S -B -m research.r37.synopsis
python3 -S -B -m research.r37.historical_check
python3 -S -B -m research.r37.archive
~~~

- 第一项设计检查保留 M 原件。原 J1 核 H 的封存摘要，旧 22 条已停批，余下 138 条不可续跑。G0 核身份、39 段放置和历史下降。
- [recount](../../research/r37/recount.py) 默认分别校验 D、V。可加 `--stage V` 或 `--stage D`。核分配、物理判据与缺失、已发布的小表和配对区间。D 为 32 / 32 启动，V 为 17 / 96。最后一格保护属于已知失败。区间读法见 [READOUT](READOUT.md)。
- [synopsis](../../research/r37/synopsis.py) 检查跨阶段拼表、几何校时、警报、提议首差、回触和观测核验。[historical_check](../../research/r37/historical_check.py) 复核旧带噪同技能组 96 个判据组合、48 对统计及 8 × 100 帧异常末窗。
- [archive](../../research/r37/archive.py) 对照 [manifest](manifest.json) 检查文件成员、SHA-256、执行与验收摘要、两表、G2 血缘、消费和监督回执。清单不含自身，归档提交及 GitHub CI 另行核对。该命令不会联系 GitHub，也不能代替原机传感轨迹的校验。
- D、V 的 [阶段分配](D/assignments.csv) 和 [留出分配](V/assignments.csv) 以当时的区组顺序展开。首差表按每组 C3 对 C0/C1/C2 排列。实际两条冷启动首差与同一观测带的替代提议是不同证据。替代轨迹只到首差。可复算数据字段见 [READOUT](READOUT.md)。

## 二　原机只读重建

需要保留的 H、R34、R37 原件，以及导出时的 Python 与数值环境。只在原机研究账户使用。私有路径、完整轨迹、授权凭据、控制器二进制及模型均不上传。RAW 指向已封的 J1 根，SPENT 指向 J1 已消费原件，R34 指向含 confirm34_deployable 的历史根。R37 使用原机既有的状态根、两批封存及监督回执，不得替换。原机已有本次会话的路径映射文件。若仅持有 Git 检出，请止于第一节。

~~~bash
set -eo pipefail
export TZ=Asia/Tokyo OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1
S="$HOME/.local/state/rua/r37-progress-20261229-v1"
source "$S/roots"
uv sync --locked
bash research/r37/reproduce.sh
~~~

[原件入口](../../research/r37/reproduce.sh) 在私有临时目录独占建立新输出，保留本次新产生的复算文件。不会重写原件、结算、分配、STOP 或已有报告。

1. 从原 J1 1,362 项索引、旧 spent、历史观测与执行记录重建身份、绑定时钟、首差与反例。R34 的 48 个 H1 记录先单独核对。
2. 从 D、V 的 [D 索引](D/raw_index.csv) 与 [V 索引](V/raw_index.csv) 回查 1,987 和 1,057 项，验全批及原始许可。每格先匿名复算主判，再独立复读 500 Hz 状态和接收事件、动态目标、末次抓放及实退，关联实际事务、XR 签收与保护。V 的裁剪入口只接受这份完整性已核实的 17 格前缀。不会为第 18 格造记录。
3. 重建 128 行总账、配对、物理首差、等待、成本、异常、校时与 7 张 SVG。只读派生量与策略代码分开。原始时钟输入不可用时，拒绝以模拟值代替。
4. R34 历史同技能补证见 [完整原件摘要](historical/inputs.json)，共 1 张本地表及 96 × 7 份输入。两套物理读法均核 95 条有原点的记录。额外一条核原点前保护。与旧判据的偏差、实际首差和覆盖不足单列。复核候选响应不能替代分叉后的物理结局。
5. 比对所有生成文件的 SHA-256、各数据目录成员及原位两份监督记录。首轮开发复算中有一条监督回执校验误用 `-S`，缺少本地依赖，已将该步改成锁定环境并重新完整执行。仅离线流程受影响。

## 三　回归与精确提交核验

~~~bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked python -I -B scripts/check_r34_ledgers.py
uv run --locked pytest -q -rs
# On the original host, after loading the paths in section 2
RUA_B4_PREFIX_B3="$B3" uv run --locked pytest -q tests/r35b/b4/test_adjudicate.py::test_sealed_real_ordinal_including_withdrawals
git status --short --branch
git ls-remote origin refs/heads/main refs/heads/research/r37-progress-codex
~~~

全库含 CPU 和通用回归。核验用真实 XR 的无 plant 回环另见每个 Q 中的 [D](acceptance/D/xr.json) 和 [V](acceptance/V/xr.json)。此前 E、Q 和现场版本的摘要在 [D 票据](D/stage.json) 与 [V 票据](V/stage.json)。历史源锁、空拍、时间监督与反例覆盖见 [G1](G1.md)。测试通过不推导机器人可靠性。
