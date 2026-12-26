# R36-B 匿名物理裁判

依据 [R36 共同口径 §4](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/1062d79f5798dec73450c3deec13bd92ff2090ca/docs/plans/R36_JOINT.md) 和 [冻结 plant34.cpp](../../../research/r34/testbed/plant34.cpp) 的实录格式。实现见 [blind.py](../../../research/r36b/blind.py)，反例见 [test_blind.py](../../../tests/r36b/test_blind.py)。本模块不导入控制器、策略、旧裁判或 SDK，也不启动仿真。

```python
from pathlib import Path
from research.r36b.blind import score, at_tick

r = score(Path("anonymous"), [(0, (0.425, 0.900))])
# 固定物理结果后，独立结算时才传入声明的证据拍
claim_physics = at_tick(r, 4200)
```

调用者先核对原件摘要、任务脚本与已生效目标，再交给盲评层。输入为匿名目录与有序目标历史。首拍必须为 0，坐标为世界系米。变更在对应拍生效，窗口不能跨版本。评分不读取样本名、分组、阶段自报、命令 ID、是否发生 busy 或结算结果。外层须另核脚本、目标、代次、命令、4200 拍禁写、真实退出码及原件绑定。缺文件、结构错、非法时钟等抛出异常，外层应留在分母并标记未知。

## 原件与时钟

| 证据 | 用途 |
|---|---|
| `markers.csv` | 唯一 origin、保护标签和 simulation_end。起点由实测驱动周期和步号交叉确认 |
| `events.csv` | 只取真实受理的 grip、submit 及保护。核对物理步号、100 Hz 拍号和仿真秒。HOLD 不代表开爪 |
| `states.bin` | 全部 64 列小端双精度行。逐行检查连续步号、2 ms 时间、有限值和位掩码。物理窗、垫接触、抬升、落桌、跌落、接触回弹、里程和保护复算均来自此文件 |

返回时刻默认为从原件起算的绝对物理步 `k`。相对毫秒为 `2*(k-origin_step)`。区间均左闭右开。夹爪编码器列 45、46 是积分后读数，首次变宽或变窄记在该行末端 `k+1`。物体位置、速度、TCP、接触位按原件记录行归属，不插值推断步内先后。

- `attempts` 从实际闭爪受理起分段，逐次报告 A/B 支撑、单垫、双垫、双垫悬空及其持续时间。起点或前次开爪至本次闭爪的预接触另列，保留先碰垫后闭爪的情形。闭爪时 B 支撑的后续段另计 `b_regrasp_closes`。`recoveries` 仅计第一次以后的新闭爪，任务层重试预算由外层另核。
- `releases` 逐段保留开爪时有效目标、误差、物体 y 是否越过 0.45 m、与前一真实夹爪目标合并后的 release_b 触发条件、首个双垫丢失、首次全脱垫、再触垫、最终全脱垫、B 支撑区间和再触桌。每次开爪只向后查到下一次闭爪或截止点。开爪后的回弹可打断交付窗，单独回弹不计重抓。
- 从已受理 ARM 位移识别抬升后至开爪前末个负 dz、开爪后首个正 dz，另列实测 TCP 高度变化。它们是下降与撤臂的可见代理，不能仅凭 dz 证明策略阶段、撤臂验收或唯一内部求解时刻。
- `wrench_runs`、`slip_runs` 记录实际扰动标志持续区间。仅靠标志无法复原向量冲量。需在外层与冻结脚本、触发位置和时钟共同复核。里程 `task_path_m` 为起点至 42 秒前可见机身 XY 样本之间的弧长，不补缺帧。

## 主要终点及负例

1. 真实闭爪目标 <20 mm 后，必须有同一行双垫、无支撑且物体中心 z≥0.580 m。开爪目标 ≥35 mm。末次有效抬升至开爪时仍须保持至少一垫，开爪后必须观察到全部脱垫。中间全失垫且未再抬升时不计受控释放。新闭爪会重置整条义务。为审计这一保守定义，另列 `geometry_window_42`，它只要求历史中有同帧抬升及末窗合格，不验证末次恢复放手。
2. 相对步 [20900, 21000) 的每一行须有 B 支撑、无垫、水平误差 ≤15 mm、三维线速 <15 mm/s。晚于截止的静稳不能补分。`static_tail` 为该末窗，`physical_window_42` 加上末次闭爪链。`windows` 为所有有效的窗口右端点所在区间，便于冻结物理证据后查询各声明拍。首次达标和最终交付分列。
3. 独立复核起点后全部可见行，包含收尾。按冻结实现排除自碰、碰桌、非行走及非宽限期丢足、机身高度不在 (0.16, 0.50) m、倾斜 >28°、求解 >100 ms。另将物体触地列为任务物理违规。任何保护标记都保留，即使停机帧未写入状态文件。`at42` 叠加保护、物理违规和结束证据。`at_tick` 只看截至查询拍前已形成的物理窗和违规，声明可信性另核。
4. 缺末窗为 `at42=None`，主要成功记零。即使末窗完整，缺结束标记且尚未观察到违规也保留未知。保护、截断、没有最终放手和假成功均不可从统计分母剔除。

CPU 验证可在仓库根目录执行 `OPENBLAS_NUM_THREADS=1 python -B -m pytest -q -p no:cacheprovider tests/r36b/test_blind.py`。合成夹具覆盖再接触、重抓无抬升、先掉落再空开、错目标、旧目标窗口、末帧截断、阈值、保护缺帧以及与 busy 记录和策略结果隔离。它们不提供新物理实验结果。

## 两条已封存轨迹的只读复算

[历史明细与原件摘要](historical.json) 只用于核对读数，样本不进入 R36 分母。每条均在盲评前后验原件，首双垫、首抬升、首个合格窗右端、截止步、42 秒交付共 10 项与 [R35 时间表](../../r35b/b4/clocks/milestones.csv) 相符。随后用声明拍独立查询物理窗。两条原点均为 5750。

| 历史案例 | 首次合格右端 | 末次放手 | 末次完全脱垫 | 末段 B 支撑起点 | 末窗最大误差 | 声明拍物理窗 |
|---|---:|---:|---:|---:|---:|---|
| B3 XR +40 ms R0 第 1 次 | 15689 | 15480 | 15550 | 15561 | 4.766 mm | 2224 真 |
| G3 F2 XR | 16683 | 22245 | 22321 | 22334 | 6.036 mm | 3557 真 |

B3 旧结算为 unknown，物理交付成立，两种结果分别保留。G3 首次开爪 16495、全脱垫 16566，首次合格窗右端区间为 [16683,16957)。扰动标志为 [16955,17019)，此后又出现 [16992,17030) 的垫接触。B 桌真正重闭爪在 19890。第二段双垫悬空且 z≥0.580 m 的连续区间为 [20537,21521)，共 1968 ms。末个下降 ARM 受理 22015，末次开爪后 152 ms 全脱垫，随后正 dz 在 22420 受理，22505 首次测到 TCP 高于该段起点。合格窗右端从 22461 恢复，持续到 26750。仅凭这些时序不能将结果归因于某个调度机制。

原机仓库根目录复算如下。锁忙即退出，仅输出到标准输出。

```bash
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 nice -n 19 flock -sn "$HOME/.cache/rua/r35-physics.lock" .venv/bin/python -B - <<'PY'
from research.r36b import blind
from pathlib import Path
import csv, hashlib, json

root = Path.home() / "rua-experiments/r35b"
cases = [
    ("b3-ce7f2a28-run", "b3_xr_40_1_R0"),
    ("g3-ce7f2a28-run", "01055062be051190528a0de6"),
]
public = Path("reports/r35b/b4/clocks/milestones.csv")
with public.open() as f:
    ledger = {r["run_id"]:r for r in csv.DictReader(f)}

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verify(folder):
    seal = folder / "hashes.json"
    row = ledger[folder.name]
    assert digest(seal) == row["evidence_sha256"]
    hashes = json.loads(seal.read_bytes())
    for name in blind.FILES:
        assert digest(folder / name) == hashes[name]
    assert hashes["states.bin"] == row["states_sha256"]
    assert hashes["events.csv"] == row["events_sha256"]
    return {n: hashes[n] for n in blind.FILES} | {"hashes.json": digest(seal)}

records = []
for branch, name in cases:
    folder = root / branch / name
    fingerprints = verify(folder)
    r = blind.score(folder, [(0, (0.425, 0.9))])
    assert fingerprints == verify(folder)
    row = ledger[name]
    tick, rem = divmod(int(row["claim"]) - r["origin_step"], 5)
    assert rem == 0
    agreement = {
        "dual": r["attempts"][0]["dual_step"] == int(row["dual"]),
        "lift": r["dual_lift_step"] == int(row["lift"]),
        "first": r["first_window_end"] == int(row["window_end"]),
        "deadline": r["end_step"] == int(row["end42"]),
        "delivery": str(r["at42"]) == row["placed_at42"],
    }
    records.append(dict(run_id=name, files_sha256=fingerprints, anonymous=r,
                        agreement=agreement, claim_tick=tick, claim_window=blind.at_tick(r, tick)))
print(json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False))
PY
```
