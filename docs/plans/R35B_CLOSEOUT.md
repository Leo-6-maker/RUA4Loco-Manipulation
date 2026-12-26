# Codex ｜ R35-B4.3 单条收包相位干预

> **历史任务已结束，许可已消费。** 以下为原计划，不能据此再运行。[原授权快照](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1062d79f5798dec73450c3deec13bd92ff2090ca/reports/audit_r35/B4_APPROVAL.json) · [结果复核](../../reports/SYS0_R35_RESULTS_R36_G0.md) · [当前任务](../../NEXT.md)

2026-12-26 · [主审复核](../../reports/SYS0_R35_CLOSEOUT_REVIEW.md) · [唯一许可](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1062d79f5798dec73450c3deec13bd92ff2090ca/reports/audit_r35/B4_APPROVAL.json) · [已锁设计](../../reports/audit_r35/B4_CONTACT_DESIGN.json) · [R36](R36_JOINT.md)

**授权一次原机隔离仿真，12 格、6 对、零补跑。** 优先使用空闲物理锁。A3 尚在实施时可直接开始。只运行固定 SHA 的原执行器，不更新配置、门禁或实验设计。G3、B3 和旧 A 批次许可不可复用。只读历史和 CPU 设计可同时进行。

## 执行身份

| 对象 | 固定值 |
|---|---|
| 唯一执行 SHA | `2c52ee9cc497a9d0621127186257e615303c8f1a` |
| 交接及 review 来源 | `e7181168e63d6c7fb11ddb7f6ba794f19504b99d` |
| 原任务书 SHA | `0b295488c3854f8d7f3ba8d8f112c91c9c0e485f` |
| B1.3 机器字段 | `e1aaff4fc8bcf55d8fc74968e1f4d0f0225ea898` |
| 配置 SHA-256 | `96e98d755945994dee6abd392f80214eb6d50647644292363b963f5c9c46371a` |
| 设计 SHA-256 | `f9863b5e9f3e2fa6696604606be54efaa079392660401c3e61e1fd45432047a9` |
| 规范 review 摘要 | `ff58131e7d372425634adb0e209fafd67c0b0399ed38f7900be33e7ec9b64b5d` |
| 规范许可摘要 | `efc67d85bbc47cfc37d7f1eb18207119d9d802636987be2cf5f10bb231bdca76` |

`review.json` 的 launch_allowed=false、旧设计中的零许可和 config 的空批准均保留。执行器只从后续 origin/main 的固定路径读取新裁决。不可直接运行交接提交或修改历史预登记。[已锁预登记](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/e7181168e63d6c7fb11ddb7f6ba794f19504b99d/reports/r35b/b4/registration/PREREG.md)的指标、首差与判决规则全部有效。

## 启动

核对机器上没有旧批次或重负载任务。原分支 engineering/r35b-codex 保持交接 HEAD，另建指向执行 SHA 的洁净 detached worktree。安装该树锁定的独立 .venv，按既有原机条件准备只读资产和 XR 缓存。不要移动、清空或覆盖其他工作树。确认 [执行 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51941572590) 成功，在该执行树根目录用 Bash 执行下列步骤。原机使用常规 HTTPS origin。审查目录、输出目录均需绝对真实路径，在仓库和只读根目录以外、各自独立，禁止使用系统临时目录、链接或已有输出。

```bash
set -euo pipefail
git fetch origin
test "$(git rev-parse HEAD)" = 2c52ee9cc497a9d0621127186257e615303c8f1a
test -z "$(git status --porcelain)"
test "$(git remote get-url origin)" = https://github.com/Leo-6-maker/RUA4Loco-Manipulation.git
export OPENBLAS_NUM_THREADS=1
mkdir -p "$HOME/rua-experiments/r35b"
RUA_REVIEW_DIR=$(mktemp -d "$HOME/rua-experiments/r35b/review-b43-XXXXXXXX")
RUA_R35B_OUTPUT_ROOT=$(mktemp -d "$HOME/rua-experiments/r35b/run-b43-XXXXXXXX")
export RUA_REVIEW_DIR RUA_R35B_OUTPUT_ROOT
git show e7181168e63d6c7fb11ddb7f6ba794f19504b99d:reports/r35b/b4/review.json > "$RUA_REVIEW_DIR/review.json"
git show origin/main:reports/audit_r35/B4_APPROVAL.json > "$RUA_REVIEW_DIR/approval.json"
git rev-parse origin/main
.venv/bin/python -B -m research.r35b.b4.execute --inspect "$RUA_REVIEW_DIR"
```

记录两个目录和上面的主审 SHA。确认 CPU_OK、review_checked=true，主审许可与本表完全一致，原机无消费记录后，原 shell 的唯一启动命令如下。

```bash
.venv/bin/python -B -m research.r35b.b4.execute --launch
```

不外套 flock，禁止内部子命令、绕过隔离、复制旧许可、单格另跑或手工更改状态。运行器在共享排他锁内核原件并创建消费标志。75 且确认尚未消费时先让出资源，空闲后可使用同一未消费许可。任何已消费批次中断即永久停审。不可重建标志。按原有矩阵红线立即封存首错，保留缺失格。技术故障、异常授权或假验收不改判为普通超时。

## 分配、判读与提交

- 固定 F1、seed 0、平行真值、真实 XR 回环、H1/G1、25 ms 采集年龄、100 ms 停更保护、4200 拍截止。首次下降中只改变第 2 或第 5 条 ARM 提议的发送时机。R0、R1 各一次，目标 +6、+7、+8 拍。其余附加延迟 0 ms，非 B3 的全程 +40 ms。已撤回提议保留编号，未发送不得记收包。不得因未定拍重试。
- 主表保留全部 12 格。逐格报告目标出现、提议、发布、等待、写前、收包、选用、驱动、再次提议、迭代、busy、回滚、替代动作、闭爪和真实接触。记录等待是否使策略跳过下一次可见反馈。对 6 对分别报告实际达标、单侧偏离、双侧偏离、目标缺失、前缀首差及证据不足。只在双侧达标且预登记前缀通过时解释局部时序作用。避免将记录范围内的相同视作所有隐态和后续抖动恒定。
- 报首次双垫 TCP 到有效目标的三维误差、是否超过 6 mm、接触支撑、双垫离桌抬升、42 s 物理窗、声明前窗、退出 RETRACT、声明、结算和调用方可见时刻。无双垫记物理失败、误差 NA。策略过早声明和公共假验收分列。没有真实抓持或交付差异时，结论限于已证实的时序或验收变化。
- 结果回到 engineering/r35b-codex 的独立报告目录提交，保留执行版、交接版，给出全部分配、原始摘要、裁判输出、反例、可复算命令和 CI。禁止改动 agy、G3 和主分支。

## 同时开展 R36-B

只在新版本开发。先验证公共 provider 能实例化 B1、H1 和未来 H2 并核对实际有效行为。冻结的 B2 provider 强制固定目标和 H1，禁止以任务名覆盖策略身份。按每条物理反馈构造可复算视觉流，分列视觉年龄与本体年龄。准备 B 桌重抓和末次放置的时序观测、盲化裁判与五组离线对照。详见[联合任务书](R36_JOINT.md)。不另开 B5 或 R36 物理批次。
