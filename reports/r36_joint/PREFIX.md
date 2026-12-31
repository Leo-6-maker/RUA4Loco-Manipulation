# 补充复核 · 从历史可见输入到首个不同的候选

复核固定的 [72916f103516e8b4bcb3913d1faa8d3416e48c9d](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/72916f103516e8b4bcb3913d1faa8d3416e48c9d)。[首次离线交付 9c560893d9c53a716151f6f2e1c611602ab6f395](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/commit/9c560893d9c53a716151f6f2e1c611602ab6f395) · [结果 CI](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/51963784292)。本补件不替换执行版，不是夜间 E/Q 条件证明。

## 原机只读复算

**在相同历史观测下，公共路径会改变非空报文。** 从 A 首差表选取两个既有失败和两个既有成功，分别代表早放手、等待与潜在退化。属于有目的的机制核查，不能用 4/4 估计干预概率。用独立归档文件重建，没有把 A 的首差或结果交给策略。将同一个视觉流逐拍输入实际 Common，H1 和真实 H2 从任务起点运行，在 12 个 double 的候选包首次不同时立即截断。完整 SHA、末两拍、选择视图和各自包保存在 [prefixes.json](prefixes.json)。

| 既有 H1 | 最早控制器内容差异 | 首个阶段差 | 首个候选包差 | 对照内容 | 已核 H1 实收 |
|---|---:|---:|---:|---|---:|
| F3 s0 失败 | 2538 | 2538 | 2538 | H1 下压参考 −21.77 mm，H2 空拍转 RELEASE | 135 |
| F6 s1 失败 | 2405 | 3706 | 3706 | 2405 只有决策日志不同。3706 H1 下压 −10.92 mm，H2 空拍转 RELEASE | 106 |
| F3 s2 成功 | 2237 | 2237 | 2237 | H1 下压 −10.58 mm，H2 空拍转 RELEASE | 131 |
| F1 s2 成功 | 1839 | 1839 | 1840 | 1839 一边转 RELEASE，一边 WAIT，均为空拍。1840 H1 开爪，H2 继承新的微调 −1.93 mm | 84 |

三条进入 RELEASE 的前缀中，上一条下降指令发出到本次提议都相隔 45 拍。对应实际可见 TCP 高度变化为 1.669、0.598、1.587 mm。少了一条下压候选不等于已经开爪，分歧后不外推下一条命令和物理结局。既有成功也受影响。F1 s2 的 1839 与 1840 正好说明内部选择和动作首差必须分列。完整提议摘要还包含 H2 独有的可见历史，可能更早出现差异，不能用摘要变化代替动作差异。

核查覆盖四条前缀中截至首差的 456 条 H1 事件，核 ID、代次、操作、可见参数、空拍与事件对应关系。与历史 CSV 的数值最大绝对差 4.47×10⁻¹² 以内。原始 52 维消息未完整封存。本核查从状态、驱动、标记及既有事件重建决策用列，未使用的末端姿态、机身速度向量和事件标志置零。使用单调合成时钟表达原同步拍顺序，活动编号是可见代理。没有推测真实墙钟、ACK 或驱动时刻，没有在异步系统重放真实负载。结果仅为候选可达性。

## 第二份只读核验

独立只读子任务 joint_readonly 从 Git 归档另行检出执行 SHA，使用 A 原始输入、独立构造的预期与 A2-CF 七个历史几何，不读取我的联合结果表。[原始回传](independent.json)有脚本与输入摘要。5 个 FX × 3 组全符，28 个静态几何全符。45 忙拍后下压 0.7、3.1、−2.7 mm 分别对应开爪、继续下压、开爪。过期提交拒绝，F4 在 1060 由空拍变 CANCEL。缺失物理终态为 NA，分母 32，计入成功 0，停审。复核者只查了 CPU 分支，未承担上方四条原机前缀、SDK 或物理实验。此件不代表 agy 的签字。

## 复算

两个脚本均为只读审查附件，非执行器依赖。使用现有锁定环境，在结果树根目录新建临时文件夹。原机留有四条 R34 原件才可复算第二项。命令不访问生产授权目录。

```bash
set -euo pipefail
source .venv/bin/activate
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
Z=$(mktemp -d)
R=reports/r36_joint
git archive 72916f103516e8b4bcb3913d1faa8d3416e48c9d | tar -x -C "$Z"
git show 18a96c3b30bb6414b680cab144f81f42b4324f35:reports/r35a/a2_cf/prelaunch_7state_table.csv > "$Z/independent.csv"
awk '/^~~~python$/{i++; next} /^~~~$/{i=0; next} i' "$R/INDEPENDENT.md" > "$Z/independent.py"
awk '/^~~~python$/{i++; next} /^~~~$/{i=0; next} i' "$R/PREFIX.md" > "$Z/prefix.py"
(cd "$Z" && PYTHONPATH=.:src python -B independent.py)
cmp "$R/independent.json" "$Z/independent.json"
(cd "$Z" && PYTHONPATH=.:src flock -w 300 "$HOME/.cache/rua/r35-physics.lock" nice -n 15 python -B prefix.py) > "$Z/prefixes.json"
cmp "$R/prefixes.json" "$Z/prefixes.json"
```

### 原机首差复算源码

~~~python
"""Read-only CPU evidence from R34 H1 prefixes. Stop at the first differing packet."""

import csv
import hashlib
import json
import struct
from dataclasses import asdict
from pathlib import Path

import numpy as np

from research.r35b.b2.intake import digest, require
from research.r35b.b13_policy import _canonical, _state, _typed
from research.r36_joint.lock import plugin
from research.r36_joint.tapes import group
from research.r36b.g1.controls import _timeline
from research.r36b.g1.probes import commit
from research.r36b.g1.provider import Common
from research.r36b.vision import VisionStream
from rua.harness.mobile import MobileRequest


def audit(name):
    folder = (
        Path.home() / "projects/rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_deployable" / name
    )

    def signature():
        return {
            n: digest(folder / n)
            for n in ("states.bin", "ticks.bin", "events.csv", "markers.csv", "scenario.json")
        }

    before = signature()
    sc = json.loads((folder / "scenario.json").read_bytes())
    require(
        sc["id"] == name
        and sc["arm"] == "H1"
        and sc["obs_mode"] == "deployable"
        and sc["family"] in ("F1_nominal", "F3_far_misalign_A_gust", "F6_sideways_cube_nudge")
        and sc["public_task"] == {"slot_b_xy": [0.425, 0.90]},
        "scope",
    )
    states = np.fromfile(folder / "states.bin", dtype="<f8").reshape((-1, 64))
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape((-1, 24))
    marks = list(csv.DictReader((folder / "markers.csv").read_text().splitlines()))
    (origin,) = [int(r["step"]) for r in marks if r["event"] == "origin"]
    require(origin == (2300 + sc["shift"]) * 5 // 2, "origin")
    events = [
        r
        for r in csv.DictReader((folder / "events.csv").read_text().splitlines())
        if not r["event"].startswith("safety_stop")
    ]
    history = {int(r["tick"]): r for r in events}
    require(len(history) == len(events), "duplicate")
    key = int(hashlib.sha256(("obs_" + sc["scenario_key"]).encode()).hexdigest()[:8], 16)
    camera = VisionStream(key)
    req = MobileRequest("prefix", goal_xy=(0.425, 0.90), max_retries=3)
    selector = plugin(group()["10"])
    models = [Common(req, "H1"), Common(req, "H2", h2=selector)]
    baseline = hashlib.sha256()
    frames = hashlib.sha256()
    n = 0
    worst = 0.0
    divergence = None
    stage_diff = None
    phase_diff = None
    previous = []
    for t, fields in enumerate(_timeline(states, ticks, events, origin, marks)):
        k = origin + 5 * t
        s = states[k]
        require(
            fields[2] == s[1] and fields[45] is not None and fields[4] == s[2], "stale or uncertain"
        )
        row = [0.0] * 52
        for i, v in fields.items():
            row[i] = float(v)
        # Causal surrogate clock only. No R34 wall or drive claims.
        row[0] = float(t)
        row[3] = float(1_000_000_000 + t * 10_000_000)
        row[8:11] = s[15:18]
        row[15:18] = s[8:11]
        row[18:24] = s[27:33]
        row[24:28] = states[k - 1, 45:49]
        row[28] = s[4]
        row[30:33] = s[49:52]
        row[33:36] = s[56:59]
        row[36:38] = s[59], s[61]
        row[44], row[47] = s[60], s[62]
        row[48:52] = s[52:56]
        # Orientation, body velocity fields unused by the alternatives stay masked.
        v = camera.push(row, int(row[3]))
        frames.update(struct.pack("<52d", *v.row))
        pp = []
        for m in models:
            m.ingest(v, 1)
            pp.append(
                m.propose(
                    v.row,
                    goal_xy=req.goal_xy,
                    goal_version=1,
                    vision_tick=v.source_tick,
                    vision_age_ms=v.vision_age_ms,
                )
            )
        p, q = pp
        if stage_diff is None and _state(models[0]._pending[1]) != _state(models[1]._pending[1]):
            left, right = [vars(m._pending[1]) for m in models]
            stage_diff = dict(
                tick=t,
                keys=[
                    k for k in left if _canonical(_typed(left[k])) != _canonical(_typed(right[k]))
                ],
            )
        if phase_diff is None and p.phase != q.phase:
            phase_diff = t
        if divergence is None and (
            p.reason != q.reason or p.phase != q.phase or p.state_sha256 != q.state_sha256
        ):
            divergence = dict(tick=t, H1=asdict(p), H2=asdict(q))
        previous.append(dict(tick=t, H1=asdict(p), H2=asdict(q)))
        previous = previous[-2:]
        e = history.get(t)
        require(bool(p.cid) == bool(e), f"presence {t}")
        if e:
            op = int(p.packet[0])
            require(
                int(e["id"]) == p.cid
                and int(e["epoch"]) == p.epoch + int(op in (2, 4))
                and e["event"] == ["", "submit", "cancel", "grip", "release", "walk"][op],
                f"event {t}",
            )
            cols = (
                {3: "dx", 4: "dy", 5: "dz", 6: "dur"}
                if op in (1, 5)
                else {7: "grip"}
                if op == 3
                else {}
            )
            for i, j in cols.items():
                worst = max(worst, abs(float(e[j]) - p.packet[i]))
            require(worst < 1e-9, f"payload {t}: {worst}")
            n += 1
        if struct.pack("<12d", *p.packet) != struct.pack("<12d", *q.packet):
            require(signature() == before and all(x.packet[8] == 0 for x in pp), "changed")
            return dict(
                run_id=name,
                raw_sha256=before,
                camera_seed=key,
                common_ticks=t,
                first_tick=t,
                checked_events_inclusive=n,
                max_payload_error=worst,
                inputs_inclusive=frames.hexdigest(),
                equal_packets=baseline.hexdigest(),
                H1=asdict(p),
                H2=asdict(q),
                first_state_or_reason=divergence,
                first_frozen_model_diff=stage_diff,
                first_phase_diff=phase_diff,
                last_two=previous,
                choice=models[-1].choices[-1],
                selections=[(x["wire"]["row"][0], x["action"]) for x in models[-1].choices],
                historical_event={k: v for k, v in e.items() if k not in ("mono_ns",)}
                if e
                else None,
                alternative_outcome=None,
            )
        baseline.update(struct.pack("<12d", *p.packet))
        for m, r in zip(models, pp, strict=True):
            commit(m, r)
    raise ValueError("no divergent packet")


if __name__ == "__main__":
    print(
        json.dumps(
            [
                audit("D34_" + s + "_H1")
                for s in (
                    "F3_far_misalign_A_gust_s0",
                    "F6_sideways_cube_nudge_s1",
                    "F3_far_misalign_A_gust_s2",
                    "F1_nominal_s2",
                )
            ],
            sort_keys=True,
            allow_nan=False,
            indent=2,
        )
    )
~~~
