# R35-A2 独立复算及合成反例

[审核结果](../SYS0_R35_A2_REVIEW.md) · [25 格任务书](../../docs/plans/R35A_COUNTERFACTUAL.md) · [复算表](A2_screen_recount.csv)

以 [agy 的固定代码](https://github.com/Leo-6-maker/RUA4Loco-Manipulation/blob/910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc/research/r35a/a2/verify_a2_screen.py) 所在的完整独立检出为根。每段代码分别通过标准输入交给 `python -I -B -`，开启默认断言，工作目录是提交 `910eb2bfd4cbdab61d5c1b09548ab648e8bec5fc` 的根目录。第二段需 NumPy。无仿真启动、无外部请求。变造只在临时合成夹具或临时副本完成，不写研究封存。

## 1　重建分层和扰动时钟

先用原始计划、时钟、未舍入位置、姿态和接触字段重建可见分层，再核表中资格、顺序、入选 JSON 和分支。世界坐标、停靠点、原始事件及实际动力学仍须从原机核验。复算表在内存生成，预期 SHA-256 为 `cd1a63725b0395e33714709915454fb30a706f825feb643b18dd1d8dc5f165e6`。历史 75 个行位含 8 个不可用 ARM。

~~~python
from pathlib import Path
import csv
import json
import math
import hashlib
import re
import io
from collections import Counter


def read(p):
    return json.loads(Path(p).read_bytes())


def rows(p):
    return list(csv.DictReader(Path(p).read_text(encoding="utf-8").splitlines()))


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def eq(a, b):
    assert a == b, (a, b)


def close(a, b):
    assert abs(float(a) - float(b)) < 1e-9, (a, b)


for rel in ["lock_manifest.json", "a2_lock_manifest.json", "a2/a2_screen_lock_manifest.json"]:
    lock = read("research/r35a/" + rel)["locked_files_sha256"]
    for k, h in lock.items():
        eq(sha(k), h)
    print(rel, len(lock))
a = "reports/r35a/"
e = a + "errata_v2/"
s = a + "a2_screen/"
ep = {r["run_id"]: r for r in rows(a + "episodes.csv")}
sc = rows(e + "rescore_v3.csv")
eq(len(ep), 75)
eq(len(ep), len(sc))
eq(len({r["run_id"] for r in sc}), 75)
for r in sc:
    for k in [
        "at42",
        "verified_claim42",
        "false_claim",
        "safety_stop",
        "terminal_reason",
        "evidence_sha256",
    ]:
        eq(r[k], ep[r["run_id"]][k])
print("score", len(sc), Counter((r["branch"], r["at42"]) for r in sc))
fst = rows(e + "fsm_snapshot_audit.csv")
for r in fst:
    eq(r["captured_fsm_sha256"], r["reconstructed_fsm_sha256"])
    eq(r["captured_fsm_sha256"], r["orig_h1_captured_fsm_sha256"])
print("fsm", len(fst), Counter(r["stored_rehash_equals_captured"] for r in fst))
hid = rows(a + "hidden_state_audit.csv")
for r in hid:
    eq(r["lhs_sha256"], r["rhs_sha256"])
print("hidden", len(hid), sum(bool(re.fullmatch("[a-f0-9]{64}", r["lhs_sha256"])) for r in hid))
for r in rows(e + "a2_historical_body_frame.csv"):
    x, y, yaw = map(float, [r["world_dx_m"], r["world_dy_m"], r["base_yaw_rad"]])
    assert (
        abs((y * math.cos(yaw) - x * math.sin(yaw)) * 1000 - float(r["true_body_dy_signed_mm"]))
        < 0.0001
    )
    eq(int(r["rec_tick"]) * 5 + int(r["origin_step"]), int(r["rec_step"]))
    print("rot", r["case_key"], r["true_body_dy_signed_mm"])
paths = rows(e + "unrounded_paths_and_hold_z.csv")
for r in paths:
    for k in ["base", "natural"]:
        close(
            float(r[k + "_post_m_unrounded"]) - float(r["hold_post_m_unrounded"]),
            r[k + "_minus_hold_m_unrounded"],
        )
print(
    "paths",
    *[sum(float(r[k + "_minus_hold_m_unrounded"]) for r in paths) for k in ["natural", "base"]]
)
c = read("research/r35a/a2_candidates.json")["candidates"]
led = rows(s + "a2_prefix_screen.csv")
dist = rows(s + "a2_disturbance_telemetry.csv")
adm = read(s + "a2_admitted_states.json")["admitted_states"]
eq(len(c), 36)
eq(len(led), 36)
eq(len(dist), 84)
rec = Counter()
delay = []
chosen = []
data = []
design = []
for i, (u, r) in enumerate(zip(c, led), 1):
    cid = u["candidate_id"]
    eq(i, u["rank"])
    eq(cid, "A2C_%02d" % i)
    for k in ["rank", "candidate_id", "design_target_cell", "phase", "shift", "mechanism"]:
        eq(str(u[k]), r[k])
    eq(r["scanned"], "True")
    eq(r["safety_stopped"], "False")
    eq(int(r["plant_rc"]), 0)
    origin = (2300 + u["shift"]) * 5 // 2
    eq(int(r["origin_step"]), origin)
    task = u["public_task"]
    shifted = "slot_shift_xy" in task
    eq(r["slot_shifted"], str(shifted))
    slot = task["slot_shift_xy" if shifted else "slot_b_xy"]
    eq(json.loads(r["effective_slot_b_xy"]), slot)
    dd = [t for t in dist if t["candidate_id"] == cid]
    expected = [b.split() for b in u["disturbances"] if b.startswith("ON_EVENT")]
    eq(len(expected), len(dd))
    for j, t in enumerate(dd):
        b = next(b for b in expected if b[4] == t["kind"] and b[1] == t["trigger_event"])
        trg = int(t["trigger_abs_step"])
        eq(int(t["trigger_rel_step"]) + origin, trg)
        eq(t["fired"], "1")
        off, dur = map(int, b[2:4])
        eq(off, int(t["offset_steps"]))
        eq(dur, int(t["dur_steps"]))
        first = trg + max(1, off)
        last = trg + off + dur - 1
        n = last - first + 1
        eq(first, int(t["first_active_abs_step"]))
        eq(last, int(t["last_active_abs_step"]))
        eq(n, int(t["actual_active_steps"]))
        eq(t["target_body"], b[5] if b[4] == "WRENCH" else "gripper")
        for ax, m in zip("xyz", b[6:9] if b[4] == "WRENCH" else [0, 0, 0]):
            close(t["cmd_f" + ax], m)
            close(t["eff_impulse_" + ax + "_Ns"], float(m) * 0.002 * n)
    impulse = float(
        next(t for t in dd if t["trigger_event"] == "release_b")["eff_impulse_y_Ns"]
    )
    ft = r["first_decision_tick"]
    cell = ""
    keep = False
    lag = ""
    if ft:
        ft = int(ft)
        fk = origin + ft * 5
        eq(fk, int(r["first_decision_step"]))
        if shifted:
            assert ft >= task["slot_shift_tick"]
        rem = (4200 - ft) / 100
        close(rem, r["t_rem_s"])
        dx, dy, yaw = map(float, [r["dx_b_m"], r["dy_b_m_signed"], r["dyaw_rad"]])
        assert (
            int(r["sup_mask"]) & 4
            and int(r["pad_contacts"]) == 0
            and int(r["feet_mask"]) == 15
            and 0.49 <= float(r["obj_z_m"]) <= 0.56
            and float(r["xy_err_mm"]) > 15
            and int(r["recovery_attempts_before"]) < 2
        )
        inside = 0.36 <= dx <= 0.46 and abs(dy) <= 0.165
        assert abs(yaw) <= 0.35
        need = 10.8 if inside else 15.5
        close(need, r["d3_t_need_s"])
        eq(str(rem >= need), r["d3_permits"])
        eq(r["d1_choice"], "arm_only" if inside else "base_reposition")
        eq(
            r["h1_natural_action"],
            ("permit_ARM" if inside else "permit_BASE") if rem >= need else "refuse_HOLD",
        )
        assert ft <= 3120
        lag = fk - max(int(t["last_active_abs_step"]) for t in dd)
        assert lag > 0
        if ft >= 2651:
            cell = ("T3" if ft <= 2800 else "T2" if ft <= 3000 else "T1") + (
                "_in" if inside else "_out"
            )
            keep = rec[cell] < 2
            rec[cell] += 1
            eq(r["true_stratum_cell"], cell)
            if keep:
                v = adm[len(chosen)]
                chosen.append(cid)
                eq(v["candidate_spec"], u)
                for k in [
                    "candidate_id",
                    "prefix_sha256",
                    "fsm_snapshot_sha256",
                    "plant_all_blocks_sha256",
                    "true_stratum_cell",
                    "h1_natural_action",
                    "domain_class",
                ]:
                    eq(r[k], v[k])
                for k in ["origin_step", "dx_b_m", "dy_b_m_signed", "dyaw_rad", "t_rem_s"]:
                    close(r[k], v[k])
                eq(v["effective_slot_b_xy"], slot)
                eq(v["fork_tick"], ft)
                eq(v["fork_k"], fk)
                eq(
                    v["planned_next_stage_branches"],
                    (
                        ["orig_H1", "HOLD", "ARM", "BASE"]
                        if inside
                        else ["orig_H1", "HOLD", "BASE"]
                    ),
                )
                delay.append(lag)
        else:
            eq(r["ineligible_reason"], "time_ge_15_5")
    eq(str(keep), r["admitted"])
    data.append(
        [
            cid,
            r["design_target_cell"],
            u["phase"],
            u["shift"],
            int(shifted),
            slot[1],
            impulse,
            r["recovery_attempts_before"],
            ft,
            r["t_rem_s"],
            r["dy_b_m_signed"],
            r["h1_natural_action"],
            cell,
            r["disposition"],
            lag,
        ]
    )
    design.append((u["mechanism"].split("_")[0], u["phase"] % 2, impulse, ft, r["disposition"]))
eq(len(chosen), 7)
eq(len(adm), 7)
eq(sum(len(v["planned_next_stage_branches"]) for v in adm), 25)
eq(sum(1 for v in hid if v["lhs_sha256"] == "NA:oracle_no_obs_filter"), 33)
eq(len(fst), 52)
eq(len(hid), 555)
eq(len(paths), 15)
eq(len(led), len({v["candidate_id"] for v in led}))
print("observed", rec, "chosen", chosen, "lags", delay)
print("slip", [(d[1], d[2], d[3], d[4][:8]) for d in design if d[0] == "carry"])
print("first fork", Counter((x[0], bool(x[3])) for x in design))
print("dispositions", Counter(r["disposition"].split(":")[0] for r in led))
print("causes", Counter((r["trigger_event"], r["trigger_cause"]) for r in dist))
print("matched intent", [(r[0], r[1]) for r in data if r[1] == r[12]])
print(
    "D4, prior attempts",
    Counter((r["slot_shifted"], r["recovery_attempts_before"]) for r in led),
)
print("NA", Counter(r["at42_window_status"] for r in sc if r["branch"] == "orig_H1"))
print("ARM nonassigned", sum(not r["at42"] for r in sc))
out = io.StringIO()
w = csv.writer(out, lineterminator="\n")
w.writerow(
    "candidate_id design_target_cell phase shift shifted effective_y_m release_Jy_Ns prior_recoveries tick remaining_s body_dy_m H1 recomputed_cell disposition fork_minus_last_active_steps".split()
)
w.writerows(data)
print("recount sha256", hashlib.sha256(out.getvalue().encode()).hexdigest())
~~~

## 2　声明因果、动作身份与截止

原点 1000，分叉 11000，声明窗终点 18500，截止窗终点 22000，均用绝对物理步。control 与 after_claim 的声明前输入相同。缺少分叉后主动动作时，合成夹具仍有分叉前抬升。wrong_clock 故意让事件的 tick 与绝对步冲突。这些是评分输入的负例，不能解释为原物理实验发生过的故障。

~~~python
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np

sys.path.insert(0, str(Path("tests/r35a").resolve()))
import test_scoring35a_v3 as fixture


def probe(root, name, branch="ARM", missing=False, loss=False, late=False, shifted=False):
    events = [(2200, 12000, "grip", 10, 5, 0.0), (3000, 16000, "grip", 11, 5, 0.044)]
    if missing:
        events = []
    if shifted:
        events = [(2200, 1500, "grip", 10, 5, 0.0), (3000, 2500, "grip", 11, 5, 0.044)]
    if late:
        events.append((4200, 22000, "submit", 12, 5, 0.0))
    folder = fixture._write_synth_v3(
        root / name,
        qual_start_rel=15050,
        qual_end_rel=19000 if loss else None,
        events_rows=events,
    )
    path = folder / "states.bin"
    states = np.fromfile(path, np.float64).reshape(-1, 64)
    if not missing and not shifted:
        states[12050:16000, 59] = 3
        states[12200:16000, 51] = 0.615
        states[12050:16000, 61] = 0
    states.tofile(path)
    result = fixture.score_r35a_episode_v3(
        fixture.extract_anonymous_physics_v3(folder),
        target_slot_xy=[0.425, 0.900],
        layout="parallel_two_station",
        report={"claimed_success": True, "done_tick": 3500},
        fork_tick=2000,
        branch=branch,
    )
    print(name, *(result[k] for k in fields))
    return states


fields = [
    "active_recovery_required",
    "active_recovery_chain_complete_42",
    "pre_claim_evidence_ok",
    "false_claim",
    "full_acceptance_42",
    "tick4200_active_cmds",
]
print("case", *fields)
with TemporaryDirectory() as temp:
    root = Path(temp)
    ok = probe(root, "control")
    lost = probe(root, "after_claim", loss=True)
    assert np.array_equal(ok[:18500], lost[:18500])
    for tag in ("ARM", "orig_H1", "HOLD"):
        probe(root, "missing_" + tag, branch=tag, missing=True)
    probe(root, "at_boundary", late=True)
    probe(root, "wrong_clock", shifted=True)
~~~

冻结 v3 的实际输出如下。列依次为主动链要求、主动链完成、声明前证据、错误声明、完整验收和 4200 拍主动指令数。

~~~text
control True True True False True 0
after_claim True False False True False 0
missing_ARM True False False True False 0
missing_orig_H1 False False True False True 0
missing_HOLD False False True False True 0
at_boundary True True True False True 1
wrong_clock True True True False True 0
~~~

新裁判要保留 control。after_claim 声明时合格、终验失败。missing_orig_H1 在自然放行时缺恢复链，missing_HOLD 不允许声称恢复成功。at_boundary 应单列物理窗并拒绝合规验收。wrong_clock 属于证据矛盾，不能验收。

## 3　名单验证边界

在两个副本分别改首个域外分支和首行横向位置，随副本更新文件校验值。两次均仍返回 7 状态、25 格。该测试只定位数据表之间缺少哪些语义核对，不改变 GitHub 上的原始封存。新运行入口须绑定原始对象，独立验证分配。

~~~python
from pathlib import Path
import tempfile, shutil, csv, json, hashlib, sys

sys.path.insert(0, str(Path("research/r35a/a2").resolve()))
import verify_a2_screen as v


def probe(case):
    with tempfile.TemporaryDirectory() as location:
        root = Path(location)
        folder = Path("reports/r35a/a2_screen")
        shutil.copytree(folder, root / folder)
        base = Path("research/r35a")
        (root / base / "a2").mkdir(parents=True)
        for path in ["a2/a2_screen_lock_manifest.json", "a2_candidates.json"]:
            shutil.copyfile(base / path, root / base / path)
        folder = root / folder
        man = folder / "a2_screen_manifest.json"
        doc = json.loads(man.read_bytes())
        name = (
            "a2_admitted_states.json" if case == "out_of_domain_arm" else "a2_prefix_screen.csv"
        )
        data = folder / name
        if case == "out_of_domain_arm":
            adm = json.loads(data.read_bytes())
            adm["admitted_states"][0]["planned_next_stage_branches"][-1] = "ARM"
            data.write_bytes(json.dumps(adm).encode())
        else:
            rows = list(csv.DictReader(data.read_text().splitlines()))
            rows[0]["dy_b_m_signed"] = "0.12"
            rows[0]["abs_dy_b_m"] = "0.12"
            with data.open("w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
        doc["files_sha256"][name] = hashlib.sha256(data.read_bytes()).hexdigest()
        man.write_bytes(json.dumps(doc).encode())
        print(case, v.verify_a2_screen_reports(root, v.verify_a_pre_lock(Path.cwd())))


probe("out_of_domain_arm")
probe("wrong_domain")
~~~
