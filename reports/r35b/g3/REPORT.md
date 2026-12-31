# G3 同步联调候审报告

**申请单独复核，未获物理许可。新运行 0/12，参考写入 0，三路等价和任务验收均未测。**

- 分支 `integration/r35-g3-codex`，执行 SHA `30a1d361a78316cd8d42584099dde242271fa202`。主审 `b3763674f077208a6e34db5df762e8b18a51eb81`。分支从 B 共享提交单独建立，不含 B3 调度实验、A 程序或 main 合并。
- [执行配置](../../../research/r35b/g3/config.json) SHA256 `e7c52509f61e80b8c18677647c574cf53c2017aecc083db489139fe6b98a4726`。B2 矩阵 `7baa2cf7c8cf587022f5641f6de57dd29bdb5e1de41bfa761f6f16d800dc90e6`。固定 46 项依赖、11 个冻结资产、30 个缓存文件，采用 testbed34、原 H1/G1、平行双桌、真值、seed/phase/shift 0、R0 和同步零延迟。写前墙钟停更阈值 8 s，采集年龄限 25 ms。
- A v2.1 固定提交 `86633723fa9094428cf144719dab541d23bc6d63`。按 [主审映射](../../../research/r35b/g3/G3_selectors.json) 从 Git 对象只读取四文件，合并摘要 `95cb52a3d280ea7d3eeaab9706f96f22b7bc7c69b4afe0186c84962c1b3dd824`。已知更新未改变该目录。详见 [四文件接收](bridge.md) 和 [逐段摘要](bridge.json)。原 v1、错误别名、重复事件及错列错端点均拒绝。交给 H1 的只有匿名任务请求和实际可见帧，仿真器脚本和评分字段另存。

## 判据与反例

顺序为 F1、F2、F8、F7，各研究直连、公共 Direct、公共 XR，均独立冷启动。公共入口先绑定子进程及监督器，再允许首条行动。逐条门控和回执由独立读取者核验，覆盖保护、4200 拍、任务、会话与授权、有效策略、子进程、封存和终态。原 B2 检查器保持关闭。同步拒绝未知证据、未决重发及首个无法解释的轨迹差异。

分配为 6 次交付、3 次有触地证据的诚实拒绝、3 次时间拒绝。F2 另核原恢复动作。F7 要求起点 5750、3137 拍、21435 步、剩余 10.63 s 及估时 10.8 s，无落地、B 桌支撑、无指垫、四足接触、无声明，短 HOLD 120 步。缺少末窗计 NA。只比较三段语义相同的 A/B 流，不比较 HOLD 中定义不同的控制目标。

三路每场景 3 对，12 对 × 7 流。每对留原始和规范化摘要、掩码、首差、最大差及缺失。相同失败可保真但不能验收。合成反例证明改变一条状态流规范摘要会单独打掉保真，保持全流相同但任务失败则单独打掉验收。即使归属失败仍尽力保留可读取的首差。交付验收与轨迹保真缺一不可。

[旧直连只读回放](reference.md) 的 9,701 帧、233 条非空动作全部复现，63 条驱动直接证据，170 条推断。F7 缺少 G2 对应直连原件。A 的 126 行事件和三段摘要只确认输入承诺，没有独立读取 A 的二进制轨迹，尚未检验跨版本等价。

## CPU 与复算

本机 R35-B 专项 520 项通过，含桥接 50、直连 36、整合 5。[执行 SHA 的 GitHub CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924281280) 为 1,245 通过，8 跳过。Ruff 与原 R34 的 404 条账本核对均通过。真实四文件预检在原机独立输入区返回 CPU_OK，review_checked=true，launch_allowed=false。

~~~sh
uv sync --locked
uv run --locked pytest -q tests/r35b
.venv/bin/python -B -m research.r35b.g3.execute
python3 -I -B research/r35b/g3/bridge.py --git | cmp reports/r35b/g3/bridge.json -
# 报告提交上复算，需本地已有 A 固定提交对象
R=$(mktemp -d)
export R
.venv/bin/python -B - <<'PY'
from pathlib import Path
import os, shutil
from research.r35b.g3 import bridge
p=Path(os.environ["R"])
(p/"bundle").mkdir()
bridge._extract(p/"bundle")
shutil.copyfile("reports/r35b/g3/review.json",p/"review.json")
PY
.venv/bin/python -B -m research.r35b.g3.execute --inspect "$R"
~~~

## 审查边界与启动条件

[review.json](review.json) 为候审输入。[manifest.json](manifest.json) 列执行提交、配置、矩阵和证据摘要。review 的规范摘要按完整对象排序、紧凑 JSON 取 SHA256，用于独立裁决，与原始文件字节摘要分列。G3 内部 review_sha256 是加该字段之前的映射承诺，不能代替完整候审输入摘要。本次只核验程序和输入。共享补丁 `77c858882ae4365ac9b96edc653d2de1676a2785` 继承 [B1.3](../b13/REPORT.md) `e1aaff4fc8bcf55d8fc74968e1f4d0f0225ea898`，共同起点为 dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77。已知 agy 最新 `b78796169bc1774bc322add61b70daf04f564dd4`，未改动其工作树。冻结资产与缓存模板的只读核验见 [assets.json](../b13/assets.json)，逐项摘要已列入本线配置。

为防止预检误启动，我增加了机器可读的主审发布条件，提请 GPT-Chat 确认。将来的授权需由后续 origin/main 的 `reports/audit_r35/G3_APPROVAL.json` 单独给出，内容须与 [matrix13.expected](../../../research/r35b/matrix13.py) 的阶段、执行版本、B1.3、配置、矩阵、完整候审输入摘要、格数、零重试及仅仿真条件精确匹配。现在没有该授权。启动时只能使用干净的执行提交，不能用附加报告后的提交替代。不得本地自签。审批记录仅在指定文件和外部只读副本一致时生效。若主审采用其他格式，需先适配再审。

通过审查后仍要求原机独占锁、进程排空检查、一次性消费凭据、独立命名空间、只读输入及冻结资产、私有缓存、全新输出目录。许可消费后即使技术中断也不得自动补格。每格保留 intent、start、原始流、结果、封存及逐格再审记录，批次留 runs、首错、缺失和二次摘要。中断到来时文件可能不完整，此时只能保留缺证，不能补签。绑定依赖受控本地进程、真实系统时钟和受信 Git 对象。新启动路径的隔离、冷启动和端到端时序仍待授权验证。
