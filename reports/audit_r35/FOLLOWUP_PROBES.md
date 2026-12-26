# 主审 CPU 反例 · R35 后续复核

[裁决](../SYS0_R35_FOLLOWUP_REVIEW.md) · [A 的坐标复算](A1_body_frame.csv) · [B 的窗口复算](B1_windows.csv) · [G3 字段约定](G3_selectors.json)

这些是原版本的**诊断脚本**。在对应固定提交的项目根目录，用带 NumPy 和 pytest 的 Python 3.12 运行。可将代码块通过标准输入交给 `python -I -B -`。只写自动清理的临时夹具，不连接机器人或仿真。修订后应把异常行为翻转为断言，保留合法阳性。执行脚本时使用各自的固定源码，不能混用两条线的实验结果。

## agy · 7dd82090c3b2f60eaffe75afd3d980e63d745fce

1. future 先完成一个 100 步窗口并在第 40 拍声明，抓起发生得更晚。split 让双垫接触和高度证据不能同时成立。gap 只删去两个评分窗口之外的一步。slip 保留原滑脱夹具，加入第 3500 拍声明。
2. 四条均得到 at42=True、verified_claim42=True 和 verified_delivery_42。slip 在步 14000 识别滑脱、主动恢复链为假。诊断针对证据归属与完整性，历史物理谓词可独立保留。
3. 对每个需要 D4 切换的候选，送入一个构造的携物步行帧。16 次均为 R34 已切换而原 A 未切换。随后在同一对象上推进阶段，已捕获快照的重算由匹配变为不匹配。未运行任何候选的物理前缀。

```python
import sys, tempfile, json, hashlib
import numpy as np
from pathlib import Path

sys.path[:0] = [
    str(Path(p).resolve()) for p in ("tests/r35a", "research/r35a", "research/r34")
]
import test_scoring35a_v2 as t

with tempfile.TemporaryDirectory(dir=".") as root:
    for name in ["future", "split", "gap", "slip"]:
        d = t._write_synth_run(
            Path(root) / name,
            qual_start_rel=15050 if name == "slip" else 19000,
            drop_rel_steps={16000} if name == "gap" else None,
            events_rows=[(2200, 12000, "grip", 10, 5, 0.0)] if name == "slip" else None,
        )
        arr = np.fromfile(d / "states.bin", dtype=np.float64).reshape(-1, 64)
        if name == "future":
            arr[1000:1200, 49:51] = [0.425, 0.9]
        if name == "split":
            arr[1500:2500, 51] = 0.56
            arr[2700:2800, 51] = 0.62
        if name == "slip":
            arr[12050:14000, 59] = 3
            arr[12200:14000, 51] = 0.61
            arr[12050:14000, 61] = 0
        arr.tofile(d / "states.bin")
        s = t.score_r35a_episode_v2(
            t.extract_anonymous_physics_v2(d),
            target_slot_xy=[0.425, 0.9],
            layout="parallel_two_station",
            report={
                "claimed_success": True,
                "done_tick": 40 if name == "future" else 3500 if name == "slip" else 4000,
            },
            **({"fork_tick": 2000, "branch": "ARM"} if name == "slip" else {})
        )
        print(
            name,
            {
                k: v
                for k, v in s.items()
                if k
                in (
                    "verified_claim42",
                    "terminal_reason",
                    "active_recovery_chain_complete_42",
                    "unintended_slip_k",
                    "at42",
                    "phys_at_42",
                )
            },
        )
import policies34 as r, policies35a as a
from common35a import unpack_feed

rows = []
for c in json.loads(Path("research/r35a/a2_candidates.json").read_text())["candidates"]:
    if not c["public_task"].get("slot_shift_tick", -1) > 0:
        continue
    cfg = dict(**c["public_task"], arm="H1", branch="orig_H1")
    p = r.EqualSkillDecisionController(cfg, 0)
    q = a.CounterfactualR35AController(cfg, 0)
    row = [0.0] * 52
    row[0] = cfg["slot_shift_tick"]
    row[4] = 1
    row[5] = 1
    row[14] = 1
    row[15] = 0.01
    row[17] = 0.32
    row[28] = 15
    row[32] = 0.61
    row[36] = 3
    row[38] = 1
    for x in (p, q):
        x.phase = "WALK_EXEC"
        x.phase_enter_tick = row[0] - 1
        x.walk_is_carry = True
        x.walk_wps = [(np.array([0.02, 0.5]), 0.0)]
        x.step(tuple(row))
    rows.append(
        (
            p.slot_shifted,
            q.slot_shifted,
            round(1000 * np.linalg.norm(p.active_slot_b_xy - q.active_slot_b_xy)),
        )
    )
print("D4", rows)
s = q._capture_agent_checkpoint(unpack_feed(tuple(row)))


def match():
    return (
        hashlib.sha256(json.dumps(s["fsm_snapshot"], sort_keys=True).encode()).hexdigest()
        == s["fsm_sha256"]
    )


print("fsm before", match())
q._go("TEST", row[0] + 1)
print("fsm after", match())
```

## Codex · dfd93cfb8bf8cf1d3a9a17a004f6ce6f3af23e77

1. 只改实际 decision 后源码指纹仍相同。此测试检查配置绑定范围。不存在对历史运行的篡改假设。
2. 从同一单帧策略检查 4199、4200、4201。只有首项记录声明。该脚本测试时钟分支，未提供物理证据，三者的公共状态理应都未验收。
3. 构造已绑定的 I/O 失败，用假进程代替真实进程，执行实际 finish 和发布逻辑。返回 unknown/OSError，文件 failed/plant_exit。
4. 隔离 B2 二次检查的字段一致性，模拟读文件、摘要和同步检查。仅改顶层 task_id 仍返回相同会话，改状态触发 bad settlement。此项未测试真实封存外层或实际跨任务执行。

```python
import json, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(p).resolve()) for p in (".", "src", "research/r34", "tests/r35b")]
from research.r35b import settle
from rua.harness.mobile import MobileRequest, MobileTask
from test_b1_boundary import OneFrame, EarlyClaim
import policies34

req = MobileRequest("fixture")
p = policies34.EqualSkillDecisionController(dict(arm="H1", slot_b_xy=list(req.goal_xy)), 0)
v = settle.policy_digest(p, req)
print("natural", p.decision, p.arm)
p.decision = "B"
print("same policy_digest after B?", settle.policy_digest(p, req) == v)


class Claim(EarlyClaim):
    def step(self, row):
        self.tick = int(row[0])
        return super().step(row)

    def summary(self):
        return dict(
            claimed_success=self.claim,
            done_tick=self.tick if self.claim else -1,
            aborted=False,
        )


for k in (4199, 4200, 4201):

    class Feed(OneFrame):
        def bind(self, name):
            super().bind(name)
            r = list(self.buffer[0])
            r[0] = k
            r[1] = r[2] = k * 0.01
            self.buffer = [tuple(r)]

    t = MobileTask(req, Feed(), Claim)
    print("terminal", k, t.run())


class Broken(OneFrame):
    def observe(self):
        raise OSError


with tempfile.TemporaryDirectory(dir=".") as root:
    s = Broken()
    s.folder = Path(root)
    s.rows = []
    s.host = None
    s.checks = {}
    s.withdrawn = {}
    task = MobileTask(req, s, Claim)
    process = SimpleNamespace(poll=lambda: 1, returncode=1)
    with patch.object(settle, "binding", return_value={"task_id": req.task_id}):
        supervisor = settle.SupervisedRun(task, process)
    task.run()
    result = supervisor.finish()
    logged = json.loads((s.folder / "settlement.json").read_bytes())
    print(
        "disk", logged["status"], logged["reason"], "returned", result.status, result.reason
    )

from research.r35b.b2 import audit as u
from dataclasses import asdict

folder = Path("fixture")
binding = dict(
    task_id=req.task_id,
    run_id=req.task_id,
    origin_step=5750,
    goal_sha256="x",
    session_id="s",
    request_sha256=u.canonical(asdict(req)),
    transport="direct",
    async_rt=False,
    delay_ms=0,
    protocol="B1.1-v1/R34",
    policy="H1+G1",
    plant_sha256=settle.PLANT,
    judge_sha256="h",
    policy_sha256="h",
    common_sha256="h",
    owner="direct",
    transport_id="s",
)
task = dict(
    task_id=req.task_id,
    status="verified",
    reason="delivery",
    claim_tick=2000,
    effect_verified=True,
)
src = dict.fromkeys(
    ["states.bin", "ticks.bin", "events.csv", "markers.csv", "binding.json", "feed"], "h"
)
src["decisions"] = u.canonical([])
final = dict(binding=binding, exit_code=0, sources=src, receipt_digest="r", **task)
data = dict(task=task, xr=None)
with patch.object(
    u, "load", side_effect=lambda f: binding if f.name == "binding.json" else final
), patch.object(u, "digest", return_value="h"), patch.object(
    u, "synchronous_gate"
), patch.object(
    u, "receipt_hash", return_value="r"
), patch.object(
    u.judge, "_read_csv", return_value=[]
), patch.object(
    u.judge, "_rows", return_value=[]
):
    for key, status in [
        ("fixture", "verified"),
        ("foreign", "verified"),
        ("fixture", "unknown"),
    ]:
        final.update(task_id=key, status=status)
        try:
            print(
                key,
                status,
                u.public_binding(
                    folder,
                    data,
                    dict(goal_sha256="x"),
                    dict(run_id=req.task_id, transport="direct"),
                ),
            )
        except ValueError as e:
            print(key, status, str(e))
```

## 独立表的复算约定

- A 从 a2_historical_audit.csv 逐行取世界系相对位置 x、y 和底盘偏航 ψ。用 (x cos ψ + y sin ψ, −x sin ψ + y cos ψ) 旋转为机身系，乘 1000 转为 mm。保留符号，和观测比较时取绝对值。输入已舍入，不能从差值推断纯传感器噪声。
- A 按 case_key 连接 rescore_v2.csv。每个状态取分叉后未舍入里程，Batch A 取 ARM 减 HOLD，Batch B 取 BASE 减 HOLD 再求和。对照另取所有状态 BASE 减 HOLD。分母固定为 15 个状态。
- B 以 run_id 连接 history/scores.csv、history/frames.csv 和 timing/all_commands.csv。对 original_claim=1 的十格，各检查一条双垫悬空抬升见证早于声明窗、两个连续 100 步窗口。绝对右端分别是 origin+5×claim_tick 和 origin+21000。每步支撑 4、无指垫、水平误差 ≤15 mm 且速率 <15 mm/s。输出两窗最大误差。archived_full_acceptance 保留原结算值，未用独立物理结果替换。
- B 对所有 15 格按 (run_id,cid) 连接时钟表 request_id 和 gate_replay 的逐臂输出。收端 result 和 receive_step 与时钟表对应，ARM 用 op=1。按 run_id 单列拒绝。9 对 × 7 流的 raw_sha256 和 normalized_sha256 分别比较，两者的问题不同。
