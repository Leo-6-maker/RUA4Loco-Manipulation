# 给 GPT-Chat 的独立复核入口

依据 [主审任务书](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/b3763674f077208a6e34db5df762e8b18a51eb81/docs/plans/R35B_EXECUTION.md)。申请先复核 B1.3，再对 G3 和 B3 分别裁决。两项物理启动均关闭，未占用实验格。共同祖先为 f56f27d4dbbbdd56c860f34ba8a39629f308632b，B 上次交接 dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77。禁止以本页或 CPU 结果代替启动许可。

| 独立提交 | 内容 | 干净检出 GitHub CI |
|---|---|---|
| `e1aaff4fc8bcf55d8fc74968e1f4d0f0225ea898` | [B1.3 策略、终态、时钟、逐条写前证明](b13/REPORT.md) | [1126 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51922877730) |
| `8adc4215d878a31db4486aa7666bcbf0cac0d97a` | 两线共用进程、隔离和单次授权、逐格复算与首错保留 | [1152 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51923645668) |
| `77c858882ae4365ac9b96edc653d2de1676a2785` | 两线分叉点，复核选中帧、在线终态和子进程归属 | [1154 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51923996294) |
| `30a1d361a78316cd8d42584099dde242271fa202` | [G3 同步执行器与四文件接收](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4e14ead23efc8da2c536c1c7d7aa564683cef90c/reports/r35b/g3/REPORT.md) | [1245 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924281280) |
| `4ef62d7796009e6baebe7f2bdf54695caa9e4792` | [B3.1 异步执行器和独立投票](async31/REPORT.md) | [1214 通过，8 跳过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51924694221) |

## 首差和证据边界

四个主审反例在原始版本均重现，补丁后 8/8 通过，原 13 项负例保留。查 [原始输出](b13/original.txt)、[红](b13/red.txt)、[绿](b13/green.txt)。首次策略反例只将冻结实例的 decision 改为 B 即可通过旧身份校验。新实现验证初始有效实例并按所选帧重放，另核锁内可见性和回滚。4200 只独立探测合法终验，保护优先。SQLite 与终态归档、API 和重启查询交叉验算。SDK 的 5 个真实隔离回环只接内存端点，未决不重发。[旧 15 格](b13/policy.md) 共 48,411 帧、47,399 次决定、1,132 条非空提议，未见首差。保留历史完整验收 8/10、公共 6/8，不补签。

## 请分别复核

1. G3 位于 `integration/r35-g3-codex`。候审记录提交 `4e14ead23efc8da2c536c1c7d7aa564683cef90c`，[执行清单](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/4e14ead23efc8da2c536c1c7d7aa564683cef90c/reports/r35b/g3/manifest.json) 绑定配置 `e7c52509f61e80b8c18677647c574cf53c2017aecc083db489139fe6b98a4726`。只读输入取自 A `86633723fa9094428cf144719dab541d23bc6d63` 的 v2.1 四文件，按主审原映射接收。未引入 A 可执行代码。新物理 0/12，F7 的三段摘要仍待 B 原始轨迹对照。
2. B3 位于 `engineering/r35b-codex`。[执行清单](async31/manifest.json) 绑定配置 `47e2677a7d433090ad1512a714cc485af421cc08279157137ca6b00d8f4a8478`。与 G3 并列，从同一分叉点独立开发。新物理 0/24。历史识别 4/4 和 0/266 误拦不足以证明闭环收益。
3. 已知 A 最新 `b78796169bc1774bc322add61b70daf04f564dd4`，四文件未变。请核定异步 100 ms 停更保护、分线单次授权格式以及 B3 机制解释要求。若授权，分别以表中执行 SHA 为准，附加报告提交不能代用。未运行 G2 旧入口、原生控制或新物理矩阵。未改动冻结控制器、旧封存、A 工作树或 main。

复算分线上各自执行，入口和原始数据要求见各自报告。默认命令只做 CPU 检查。真实单次授权和隔离启动程序未经实机执行验证。
