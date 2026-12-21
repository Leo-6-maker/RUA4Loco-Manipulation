# E002B 与 E005 本地证据索引

[报告](E005.md) · [冻结实验协议](../docs/protocols/E005.md) · [配对表](E005.csv) · [各批次指纹](E005.json)

本机 Ubuntu 工作树为 `~/projects/rua-harness-physics`，分支 `research/e002b-e005-harness`。R3、R4 分别保留在相邻工作树 rua-loco-mani 和 rua-e003-r4-rr。所有路径相对于新工作树。输入附件、历史数据、原生资产和输出目录仅留本机。Windows 交付目录另附 reports/confirmation.csv，可按 run 列定位下表的逐回合文件。

## 证据定位

|内容|本地路径|
|---|---|
|输入的 11 个文件|outputs/E002B/source/pilot/|
|原脚本的 250 次执行与版本|outputs/E002B/repro/20261221T095453Z/|
|逐文件哈希、依赖版本与匹配结果|outputs/E002B/audit/20261221T095658.666524Z_75ae8d54/result.json|

以下路径相对 `outputs/E005/`。

|批次或核验|目录或文件|
|---|---|
|开发组 300 回合，103070 帧|20261221T095944.481107Z_e11c519f/|
|预检 216 回合，74922 帧|20261221T100001.322599Z_fd9d799b/|
|确认前核验，含 E002B 250 条全字段匹配|audit/20261221T100049.931083Z_152a9c15/|
|确认组 1296 回合，452582 帧|20261221T100100.741798Z_af86f776/|
|确认组清单与逐回合核验|audit/20261221T100214.063110Z_52825ad8/|
|逐回合 CSV 与完整统计|summary/20261221T100712.820717Z_17cf06d4/|
|终局接触重算与终检前截断|sensitivity/20261221T100719.183513Z_f1f9bba2/scores.json|
|图表及绘图脚本摘要|figures/20261221T100818.305192Z_822c7aa7/|
|R3 历史 11 条逐时证据与汇总|native/20261221T100246.283732Z_8fc23e57/|
|首次夹爪解析错误|fingers/20261221T100351.146376Z_f30d198f/error.txt|
|台架复跑及干净提交上的正式核查|fingers/20261221T100401.949945Z_bdd06cb9/ 与 fingers/20261221T100412.475473Z_98fd6852/|
|回归与原生目录只读摘要复核|regression/20261221T100551Z/|
|Studio 和绘图代码加入后的最终测试|regression/20261221T101549Z/|
|旧入口选择集、Windows 渲染核验|studio/links.txt 与 studio/windows-render.json|

三批均保留 schedule.json、results.jsonl、seal.json 和 runs/。每个回合下的 manifest.json 记录初态和配置，events.jsonl 记录请求、执行、恢复和停止，frames.jsonl 为回放帧，truth.jsonl 为独立计分样点，injections.json 记录已施加的扰动，metrics.json 为结果，sha256.json 用于核验。未触发事件按原计划与实际施加记录求差。所有失败均保留，未补位或重抽。确认组目录 seal.json 的 SHA-256 为 `207d6d9385f46d19d85daa8421e0be23a2be8e3f340cb86df6547325c81027c3`。

## 复现与只读复算

在已具备上述输入的本机工作树根目录运行。以下核查会生成单独的新结果目录，不覆盖原记录。绘图使用 Windows 微软雅黑字体和本地缓存的 Matplotlib。

```bash
set -e
export UV_OFFLINE=1 PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
uv sync --locked
dev=20261221T095944.481107Z_e11c519f
pilot=20261221T100001.322599Z_fd9d799b
confirm=20261221T100100.741798Z_af86f776
uv run --locked python scripts/audit_e002b.py outputs/E002B/repro/20261221T095453Z
uv run --locked python scripts/check_e005.py "$dev" "$pilot" "$confirm"
uv run --locked python scripts/summarize_e005.py "$dev" "$pilot" "$confirm"
uv run --locked python scripts/verify_e005_tail.py "$confirm"
MPLBACKEND=Agg uv run --locked --with matplotlib==3.10.8 python scripts/plot_e005.py 20261221T100712.820717Z_17cf06d4
```

需要重新执行 250 个原始回合时，在新目录运行已审查的附件副本。原始执行用 371efef，7 个关键源文件至本轮结束未变。

```bash
set -e
export PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1
p=outputs/E002B/source/pilot
(cd "$p" && sha256sum -c SHA256SUMS)
mkdir -p outputs/E002B/repro
d=$(mktemp -d outputs/E002B/repro/run.XXXXXXXX)
cp "$p"/*.py "$d/"
git rev-parse HEAD > "$d/head"
git status --porcelain > "$d/dirty"
.venv/bin/python "$d/run_pilot.py" > "$d/pilot.log"
.venv/bin/python "$d/wait_control.py"
.venv/bin/python "$d/audit.py" > "$d/audit.txt"
.venv/bin/python scripts/audit_e002b.py "$d"
```

需要新物理积分时，在干净工作树中运行。b088160 冻结配置和策略，f00dc6f 增补审计。新批次的目录名由脚本首行输出。请用实际新目录名替换变量，先检查开发和预检，确认无技术错误和 250 条匹配后再采集确认组。

```bash
export OPENBLAS_NUM_THREADS=1
uv run --locked python scripts/run_e005.py development --jobs 4
uv run --locked python scripts/run_e005.py pilot --jobs 4
# Set new_dev and new_pilot to the newly printed directory names.
uv run --locked python scripts/check_e005.py "${new_dev:?}" "${new_pilot:?}"
# After admission
uv run --locked python scripts/run_e005.py confirmation --jobs 4
uv run --locked python scripts/check_e005.py "${new_confirm:?}"
```

## 历史监测、夹爪和回归

以下两项原生检查分别需要相邻工作树的 R3 历史与本机 wbc_mujoco_minimal 中的资产。前者只处理历史信号，后者只编译内存模型并积分独立手指台架。均不启动 ROS、WBC 或原生整机仿真。

```bash
uv run --locked python scripts/replay_e005_native.py
uv run --locked python scripts/check_finger_fixture.py
uv run --locked ruff check .
uv run --locked ruff format --check .
RUA_SIM_ROOT="$HOME/projects/wbc_mujoco_minimal" uv run --locked pytest -q
uv run --locked python scripts/check_mujoco.py
uv run --locked python scripts/run_demo.py --backend mock --task mobile_pick --seed 42 --fault first_grasp_failure
uv run --locked python scripts/run_eval.py --config configs/experiments/E001.yaml
uv run --locked python scripts/run_e002.py --suite --speed 0
```

153 项测试通过。无界面接触检查与 Mock 演示通过。E001 核验 90 条，E002 触达 10/10。对照冻结清单的 14405 个原生文件内容摘要无差异。

## Windows 回放

双击本地交付目录中的 Replay.cmd，使用原 Studio Python 环境和该工作树的只读服务。共 1812 个记录、630574 帧。可筛选 `110 miss_push`、`110 push_high`、`110 post_shift` 或切换到 E002B 后筛选 `42 object_slip`。使用 repair 和 adaptive 对照。原附件无帧，回放使用核验后的补录数据。旧入口仅在忽略的输出目录添加了 20 项软链接，不改旧启动器。旧版对新故障名的类别显示不可靠。

Windows 初次独立测试曾遇到 DLL 导入顺序问题，沿用原程序先导入 MuJoCo 的顺序。首次启动专用窗口漏传 legacy 参数，已修正并保留 issue-181055.txt。旧入口的 20 条均抽测首、中、末帧。专用入口已在 Windows 离屏测试中加载目录、成功和失败记录以及 E002B 分组。可在 Windows 项目根目录重新运行以下 PowerShell 命令。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
& .\.rua-studio\Scripts\python.exe -B .\E005\review.py --test
```
