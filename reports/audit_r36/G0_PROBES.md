# 固定提交的独立复核与合成反例

[主审结论](../SYS0_R35_RESULTS_R36_G0.md) · [联合接口与权限](G1_GATE.json) · [原试点表](PILOT32.csv)

在已获取五个提交的完整克隆中运行。脚本从 Git 对象读取固定版本，临时导出文件，只执行 CPU 计算。使用 NumPy，不需要 ROS、原机控制器、物理进程或新仿真。主审核对时用 GitHub 取得相同版本的文件，在独立目录运行计算部分。下列命令为仓库用户提供 Git 读取入口。只执行审阅过的固定代码。

```bash
set -eo pipefail
git fetch origin
git show origin/main:reports/audit_r36/G0_PROBES.md | sed -n '/^```python$/,/^```$/p' | sed '1d;$d' | uv run --locked python -I -B -
```

## 输出与局限

- B1/H1 的 10 个局部决策用冻结控制器和公共 decision_step，从给定阶段开始。校正不可达的绝对时间为 shift=0，保留任务拍，混钟反例把视觉延迟塞入本体时钟。行内未知量仅填入本例未使用的中性值。检查阶段、原语、编号、MOVE_ARM 参数。五个快照没有完整可达前缀。FX05 的 OP_RELEASE 交出控制权。
- D2 逐拍异常流每 9 拍有 1 个更新，旧候选用 162 拍进入 RELEASE。另测首次支撑、迭代上限及失效事务。D3 用 7 行历史几何和预算合成静止、无垫、B 桌支撑观测，四列分别把数字 0、3、4、5 传给同一旧参数。此处刻意固定其余输入做灵敏度分析，不能计作带噪配对或新增结局。
- A3 只调用 v6 的原始流校验函数。B 只调用汇总校验和回触搜索函数。旧版本放过合成错误即复现缺口，不推断其他校验函数也会通过。810 步测试中设下一次主动闭爪发生在 800，搜索函数未接收该边界。
- 逐行核对矩阵、语义和各自的原始摘要。F2、F3、F4、F6 有数字文本差异，合计 100 格。R35 只读公开账本。A3 前缀、FSM 和 plant 摘要按状态各一类。另两列是全程输入与提议，分叉后出现多类合理。B4.3 仅 axis=scheduler 的六行构成调度对照。
- 下方代码固定重现旧问题。修订代码请另写回归测试，不能改写旧样例以消去反例。未重积分、未运行 XR 和新物理。

```python
from __future__ import annotations
from pathlib import Path
import subprocess
import tempfile

sources = {
    "1062d79f5798dec73450c3deec13bd92ff2090ca": [
        "research/r34/common34.py",
        "research/r34/policies34.py",
        "reports/audit_r36/PILOT32.csv",
    ],
    "18a96c3b30bb6414b680cab144f81f42b4324f35": [
        "reports/r35a/a2_cf/prelaunch_7state_table.csv",
        "research/r35a/a3/scoring_a3_v6.py",
        "reports/r35a/a3/episodes_a3.csv",
        "reports/r35a/a3/homology_and_parity_a3.csv",
    ],
    "66535bf893020c097ef88bd358cf08e5e0f4ebc1": [
        "reports/r35b/b43/episodes.csv",
        "reports/r35b/b43/pairs.csv",
    ],
    "ccff4b01fd915f930f1a6473ce95b8f4941cc1c0": [
        "reports/r36a/pilot32_expansion_audit.csv",
        "research/r36a/build_r36a_analysis_and_fixtures.py",
        "research/r36a/policy_h2.py",
        "research/r36a/interface_r36a.py",
        "reports/r36a/fixtures/r36a_cross_interface_fixtures.json",
    ],
    "5c7bd5f664e4b6970acee6ce42d3ed64b269e1ef": [
        "src/rua/harness/mobile.py",
        "research/r36b/aggregate.py",
        "research/r36b/allocation.py",
        "reports/r36b/exchange/A36.json",
        "reports/r36b/exchange/compare.json",
        "reports/r36b/inputs/PILOT32.csv",
        "reports/r36b/inputs/allocation.json",
    ],
}
tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
for revision, filenames in sources.items():
    for name in filenames:
        payload = subprocess.check_output(["git", "show", revision + ":" + name])
        dest = root / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.write_bytes(payload)
from collections import Counter
import hashlib, json, csv, sys

read = lambda p: (root / p).read_text(encoding="utf-8")
sha = lambda p: hashlib.sha256((root / p).read_bytes()).hexdigest()
rows = lambda p: list(csv.DictReader(read("reports/" + p).splitlines()))
j = lambda p: json.loads(read("reports/" + p))

sys.path[:0] = [str((root / p).resolve()) for p in ["research/r34", "research/r36a"]]
from copy import deepcopy
import common34, policies34, math
from interface_r36a import TaskIntent, PriorCommandOutcome, VisibleObservation
from policy_h2 import R36PolicySession

IDLE = (0.0,) * 12
import ast


def section(file, start, stop):
    lines = read(file).splitlines()
    return "\n".join(lines[start - 1 : stop]) + "\n"


def function(file, name):
    tree = ast.parse(read(file))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(section(file, node.lineno, node.end_lineno), globals())


function("src/rua/harness/mobile.py", "decision_step")

src = "r36a/fixtures/r36a_cross_interface_fixtures.json"
assert sha("reports/" + src) == sha("reports/r36b/exchange/A36.json")
fx = j(src)["fixtures"]
old = j("r36b/exchange/compare.json")
print("A fixture sha256", sha("reports/" + src))
total = Counter()
for z, w in zip(fx, old["cases"], strict=True):
    o = z["obs"]
    i = z["intent"]
    prior = z["prior"]
    s = z["session_init"]
    t = o["tick"]
    predicted = z["expected_by_policy"]
    ids = [m["proposal_id"] for m in predicted.values() if m["proposal_id"] is not None]
    total["backwards"] += sum(u <= prior["last_proposal_id"] for u in ids)
    total["ids"] += len(ids)
    total["badclock"] += int(
        all(abs(o["sim_t_s"] - ((2300 + h) * 0.005 + t * 0.01)) > 1e-7 for h in range(-40, 41, 2))
    )
    for name in ("B1", "H1"):
        c = policies34.EqualSkillDecisionController(
            dict(arm=name, slot_b_xy=i["active_slot_b_xy_m"], duration_ticks=4200), 0
        )
        c._go(s["initial_phase"], s["initial_phase_enter_tick"])
        c.sub_iters = s["initial_sub_iters"]
        c.last_cmd_tick = s["initial_last_cmd_tick"]
        c.cid = prior["last_proposal_id"]

        def evaluate(mix=False):
            v = [0.0] * 52
            v[:8] = (
                t,
                11.5 + t * 0.01,
                11.5 + (t - (o["obs_age_ticks"] if mix else 0)) * 0.01,
                0.0,
                2,
                1,
                0.0,
                float(o["arm_busy"]),
            )
            v[8:11] = o["ee_xyz_m"]
            v[15:18] = o["base_xyz_m"]
            v[28] = o["feet_mask"]
            v[42] = o["base_yaw_rad"]
            v[45] = o["loco_settled_steps"]
            v[30:39] = [
                *o["obj_xyz_m"],
                *o["obj_vel_ms"],
                o["pad_contacts"],
                o["obj_support"],
                float(o["walk_busy"]),
            ]
            v[14] = v[48] = 1.0
            return decision_step(c, tuple(v))

        cc, p = evaluate()
        mix, _ = evaluate(True)
        op = ["NOOP", "MOVE_ARM", "CANCEL", "GRIP", "RELEASE", "WALK"][int(p[0])]
        q = predicted[name]
        a = w["probes"][name]["separate_clocks"]
        assert (
            cc.phase == a["phase"] and op == a["op"] and (int(p[1]) if p[0] else None) == a["cid"]
        )
        if p[0] == 1:
            assert math.dist(p[3:6], a["ref"]) < 1e-12 and abs(p[6] - a["duration_s"]) < 1e-12
        total["phase"] += int(cc.phase == q["next_phase"])
        total["op"] += int(op == q["primitive"])
        total["stale"] += int(mix.stale_wait_ticks > 0)
        print(
            z["fixture_id"][:4],
            name,
            op,
            cc.phase,
            q["primitive"],
            q["next_phase"],
            list(p[1:7]) if p[0] else "-",
        )
print(total)


def decide(session, t=2800, age=3, drop=False, slot=(0.425, 0.9), **kw):
    obs = dict(
        fx[0]["obs"],
        tick=t,
        sim_t_s=11.5 + t * 0.01,
        obs_t_s=11.5 + (t - age) * 0.01,
        obs_age_ticks=age,
        obs_dropped=drop,
        ee_xyz_m=[0.425, 0.9, 0.534],
        obj_xyz_m=[0.425, 0.9, 0.522],
        obj_vel_ms=[0.20, 0, 0],
    )
    obs.update(kw)
    intent = dict(fx[0]["intent"], active_slot_b_xy_m=slot, remaining_budget_s=(4200 - t) * 0.01)
    return session.propose(
        VisibleObservation.from_dict(obs),
        TaskIntent.from_dict(intent),
        PriorCommandOutcome("none", None, obs["epoch"]),
    )


def d2(n=2):
    return R36PolicySession("H2_full", initial_sub_iters=n, initial_phase_enter_tick=2600)


s = d2()
for k in range(181):
    r = decide(s, 2800 + k, age=3 + k % 9, drop=bool(k % 9))
    if r.next_phase != "DESCEND_PLACE" or r.proposal_id is not None:
        print("elapsed ticks", k, r.decision_choice, r.decision_reason)
        break
s = d2()
p = decide(s, ee_xyz_m=[0.425, 0.9, 0.540], obj_support=0)
s.commit(p.proposal_id, 1)
print(
    "first touch",
    decide(s, 2845, ee_xyz_m=[0.425, 0.9, 0.539]).decision_choice,
    decide(s, 2846, ee_xyz_m=[0.425, 0.9, 0.539]).primitive,
)
print(
    "cap",
    decide(
        d2(5),
        obj_support=0,
        ee_xyz_m=[0.425, 0.9, 0.600],
        obj_xyz_m=[0.425, 0.95, 0.587],
        obj_vel_ms=[0, 0, 0],
    ).decision_choice,
)
s = d2()
p = decide(s, ee_xyz_m=[0.425, 0.9, 0.540], obj_support=0)
s.withdraw(p.proposal_id)
q = decide(s, 2801, ee_xyz_m=[0.425, 0.9, 0.540], obj_support=0, epoch=2)
s.commit(p.proposal_id, 1, "busy")
print(
    "late commit",
    p.proposal_id,
    q.proposal_id,
    s.has_pending,
    json.loads(s.snapshot())["state"]["sub_iters"],
)


def d3(t=2800, n=0):
    return R36PolicySession(
        "H2_full",
        initial_phase="VERIFY_TERMINAL",
        initial_phase_enter_tick=t - 90,
        initial_recovery_attempts=n,
    )


print(
    "unsupported",
    decide(
        d3(), obj_support=0, pad_contacts=3, obj_xyz_m=[0.425, 0.935, 0.58], obj_vel_ms=[0, 0, 0]
    ).decision_choice,
)
for z in rows("r35a/a2_cf/prelaunch_7state_table.csv"):
    t = int(z["fork_tick"])
    actions = []
    for age in (0, 3, 4, 5):
        r = decide(
            d3(t, int(z["recovery_attempts_before"])),
            t,
            age=age,
            slot=json.loads(z["effective_slot_b_xy"]),
            base_yaw_rad=float(z["world_base_yaw_rad"]),
            base_xyz_m=[float(z["world_base_x"]), float(z["world_base_y"]), 0.325],
            obj_xyz_m=[float(z["world_obj_" + key]) for key in "xyz"],
            obj_vel_ms=[0, 0, 0],
            obj_support=4,
            pad_contacts=0,
        )
        actions.append(r.decision_choice)
    print(z["candidate_id"], z["h1_natural_action"], *actions)
import numpy as np

DEADLINE_TICK = 4200
path = "research/r35a/a3/scoring_a3_v6.py"
exec(section(path, 86, 115))
function(path, "check_raw_feed_and_proposals")
feed = np.zeros((3, 52))
feed[:, 5] = 1
feed[:, 0] = [0, 1, 2]
pkt = np.zeros((3, 12))
pkt[2, :7] = [1, 1001, 1, 0.015, 0, 0, 0.45]
event = [dict(tick=2, id=1001, event="submit", dx=0.015)]
reverse = pkt.copy()
reverse[2, 3] = -0.015
for test, x, y in [
    ("normal", feed, pkt),
    ("gap", feed[::2], pkt[::2]),
    ("ref", feed, reverse),
    ("ghost", feed, pkt * 0),
]:
    print("A3 raw function", test, check_raw_feed_and_proposals(x, y, event)["status"])
path = "research/r36b/aggregate.py"
exec(section(path, 16, 18))
function(path, "_validate")
mock = {k: None for k in FIELDS}
mock.update(run_id="probe", at42=True, status="missing")
_validate(mock)
print("B missing safety accepted by _validate")
function("research/r36b/allocation.py", "_again")
states = np.zeros((850, 64))
states[810:, 59] = 3
print("B only pad after active close 800", _again(states, 20, 59, 3), _again(states, 480, 59, 3))
m = rows("audit_r36/PILOT32.csv")
a = rows("r36a/pilot32_expansion_audit.csv")
b = j("r36b/inputs/allocation.json")
assert (
    b["pilot_sha256"]
    == sha("reports/audit_r36/PILOT32.csv")
    == sha("reports/r36b/inputs/PILOT32.csv")
)
assert len(m) == len(a) == 32 and len(b["cells"]) == 160
source = ast.parse(read("research/r36a/build_r36a_analysis_and_fixtures.py"))
templates = ast.literal_eval(
    next(
        n.value
        for n in source.body
        if isinstance(n, ast.AnnAssign) and n.target.id == "PILOT_TEMPLATES"
    )
)


def parse(line):
    from decimal import Decimal, InvalidOperation

    out = []
    for token in line.split():
        try:
            out.append(Decimal(token))
        except InvalidOperation:
            out.append(token)
    return out


format_only = Counter()
for ix, (u, v) in enumerate(zip(m, a, strict=True)):
    for k in u.keys() & v.keys():
        assert u[k] == v[k]
    arms = [u["arm_" + str(k)] for k in range(1, 6)]
    assert set(arms) == {"S", "00", "01", "10", "11"} and "|".join(arms) == v["arms_order"]
    for jx, arm in enumerate(arms):
        w = b["cells"][ix * 5 + jx]
        assert all(str(w[k]) == v[k] for k in w.keys() & v.keys()), [
            ix,
            {k: (w[k], v[k]) for k in w.keys() & v.keys() if str(w[k]) != v[k]},
        ]
        assert (
            w["arm"] == arm
            and w["policy"] == ("B1" if arm == "S" else ("H2" if arm[0] == "1" else "H1"))
            and w["scheduler"] == ("R0" if arm == "S" else "R" + arm[1])
        )
        assert w["origin_step"] == (2300 + int(u["shift"])) * 5 // 2
        assert json.loads(v["slot_b_xy"]) == b["goal_schedules"][u["template"]][0][1]
        if u["template"] == "F4":
            assert [int(v["slot_shift_tick"]), json.loads(v["slot_shift_xy"])] == b[
                "goal_schedules"
            ]["F4"][1]
        ad = templates[u["template"]]["disturbances"]
        bd = w["disturbances"]
        assert len(ad) == int(v["disturbance_count"]) == len(bd)
        assert (
            hashlib.sha256(json.dumps(ad, separators=(",", ":")).encode()).hexdigest()
            == v["disturbances_sha256"]
        )
        assert hashlib.sha256(("\n".join(bd) + "\n").encode()).hexdigest() == w["script_sha256"]
        assert list(map(parse, ad)) == list(map(parse, bd))
        if ad != bd:
            format_only[u["template"]] += 1
print("format-only cells", format_only)
print("pass", len(m), len(b["cells"]), Counter((r["stratum"], r["xr_added_ms"]) for r in m))
print([dict(Counter(r["arm_" + str(k)] for r in m)) for k in range(1, 6)])
a = rows("r35a/a3/episodes_a3.csv")
h = rows("r35a/a3/homology_and_parity_a3.csv")
b = rows("r35b/b43/episodes.csv")
p = rows("r35b/b43/pairs.csv")
assert len(a) == len(h) == 8 and len(b) == 12
for r in a:
    print(
        *[
            r[k]
            for k in [
                "run_id",
                "initial_action",
                "primary_phys_delivery_42",
                "final_credible_delivery_42",
                "first_100step_stable_place_s",
                "claim_s",
                "exit_retract_s",
                "first_100step_low_speed_s",
                "post_fork_path_minus_hold_m",
                "at42_xy_err_mm",
            ]
        ]
    )
for s in sorted({r["candidate_id"] for r in h}):
    g = [r for r in h if r["candidate_id"] == s]
    assert len(g) == 4
    print(
        s,
        {k: len({r[k] for r in g}) for k in g[0] if k.endswith("sha256")},
        Counter(r["cell_homology_ok"] for r in g),
    )
for z in ["R0", "R1"]:
    g = [r for r in b if r["scheduler"] == z]
    print(
        z,
        sum(float(r["dual_error_mm"]) for r in g) / len(g),
        {
            k: dict(Counter(r[k] for r in g))
            for k in [
                "at42",
                "verified_claim42",
                "full",
                "descent_busy",
                "drives",
                "status",
                "terminal",
                "terminal_reason",
                "actual",
                "busy",
                "withdrawals",
                "replacements",
            ]
        },
    )
print(Counter((r["axis"], r["prefix"], r["delta_full_acceptance"]) for r in p))
tmp.cleanup()
```
