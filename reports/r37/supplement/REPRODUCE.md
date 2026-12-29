# G4 补审复算与封存说明

**仅限只读分析。** 以下命令均不接入 ROS、XR、控制器或物理引擎，不消费许可。不得续跑、重积分、补格、重新签发，或用复算结果触发动作。请使用原始 LF 字节的干净导出。工作目录外另建只供复核用的临时目录，避免额外文件破坏清单。旧版和补审的清单分别验证。

## 1　核对版本和主审脚本

在已有完整 Git 对象且切到本次交接 SHA 的检出根目录执行。若主审分支不在本地，先用 `git fetch origin review/r37-g4-codex` 只取对象。不要合并。这里的 TIP 应与交接消息给出的完整提交一致。

~~~bash
set -euo pipefail
TIP=$(git rev-parse HEAD)
BASE=61cbcd58611b7e6d06c4a7ce7261194429934752
AUDIT=ba4b4d7e6c6867e8d3558e132ee2e0ba40627b51
TMP=$(mktemp -d)
mkdir "$TMP/base" "$TMP/result" "$TMP/audit"
git merge-base --is-ancestor "$BASE" "$TIP"
git diff --exit-code "$BASE" "$TIP" -- . ':(exclude)reports/r37/supplement/**'
git diff --name-status --no-renames "$BASE" "$TIP" |
  awk '$1 != "A" || $2 !~ /^reports\/r37\/supplement\// {bad=1} END {exit bad}'
git archive "$BASE" | tar -xf - -C "$TMP/base"
git archive "$TIP" | tar -xf - -C "$TMP/result"
git archive "$AUDIT" reports/audit_r37/g4 | tar -xf - -C "$TMP/audit"
A="$TMP/audit/reports/audit_r37/g4"
sha256sum "$A"/*
python3 -I -S -B "$A/review.py" "$TMP/result" > "$TMP/readout.json"
cmp "$TMP/readout.json" "$A/readout.json"
(
 cd "$TMP/base"
 python3 -I -S -B scripts/check_r37_plan.py
 for part in research.r36_j1_results.recount research.r37.recount_g0 research.r37.recount research.r37.synopsis research.r37.historical_check research.r37.archive
 do
   python3 -S -B -m "$part"
 done
)
~~~

主审文件均来自上述 AUDIT 对象，另存未合入。核对 48 个输入后，脚本输出逐字节匹配 readout.json。

|文件|SHA-256|
|---|---|
|README.md|`a34796ea32dc0880131f765e937abb472b5cc0f11a3f8c6da03bac8d238294ef`|
|public_sha256.json|`4a9e49b17babe5c98e9caf7205e269f073f999869d871c8206312313278fd40f`|
|review.py|`7bf7b8eaa8a336443bf0041f61fa566bae6760f802dddf4feaf351f25ef2991a`|
|readout.json|`b0744fe0179e2cd048ac9181e435f0de210b08def866a736ad2933d87de56cba`|

旧 [G4 清单](../manifest.json) 的 SHA-256 为 `03d1f4225f23ab8289009cf266221e05bbf6789eb2ba6ca7e63ffea8b067c64e`，严格枚举 229 个旧文件。旧版校验器在含 supplement 的新树上应拒绝额外成员，请在 BASE 导出中单独运行。补审[双清单校验器](seal_check.py)另核新树中 supplement 之外的同一批旧成员和字节、D/V 的 M/E/Q 绑定与监督时序、STOP、167 个任务来源摘要、额外依赖、补充文件集合、SHA-256、表格形状、站内链接及静态图。补审目录内的 `manifest.json` 排除自身和 Python 字节码缓存。验证不需要生成新清单。补审清单的外部锚是交接给主审的 Git 提交和清单摘要。

## 2　只用公开材料

在上述同一个 shell 继续，或在干净导出根目录运行括号内的复算。环境为 Python 3.11 或 3.12 标准库，无需私有文件、Git 凭证或网络。没有原机数据时，这一步能验证表间关系、决策前缀、配对统计与图，不能凭小表自行证明所有原始物理帧。

~~~bash
(
 cd "$TMP/result"
 python3 -S -B -m reports.r37.supplement.seal_check
 for part in audit_grip audit_feedback grip_chart audit_sense audit_contact curve exposure selection audit_support
 do
   python3 -S -B -m reports.r37.supplement."$part"
 done > "$TMP/calculations.log"
 cat "$TMP/calculations.log"
 sha256sum "$TMP/calculations.log"
 python3 -S -B -m unittest -v reports.r37.supplement.test_evidence reports.r37.supplement.test_denial
)
~~~

|入口|独立查验|
|---|---|
|audit_grip、audit_feedback、grip_chart|原索引、保护读数、时间/几何、最近对照、发布与实际选拍、V17 图|
|audit_sense|每个提示、前窗条件、首次分歧、掩帧、图龄与持有反例|
|audit_contact、curve|施力时钟、逐步运动学、接触码、动量、可识别性、V02 图|
|exposure、selection|从可见前缀复算四规则、首次分歧、配对和缺失界、选点摘要与历史对照|
|audit_support|对齐原选择、开爪、脱垫和首次桌面接触，重算当前、无噪声及积分标签|
|test_evidence、test_denial|11 个证据与时钟测试及 5 个拒绝启动测试，含篡改、未来帧、跨目标、伪授权、重复请求和缺证|

这些测试位于补审目录。原 GitHub 工作流的 pytest 路径为 tests，不能声称它自动收集了这里的 16 项。另行实测标准库命令全通过。禁止把通过测试解读为通过物理准入。

## 3　原机私有档案可用时

已有原机路径映射的研究账户可在同一 shell 继续。先指定原研究树既有虚拟环境中 Python 的绝对路径到 PY。RAW 为封存的 J1 目录，R34 指向包含 confirm34_deployable 的旧研究目录，D/V 及原会话状态通过既定只读路径取得。保持原文件及 STOP 不变。原机复算使用 CPython 3.11.18、NumPy 2.2.6。各输出路径必须是全新目录，以下仅向临时目录写脱敏结果。

~~~bash
test -x "$PY"
test -d "$RAW"
test -d "$R34/confirm34_deployable"
export RAW R34 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
(
 cd "$TMP/result"
 Z=reports/r37/supplement
 O="$TMP/reductions"
 mkdir "$O"
 for part in grip readings contact reach_inputs alignment feedback support
 do
   "$PY" -B -m reports.r37.supplement."$part" "$O/$part"
 done
 for part in grip contact alignment
 do
   diff -qr "$O/$part" "$Z/$part"
 done
 diff -qr "$O/readings" "$Z/sense"
 cmp "$O/reach_inputs/visible.csv" "$Z/visible.csv"
 cmp "$O/feedback/published.csv" "$Z/feedback/published.csv"
 for file in gates releases mask_runs
 do
   cmp "$O/support/$file.csv" "$Z/support/$file.csv"
 done
)
~~~

[私有读档边界](sources.py)先校验原 STOP、已消费票据、旧 229 文件和场景，再按旧清单读取字节。D/V 的 [1,987](../D/raw_index.csv) 和 [1,057](../V/raw_index.csv) 个原始文件索引是完整批次账本。此次 167 个任务摘要选用 1,458 条逐任务输入引用，其中 D 352、V 193、J1 241、R34 672，即 1,416 个不同内容摘要。该计数不包括公共代码、批次头、分配、脚本等另行绑定的输入。两种计数不可互换。J1 第 22 格缺原 causal.json，R34 一条没有任务原点，均未补造。另核对实际脚本行和扰动位。R34 未保留原相机传输包，只能按已封配置重建。

代码与脱敏提取结果冻结于 `0a36613172f18113429e2ffd8fc2fdf1ea1844bd`。实际在该 SHA 的干净导出执行 7 组读档，2026-12-29 07:44:47–07:46:04 UTC 全部逐字节相同。至 07:46:08，公开计算和单测已在 CPython 3.11.18、3.12.3 下各运行一次，合并标准输出均为 `3824b03edd7762ad5c20c1270a42a11264ef23538e44052ee9337da5d2033004`。这份日志只含第二节循环的标准输出。此前在临时独立副本中，重复创建清单、改写一位结局、新增或移走 CSV、引入符号链接、在旧清单范围混入文件均被拒绝。恢复测试副本后验证通过。

## 4　版本核对

[GitHub 推送记录](builds.json)留存仓库、工作流、分支、准确 SHA、运行号、事件、开始和更新时间。两次先登记再提交实现的本地提交随下一次推送到达，未各自触发独立 CI。最后的文档与封存提交号及其精确 CI 链接在外部交接消息中，避免提交引用自己的哈希。全部时刻均沿用原 T0。
