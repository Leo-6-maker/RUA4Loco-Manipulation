# R36-B G1 交接与复核结论

**提交独立 B 侧审查。尚不申请物理放行。** 截至本版，B1、H1 已走真实公共 Runtime 和 XR SDK 隔离回环。13 份历史原件复核未翻转可比的旧分数。五臂的真实策略同一性、H2 的实际候选差异和联合执行版本尚待 A v2 交接验证。当前没有 R36 物理结果。本文中的 G1 是审查关口，技能层沿用冻结 G1。

| 审查对象 | 锁定版本 |
|---|---|
| 主审及范围 | [041a27f22999d2f000b165526c8cb35815063980](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/041a27f22999d2f000b165526c8cb35815063980/docs/plans/R36B_G1.md) · [联合口径](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/041a27f22999d2f000b165526c8cb35815063980/docs/plans/R36_JOINT.md#joint-v2) · [仅离线授权](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/041a27f22999d2f000b165526c8cb35815063980/reports/audit_r36/G1_GATE.json) |
| B 树 | engineering/r36b-codex，从 5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef 独立新增，未改旧代码 |
| 第一份接口交接 | [5d2a8578ddbda959bb327296e8a8eb580bc91099](INTERFACE.md) · [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51957824358) |
| 首轮 B 实现及原机证据 | [a0b7bf14d896106bcae8c3ca98719f6b84ab3e11](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/a0b7bf14d896106bcae8c3ca98719f6b84ab3e11) · [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51959292616) |
| B 确定实现及更新证据 | [817c8c844ea32e3f8673b6703ba3a37c23f6eb99](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/817c8c844ea32e3f8673b6703ba3a37c23f6eb99) · [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51960018135) |
| A 首次 v2 数据 | research/r36a-agy 的 [7ec92c197b47bd41699c828b6f3c361c1512c243](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/7ec92c197b47bd41699c828b6f3c361c1512c243) · [CI 通过](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51959508510)。只读字段与输入，未导入其策略或未提交文件 |
| 结果版本 | 由本报告所在提交标识，见 git log -1 --format=%H -- reports/r36b/g1/REPORT.md。文件清单见 [manifest.json](manifest.json) |

## 实证结论

| 原件 | 物理与及时可信声明 | 旧口径完整验收 | G1 严格签收链 |
|---|---:|---:|---:|
| B4.3 R0 | 6/6 | 2/6 | 6 格 NA |
| B4.3 R1 | 6/6 | 6/6 | 6 格 NA |
| G3 XR F2 | 1/1 | 1/1 | 1 格 NA |

[13 格逐项比较](history.csv)与[原始审计结果](history.json)均可复算。12 个 B4.3 同属 F1 s0，只有 6 对，不能用这组天花板数据估计任务成功净增量。R0 的 4 格 busy 是已发后在收端被拒，旧结算为 unknown。R1 获益限于旧验收。所有旧档缺 G1 独立的发布、冷查询与调用方签收三件套，旧终态实际落盘和本次冷查询相符也不能据此回填新回执。

[G3 时序](HISTORY.md)表明第一次收端开爪后 142 ms 脱垫。76 ms 被动回触分为仍受力的 54 ms 和结束后的 22 ms。下一次闭爪后再触垫属主动重抓，双垫悬空持续 1.968 s。合成反例在 800 闭爪、810 才触垫，修订后被动段为空。SL 配置仍为 210 步，按执行顺序预计 209 步，历史没有 SL 样本，实测为 NA。

[控制列复核](CONTROL.md)核对 55,380 个反馈拍。FEED 42 用前一物理步的机身四元数恢复 yaw，6 用此前生效命令恢复，7 用前一驱动时限恢复，45 由独立根位姿、IMU 偏置、行走状态与足接触恢复。52 个单列变异均拒绝。1,157 条收端记录有 250 条强驱动证据、903 条间接证据、4 条明确忙拒。两次只读原件导出逐字节一致，随后又复查一次。新物理启动、重采、真机、真实授权消费均为 0。

## 公共接口如何避免混淆

[选择器视图](INTERFACE.md)只给当前意图与可见事实。旧 v1 负控仍得到同拍原语 6/10、阶段 9/10 一致，13 个非空预期 ID 非单调。B 方使用五个历史几何重建合成时钟与局部状态，独立让冻结控制器和 [Common](../../../research/r36b/g1/provider.py) 走到首个非空包。[完整 12 维包和逐拍状态](probes.json)的十个基线例逐拍一致。此检查未使用 A 尚未交付的 v2 期望表。随后针对 A 正式 7ec92c19 输入另做[独立第二组复核](fx_v2.json)，冻结步骤与 B1、H1 仍是 10/10 逐拍一致，5/5 继承相等，含完整状态摘要和 12 维字节比较。重建中局部快照只用于 CPU，不对物理入口开放。

| 几何 | B1 首包及拍 | H1 首包及拍 |
|---|---|---|
| FX01 | MOVE 1005 @2628 | MOVE 1005 @2628 |
| FX02 | MOVE 1003 @2049 | 2049 空拍进入 RELEASE，GRIP 1003 @2050 |
| FX03 | GRIP 1004 @2301 | GRIP 1004 @2301，双方 2300 先空拍 |
| FX04 | WALK 1011 @2741 | GRIP 1011 @2741，双方 2740 先空拍 |
| FX05 | WALK 1013 @3001 | 交权 1013 @3000，未开爪 |

H1 继承夹具在五例都与 H1 相同，开爪后仍等到进入 RELEASE 满 35 拍。上限 3 次恢复。1005 在 2628 的下降起点为 544.8 mm。连续忙 45 拍，再观察为 544.35 mm，保留原起点。2629 为首见活动 ID，仅是代理。撤回 1006 消耗编号，保留既有起点、观测和先前已提交动作。负控发现提交后可重复附加写时钟的风险，现要求同一提议对象仅绑定一次，活动反馈须晚于最后写前帧且发出及到达时间不早于实际发送。未确认的新下降不覆盖内部上一次有活动证据的记录，动作不确定时不增设 H2 干预。

总源龄 t−s 与图像沿用龄 t−u 在正常和下一拍丢帧分别是 3/0 与 4/1。按反馈流更新，连续六个独立源才开放额外提前 RELEASE，仍须由 A 判断几何。等待上限 18 拍含陈旧最多 8 拍，以经过拍计。目标、授权代、放置轮次变化隔离历史。D3 限 B 桌离垫且未超恢复上限。F4 以 1060 生效，首次选到 1062 时状态机才消费变更。[事后命令表](../../../research/r36b/g1/join.py)分别核提议、写前、收端、强驱动、代理机会和评分目标。门控维持 25 ms 与 100 ms，4198/4199 可提议，4200 仅允许无动作的新鲜成功声明，4201 不可追加。首次驱动边界沿用 [前后一步回归](../../../tests/r36b/test_evidence.py)。

## 公共执行与终态

- [XR 回环](xr.json)共 12 个会话。真实 SDK 版本 6865484ca739228f814a6a1485e0d66db23846c5，私有网络仅 lo，最小设备集，只读工作树和 SDK。合成反馈、匿名本地 socket 与内存接收端。三个真实组合 S、00、01 分别跑 0/40 ms 起始和 40 ms 放置。竞争对的前三个候选一致，R0 发 1002，R1 在忙位变化后撤回。另一次撤权中旧所有者探针 1002 返回 PERMISSION_DENIED，换权后只发 1003 CANCEL、1004 交权。回环实收 25 个非空包，12 次持久重放一致，144 个证据变异被拒。EOF 均不授成功。
- [分配与脚本](../inputs/allocation.json)保持 32 块的四层、相位、种子、目标、顺序。[CPU 预检](precheck.json)160 格每格两种合成前缀，64 对同决策 R0/R1 候选到首次仲裁前逐项一致。00/01 为 32 对真实 H1，10/11 为 32 对强制继承 H1 的接口夹具。后者只有 22 个区组实际到达一次可选点，不能把没有机会算成 H2 成功。真实 H2 运行数为 0。
- [盲判与结算](GRADING.md)先独占写入分配票，保存匿名物理判定，再核执行和公共终态。[22 个实测合成案例](terminals.csv)每行都是独立的固定分母测试。丢 ACK 时物理真、已提交、重启可查，签收和完整验收仍未知。安全数据不全没有成功贡献。违规明确则判失败。分开记录原始物理与计入主表的得分。新级别的真实运行耗时与预算收益均未测。
- [环境](environment.json)固定 11 项冻结资产、30 个缓存文件、SDK、脚本、数值库及实际分派。OpenBLAS 0.3.29 构建默认 Haswell，实测 SkylakeX 单线程。另以 [Nehalem](xr_nehalem.json) 重做同样 12 个隔离回环。两边各自落盘重放一致。跨内核比较 57 条所存候选或空值，两个起始会话第 2 拍 1002 的三个参考分量各差 1 ULP，未放宽同环境逐包比较。[单次许可检查](../../../research/r36b/g1/authority.py)只在临时目录用 CPU 回调测试，含 Linux 实锁、空授权、错 SHA、重复消费和异常熔断。没有生产消费记录。

## 联合关口与复算

B 侧真实 H2 入口要求固定的模块级 select(view)、源码与依赖、函数体、版本和配置。当前无联合锁，入口拒绝替身。A 输入已就绪，仍需第二份选择器、期望表、确定代码 SHA、清单和 CI。此后只允许由 Codex 从通过 CI 的 B 提交新建 integration/r36-joint，按清单核 Git blob，再核 A 五个 FX 与 10 个基线、真实 H2 公共动作首差、D2/D3、完整 XR 会话、160 格真实身份、默认关闭的联合启动器与执行锁。由 agy 只读复核。未建联合树，未锁联合执行 SHA，未申请或执行试点。当前证据不能判断 H2 能否救回交付、是否会损害已有成功或联合干预的物理净增量。

原机完整回归 1,545 通过、8 跳过，含 G1 新增 121 项。CI 1,544 通过、9 跳过，另核 R34 账本 404 条。跳过项见 [本地摘要](checks.json)。最初全仓收集遇到旧同名 test_contact.py，已只在 G1 新目录更名并重新全跑。以下命令在已同步依赖的原机 B 树根目录运行。隔离 SDK 回环内置共享锁。墙钟与会话标识随运行变化，回放要求同一记录的观测和候选精确一致。异常表的残缺流反例会让盲评子进程报告 partial frame，父进程保留失败。

```bash
set -euo pipefail
source .venv/bin/activate
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
D=$(mktemp -d)
R=reports/r36b/g1
python -m research.r36b.g1.interface | cmp - "$R/sequences.json"
python -m research.r36b.g1.interface --fields | cmp - "$R/fields.json"
python -m research.r36b.g1.probes | cmp - "$R/probes.json"
python -I -B tests/r36b/g1/fx_exchange.py | cmp - "$R/fx_v2.json"
python -m research.r36b.g1.environment | cmp - "$R/environment.json"
flock -w 300 "$HOME/.cache/rua/r35-physics.lock" python -m research.r36b.g1.matrix | cmp - "$R/precheck.json"
python -B research/r36b/g1/loop.py > "$D/xr.json"
python -B research/r36b/g1/loop.py --portable-cpu > "$D/xr_nehalem.json"
python -I -B tests/r36b/g1/emit_cases.py | cmp - "$R/terminals.csv"
ruff check .
ruff format --check .
python -I -B scripts/check_r34_ledgers.py
python -m pytest -q -rs -p no:cacheprovider
```

FX v2 脚本要求本机 Git 已获取 A 的固定提交。私有存档的精确命令和复算边界见 [历史复核](HISTORY.md) 与 [控制复核](CONTROL.md)。SHA 清单覆盖 G1 文件，排除清单本身。联合候选与结果 SHA 应在联合树另发，不能用本次 B 独立提交替代。
