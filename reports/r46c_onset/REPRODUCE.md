# 复算与证据导航

## 只查公开投影

从研究分支根目录运行。Python 3.11，原有锁定环境。单独的表格复算只需标准库和本树的 R46-C 公开输入，不需要物理设备、ROS、模型、XR 服务或历史原件。完整历史复核另需本机只读封存和下列 Git 对象。

```bash
set -eu
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 TZ=UTC
P=.venv/bin/python
Z=research/r46c_onset
U=reports/r46c_onset
T=tests/r46c_onset
sha256sum --check "$U/SHA256SUMS"
"$P" -m research.r46c_onset.audit | diff -u "$U/recount.json" -
"$P" -m pytest -q "$T" tests/r46c
.venv/bin/ruff check "$Z" "$T"
.venv/bin/ruff format --check "$Z" "$T"
```

## 有原档时从头重建

设置 ARCHIVES 为原机只读实验根目录。所有写入只在新建临时目录，不应使用 agy 检出或复用已有输出目录。先校验 Git 引用。各来源仅导出代码，不切换工作树。R42-B 与 R43 的账本另由 `research/r46c/ledger.py` 按固定 SHA 读取。输入完整性检查与分叉前缀复算分开，后者不提交分叉当拍，也不输入后续行。

```bash
set -eu
: "${ARCHIVES:?read-only archive root}"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1 TZ=UTC
P=.venv/bin/python
U=reports/r46c_onset
d=$(mktemp -d)
mkdir "$d/44" "$d/45" "$d/out"
o="$d/out"
V=3dfd2ff71423ec03203de43df089755569ca2c13
M=cf4ca675ecf7035bc3299b9c124c92d208061a54
for rev in "$V" "$M" 72af1b1998f362dbd5773bbc3473e468e387e318 \
  4ca7c0fbf575f4e0c00643e37f5055ffa360e939 02989465608165540c2300e20eb7170c50039717
do git cat-file -e "$rev^{commit}"; done
git archive "$V" research scripts src docs/plans reports/r36b/inputs | tar -xC "$d/44"
git archive "$M" research scripts src docs/plans reports/r36b/inputs | tar -xC "$d/45"
C=research.r46c_onset
for mode in votes scores
do
  dst=votes_m
  if [ "$mode" = scores ]; then dst=score_m; fi
  PYTHONPATH="$d/45:$d/45/src:$PWD" "$P" -m "$C.transfer" "$ARCHIVES" "$o/$dst.csv" "$mode"
done
"$P" -m "$C.recount" "$o"
for mode in cut observed
do
  PYTHONPATH="$d/44:$d/44/src:$PWD" "$P" -m "$C.witness" "$ARCHIVES" "$o" "$mode"
done
for name in votes_m score_m prefix_check candidate_mapping visible v_clock
do cmp "$U/$name.csv" "$o/$name.csv"; done
PYTHONPATH="$d/44:$d/44/src:$PWD" "$P" -m "$C.isolation" "$ARCHIVES" "$o/isolation.csv"
"$P" -m "$C.design" "$o/C7_DRAFT.csv"
"$P" -m "$C.detail" "$ARCHIVES" "$o"
"$P" -m "$C.endpoint" "$ARCHIVES" "$o"
cmp "$U/panel_v.csv" "$o/panel_v.csv"
cmp "$U/panel_tail.csv" "$o/panel_tail.csv"
"$P" -m "$C.plot" "$ARCHIVES" "$o/onset.html"
"$P" -m "$C.guard" "$ARCHIVES" "$o/guard.csv"
ionice -c 3 nice -n 19 "$P" -m "$C.history" "$ARCHIVES" "$d/history.jsonl" --mib-s 1
"$P" -m "$C.project" "$d/history.jsonl" "$o"
"$P" -m "$C.enrich" "$ARCHIVES" "$d/history.jsonl" "$o"
"$P" -m "$C.contrast" "$o"
"$P" -m "$C.transport" "$ARCHIVES" "$d/history.jsonl" "$o"
for name in "$U"/*.csv "$U"/onset.html
do cmp "$name" "$o/$(basename "$name")"; done
```

原机批读使用低优先级，每秒 1 MiB，处理 20,070 MiB，避免干扰并行研究。独占离线副本可省略 `--mib-s 1`，计算相同。程序先处理 M V 与 G2 V 共 240 行，随后其他旧档。航点与估计器只读前 240 行，其他行不用于校准。临时输入不上传。若发生源损坏、错锚、截断、字段不兼容，应保留该源并记录原因，不为复现替换源。公开摘要可验证数据间关系，不能替代原件验真。

## 字段约定

- `history.csv` 用 source_sha、stage、block、arm、run_id、attempt 锚定来源。source_sha 是固定发布账本版本，运行版本、票据和原件关联由 sources 与旧 archives 复核。seal 是原 hashes.json 摘要。attempt=1 表示首次机会槽，不把后续 WALK 当重试。空值表示缺失、不适用或未进入，J 只表历史 V 或旧臂原始验收。历史各臂间可能共享区组。
- `votes_m.csv` 记录首条提议及其可见帧，`score_m.csv` 独立保存两个时钟和结局。lag_ms 为 SL 减首次受理。edge 时间相对 SL，限 2 s，floor_ms 为全程任务原点读数。M 中 walk_delay_ms 是首次可见推理延迟。agy_check.csv 的坐标差为本次减公开值。
- `prefix_check.csv` 时钟按任务原点 10 ms 每拍，后缀 ns 为同机单调差。snapshot 是公共侧决策状态摘要，非完整 MuJoCo 状态快照。visible 每源六帧，candidate_mapping 是去凭证的静态载荷。isolation 为删除后缀与定向破坏。v_clock 中若有 _ms 的绝对受理、推理、替换、应用时刻均以任务原点计，rl_delay、live、bind 是时长，old_x 与 old_y_mm、old_z_mm 都以毫米计。earliest 仅为理论下界。
- `panel_v.csv` 为首受理相对毫秒。t100_arm 是 TCP 在减去机身平移及初始杠杆刚体转动后的 X 残量，不能解释为某关节角。sync 采用下一行缓存的末端位姿与本行物心对齐。tap 表示原记录首碰 A，pre_tap 表示其前一行。near_tip 是物体包围盒最靠近负 X 的角点对近边投影，非接触支撑点。panel_tail 按任务时间，regrip_ms 为首次再闭爪指令，relift_ms 才含双垫、无支撑和高度见证。B_entry_ms 只看 y，B_support_ms 另看支撑。path_m 为 42 s 内底盘 XY 路程。
- `lift_v.csv` 的所有前向投影锁定在首次 WALK 受理机身系。pre、desc、lift 依次为预抓取、下降和抬升。forecast 字段仅使用可见数据，signed_true 为评分真值。eligible_before=0 表示在原约束下已可排除，−1 为尚不确定。carry_estimate 的 carried 是校准初始点经停靠传播的预测，非携物交付判据。所有线性量缺省 mm，vx 为 mm/s，带 _m、_rad、_um、_nm 后缀按后缀解读。
