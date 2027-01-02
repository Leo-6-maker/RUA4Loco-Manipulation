# R47-C 独立物理评分与盲态复核

阶段 0 仅验证了裁判、封存和无动作结算。**R47 的 D、P 新物理样本均为 0**。本次只读复算取自 R43 M，避开 R44 G2、R45 M 的 D 选点池。

## 判据

- [R36 匿名裁判](../../research/r36b/blind.py)按任务起点后的 21,000 个 2 ms 帧计时。要求最后 100 帧连续具备有效闭爪、双垫无支撑抬升、持物开爪和脱离证据，B 支撑、指垫无接触、水平误差 ≤15 mm、物速 <15 mm/s，并通过全程安全检查。新闭爪重新建立抓放链。F4 在第 1060 拍切至第二目标，窗口不能跨版本借用帧。截止后的帧只供安全等审查，不能补足末窗。
- [另一套原始切片算法](../../research/r36_j1_results/measure.py)逐项核对抓放链、有效时间区间、碰撞、跌落、路程和交付。[R37 实退检查](../../research/r37/retreat.py)从最后一轮开爪后受理的上提动作起量取位移。上升至少 40 mm、腕部相对 B 桌净空至少 20 mm、TCP 距物体至少 80 mm 且无指垫接触，要求动作期间连续 25 帧并在截止末窗保持。腕部度量限于注册场景的第六连杆胶囊。
- `stable_delivery_ms` 仅在 at42 成立时有值，取包含 42 s 截止的最后一段连续合格区间内最早满足 100 帧要求的时间。可与 `facts.first_window_ms` 不同。测试中曾在 40,202 ms 放稳，随后中断一帧，最终直至 42,000 ms 才重新达标。该时间是事后指标，禁止回灌决策输入。
- `delivered_exit42` 是 at42 与 measured_exit42 的三值合取。任一明确失败则失败，否则缺证为未知。交付、实退均不证明签收。D 不定义公共签收，P 的 J 还须拆盲后另行核实同一尝试的公共完整验收。

## 评分和结算顺序

1. 宿主保管本次任务、尝试、目标时序、实际退出码及三个原件的独立 SHA-256 索引。传入 [seal_raw](../../research/r47c/scoring.py) 的 `binding` 是不可读的关联摘要。真实任务由 `attempt_binding(assignment)` 计算，历史示例只使用原编号的摘要。目标坐标由冻结的 [goal_history](../../research/r36b/allocation.py) 展开。
2. 第一裁判通过 [freeze_physical](../../research/r36b/g1/grade.py) 在独立的匿名目录评分。第二裁判只取得投影后的状态、接受动作、保护、起点、HOLD、终点及物理目标族。它在当前进程计算，使用同一批原件。两算法独立计算，同源记录若系统性有误，两者可能同错。
3. 正常退出须有实际退出码 0、END、[R38 记录尾段](../../research/r38/tail.py)的完整帧数和末周期。HOLD 还须匹配 release 事件及后续控制权。缺少末段时，即使第一裁判的 42 秒快照为真，顶层结果仍未知。已观测到的保护、碰撞和落地单列。保留 `integrity_fault` 和出错环节，所有未知保留分母。主表只取顶层结果，不能用嵌套的 `primary` 值替代。
4. 结果以只新建方式落盘，摘要由独立宿主保存。拆盲时 `read_raw` 复核摘要、来源类型、关联摘要和输入索引。物理成绩与策略名、公共结算分离。宿主负责核实索引确属该次授权的采集目录和原始任务，摘要本身没有授权作用。函数不会读取策略、账本成绩或回执。
5. 无动作演示专用的 `seal_synthetic` 与 `settle_synthetic` 只接受独立的模拟格式。缺签收、过期尝试、证据被改写、未通过验收均不得报完整成功。公共 TaskResult 仅携带任务号，宿主必须从同一次 Prepared 执行取得回执。缺失实退时即使 verified 也不具备完整完成证据。该接口不提供原生写权或新物理签收。

## 只读复算

按原 run_id 字典序取 R43 M 前四条。逐条核对原索引中的输入、退出、状态、事件及标记文件。全部评分落盘后再读取旧 independent.json，对比 facts、exit、attempts、windows，四条全字段一致。旧 independent.json 未列于原 hashes.json，此处仅作交叉比较，不作为此次独立评分的输入。所选四条无完整性错误，第一条为落地，另两条未放稳，第四条达到交付与实退。

| 原编号 | at42 | 实退 | 持续放稳达标时间 | 匿名复算 JSON 的 SHA-256 |
|---|---|---|---|---|
| 00d5e4dbab0cbffa593afe8f | 否 | 否 | — | `7710906d9df8d72a21080598951dc702c90c511c34fade4d838e26420cca8e71` |
| 0937d45dd4db3be5d28f59d2 | 否 | 否 | — | `53cf6a3099c168b00b0e05e8ec31fefb474c259fbb2a7e8c237bad151b640b5b` |
| 0abd881de439767551595dc4 | 否 | 否 | — | `dbb146afedc8c8732be15a101ac5b30494f6b68622504ad22a565ec367e6bca4` |
| 0bd006562fb522732ee138a5 | 是 | 是 | 35,380 ms | `642479e60bf1c059e886290c19d5af4d3197a33a6108b319a154182c1a499808` |

这些旧记录只说明本版裁判可复算历史原件。不能推断 R47 的任一路线有物理增益，也不计入新任务成功数。

## 复现

在研究树根目录执行。评分代码首次提交为 `a3d79a76e6147b659209f8d0e87df1d6ff62cc4f`。无动作测试 31 项通过，覆盖单帧残缺、END 后追加普通标记、错误截止、抓放链断裂、未撤臂、保护中断、跨任务与跨尝试证据、未签收和重复封存。历史命令需要原机只读档案，临时目录仅保存此次复算副本。

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/r47c/test_scoring.py
.venv/bin/python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from research.r37.records import check, data, digest, sha
from research.r47c.scoring import read_raw, seal_raw

base = Path.home() / "rua-experiments/r43-agy-v1-M"
names = ("states.bin", "events.csv", "markers.csv")
with TemporaryDirectory() as temp:
    pending = []
    for folder in sorted(p.parent for p in base.glob("*/inputs.json"))[:4]:
        raw = data(folder / "hashes.json")
        for key in (*names, "inputs.json", "termination.json"):
            check(raw[key] == sha(folder / key), "original hash")
        cell = data(folder / "inputs.json")["cell"]
        code = data(folder / "termination.json")["exit_code"]
        check(cell["run_id"] == folder.name, "historical source")
        args = dict(evidence_kind="historical", binding=digest(folder.name),
                    sources={k: raw[k] for k in names})
        dest = Path(temp) / (args["binding"] + ".json")
        lock = seal_raw(folder, dest, template=cell["template"],
                        origin_step=cell["origin_step"], exit_code=code, **args)
        pending.append((folder, dest, lock, args))
    for folder, dest, lock, args in pending:
        result = read_raw(dest, lock, **args)
        previous = data(folder / "independent.json")
        same = all(result[key] == previous[key] for key in ("facts", "exit", "attempts", "windows"))
        print(folder.name, lock, same, result["at42"], result["measured_exit42"],
              result["stable_delivery_ms"], result["reason"], result["floor_drop"],
              result["collision"], result["integrity_fault"])
PY
```
