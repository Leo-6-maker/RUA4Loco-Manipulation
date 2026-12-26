# R35-B 公开证据交叉复算

[主审意见](../SYS0_R35_B_RESULTS.md) · [29 条 ARM 记录](B3_ARM_TRANSITIONS.csv) · [24 次闭爪](B3_CLOSE.csv)

在完整克隆根目录取回三个固定提交及包含本文件的 main。以下命令用 Python 3 标准库从 Git 对象读数据，不切换分支，不导入候选实现，不使用本机轨迹。表格用 UTF-8、LF。两个独立结果分支的原有 recount.py 也应在各自目录以 `python3 -I -B` 运行，选择公开投影模式。

第一张表按 run_id、原提议顺序连接相邻 ARM。prev_* 是前一条 ARM，其他动作可以插在其间。next_tick 是重新决策的拍号，next_proposal 是后续非空动作提议的拍号。r1 是当前可见前缀下的影子意见或实票。只保存与两种额外仲裁理由相关的 29 行。第二张表按 run_id 连接最后一次有 drive 的下降指令和闭爪，rx_delta_ticks 以收端记录计算，不等同于两种机械运动的实际间隔。

```bash
git fetch origin
python3 -I -B - <<'PY'
import json, csv, io, hashlib
from collections import Counter, defaultdict
from pathlib import Path
import subprocess
revs = {"b":"267bfecf630bbee1e6d2a045ba163d82a5bf3aad", "s":"f4f7237a238a7fd54d9a99a630b29cca3beb33fe", "a0":"86633723fa9094428cf144719dab541d23bc6d63"}
b = Path('b/reports/r35b/physics_b3')
s = Path('s/reports/r35b/physics_g3')
a = Path('a0/reports/r35a/g3_v2_1')
def read(path):
    ref = revs[path.parts[0]]
    name = Path(*path.parts[1:]).as_posix()
    return subprocess.check_output(["git","show",ref+":"+name]).decode("utf8")
def table(path):
    return list(csv.DictReader(io.StringIO(read(path))))
def events(path):
    return [json.loads(l) for l in read(path / "events.jsonl").splitlines()]
E = events(b)
A = defaultdict(list)
for e in E:
    if e["op"] == 1:
        A[e["run_id"]].append(e)
T = [(p,e) for arm in A.values() for p,e in zip(arm,arm[1:])]
assert len(E) == 2143 and len(A) == 24 and len(T) == 414
assert Counter(e["level"] for e in E) == dict(drive=441, inferred=1681, rejected=10, withdrawn=11)
assert not any(e["late"] or e["unresolved"] for e in E)
X = [e for e in E if e["op"] == 1 and e["run_id"].endswith("_R0") and "_40_" in e["run_id"] and e["state"] == "sent"]
assert len(X) == 115 and Counter(e["event"] for e in X) == dict(busy=10, submit=105)
for check in (lambda e: e["proposal_wall_ns"] >= 53510196, lambda e: e["latest_busy"],
              lambda e: e["proposal_active"] != e["latest_active"], lambda e: e["r1"] != "allow"):
    print("flagged", Counter(e["event"] for e in X if check(e)))
assert all(bool(e["latest_busy"]) == (e["proposal_active"] != e["latest_active"]) for v in A.values() for e in v)
rows = []
for p, e in T:
    lag = e["tick"] - p["tick"]
    match = e["event"] == "busy" or e["reason"] == "arm_busy"
    assert (lag == 7) == match == (e["r1"] == "arm_busy")
    shadow = e["r1"] == "selection_unobserved"
    if not (match or shadow):
        continue
    assert p["request_id"] == e["prior_id"] and p["epoch"] == e["epoch"] and p["owner"] == e["owner"]
    if match:
        assert p["phase"] == e["phase"] and p["level"] == "drive"
        assert p["rx_tick"] == e["tick"] and p["apply_step"] == 5750 + 5*e["tick"]
        assert e["proposal_busy"] == 0 and e["latest_busy"] == 1 and e["latest_active"] == p["request_id"]
        assert e["prior_seen"] and e["seen_tick"] == e["tick"] + 1
        assert p["rx_ns"] < e["arrival_ns"] <= e["observed_ns"]
    else:
        assert e in X and p["event"] == "busy" and not e["prior_seen"] and e["level"] == "drive"
    row = {k:e[k] for k in ("run_id","request_id","tick","phase","event","reason","r1","prior_id","epoch")}
    row.update(prev_tick=p["tick"],prev_phase=p["phase"],prev_event=p["event"],prev_rx=p["rx_tick"],
               prev_apply=p["apply_step"],gap=lag,arrival_minus_prev_rx_ns=e["arrival_ns"]-p["rx_ns"])
    row.update({k:e[k] for k in ("proposal_busy","proposal_active","latest_tick","latest_busy","latest_active",
               "prior_seen","seen_tick","rx_tick","apply_step","level","next_tick","replacement")})
    if e["reason"] == "arm_busy":
        assert e["rollback"] and e["redecision"] and e["send_ns"] is None and e["rx_tick"] is None
        nxt, = [n for n in E if n["run_id"] == e["run_id"] and n["request_id"] == e["next_id"]]
        same = all(e[k] == nxt[k] for k in ("phase","epoch","owner")) and nxt["level"] == "drive"
        assert same == e["replacement"]
        row.update(next_id=nxt["request_id"],next_proposal=nxt["tick"],next_phase=nxt["phase"],next_apply=nxt["apply_step"])
    rows.append(row)
assert len(rows) == 29 and sum(r["replacement"] for r in rows) == 8
buf = io.StringIO()
w = csv.DictWriter(buf,fieldnames=list(dict.fromkeys(k for r in rows for k in r)),lineterminator="\n")
w.writeheader()
w.writerows(rows)
print("table SHA256",hashlib.sha256(buf.getvalue().encode()).hexdigest())
print("conflict rows",Counter(r["run_id"] for r in rows if r["gap"]==7))
print("prev submit received at +7",Counter(e["tick"]-p["tick"] for p,e in T if p["event"]=="submit" and p["rx_tick"]-p["tick"]==7))
times = [r["arrival_minus_prev_rx_ns"] for r in rows if r["gap"]==7]
print("arrival - prev RX (ns)", min(times),max(times))
B, G = [json.loads(read(d / "projection.json"))["rows"] for d in (b,s)]
assert [len(B),len(G)] == [24,12]
assert all(row["cold_start"] and row["checked"] and row["physical"]["safe"] for row in B+G)
pub = [r for r in B+G if r["online"] is not None]
assert len(pub) == 32
assert all((r["online"]["status"], r["online"]["reason"]) == ("unknown","eof_pending_evidence") for r in pub)
print("settled status", Counter(r["task"]["status"] for r in pub))
print("B by arm",Counter((r["cell"]["scheduler"],r["task"]["status"]) for r in B))
for r in B+G:
    ph = r["physical"]
    if ph["claim_tick"] is None:
        assert r["cell"]["family"] in ("F7","F8") and ph["at42"]["passed"] is None and ph["claim_window"]["passed"] is None
        continue
    assert ph["lift_step"] < 5750 + 5*ph["claim_tick"] - 100 and ph["claim_tick"]<=4200
    for ww in (ph["at42"],ph["claim_window"]):
        assert ww["support_and_no_pads"] and ww["max_xy_mm"] <= 15 and ww["max_speed_mm_s"] < 15
by_run = {r["cell"]["run_id"]: r for r in B}
assert len(by_run) == 24
for i in (1,2,3):
    names = ["b3_xr_40_%d_R%d"%(i,j) for j in (0,1)]
    xx = [by_run[n]["physical"] for n in names]
    print("pair",i,"delta claim, lift (s)",(xx[1]["claim_tick"]-xx[0]["claim_tick"])/100,
          (xx[1]["lift_step"]-xx[0]["lift_step"])/500,
          "first different vote",[next(z["tick"] for z in A[n] if z["r0"]!=z["r1"]) for n in names])
P, S = table(s/"pairs.csv"), table(s/"segments.csv")
assert len(P) == 84 and len(set((p["family"],p["left"],p["right"],p["stream"]) for p in P))==84
assert all(p["norm_left"]==p["norm_right"] and not float(p["max_abs"]) and not int(p["mismatches"]) for p in P)
print("raw matches",Counter(p["stream"] for p in P if p["raw_left"] == p["raw_right"]))
H = {(v["sha256"],v["count"]) for v in table(a/"trace_hashes.csv")}
assert len(S)==9 and len(H)==3
F = [r["cell"]["run_id"] for r in G if r["cell"]["family"]=="F7"]
assert len(F)==3 and all({(z["raw_digest"],z["n"]) for z in S if z["run_id"]==f}==H for f in F)
V = json.loads(read(a/"judge.json"))["lossless_reference_events"]["events"]
vv = [[str(v["plant_event_tick"]),str(v["plant_event_step"]),v["sim_time_s_exact_str"],v["event"],str(v["request_id"]),
       str(v["post_exec_epoch"]),*v["cmd_vec_exact_str"],v["dur_exact_str"],v["grip_exact_str"]] for v in V]
digest = hashlib.sha256(b"".join(b"\0".join(x.encode() for x in line)+b"\n" for line in vv)).hexdigest()
print("A F7 events",digest)
FP = [p for p in P if p["stream"]=="events.csv" and p["family"]=="F7"]
assert len(FP) == 3 and all(v["norm_left"] == v["norm_right"] == digest for v in FP)
Z = events(s)
assert len(vv)==126 and len(Z)==1077
for f in F:
    assert [[str(z[k]) for k in ("tick","sim_step","event","request_id","epoch")] for z in Z if z["run_id"]==f] == [r[:2]+r[3:6] for r in vv]
print("G3",Counter(z["level"] for z in Z))
grips=[]
for n, arm in A.items():
    d = [e for e in arm if e["phase"]=="DESCEND_GRASP"]
    z = [e for e in d if e["level"]=="drive"]
    c, = [e for e in E if e["run_id"]==n and e["phase"]=="CLOSE_GRIP"]
    assert c["op"]==3 and c["proposal_busy"]==c["latest_busy"] and c["r0"]==c["r1"]=="allow"
    p = z[-1]
    ph = by_run[n]["physical"]
    grips.append(dict(run_id=n,desc_proposals=len(d),desc_drive=len(z),desc_rejected=sum(e["event"]=="busy" for e in d),
        desc_withdrawn=sum(e["event"]=="withdrawn" for e in d),last_drive_id=p["request_id"],last_drive_tick=p["tick"],
        last_drive_rx=p["rx_tick"],last_drive_step=p["apply_step"],close_id=c["request_id"],close_tick=c["tick"],
        proposal_busy=c["proposal_busy"],latest_tick=c["latest_tick"],latest_busy=c["latest_busy"],latest_active=c["latest_active"],
        close_rx=c["rx_tick"],rx_delta_ticks=c["rx_tick"]-p["rx_tick"],close_evidence=c["level"],
        lift_step=ph["lift_step"],claim_tick=ph["claim_tick"],settled=by_run[n]["task"]["status"]))
out = io.StringIO()
wr = csv.DictWriter(out,fieldnames=list(grips[0]),lineterminator="\n")
wr.writeheader()
wr.writerows(grips)
print("close SHA256",hashlib.sha256(out.getvalue().encode()).hexdigest())
print("close when arm busy", [(r["run_id"],r["rx_delta_ticks"]) for r in grips if r["latest_busy"]])
idle = [r["rx_delta_ticks"] for r in grips if not r["latest_busy"]]
print("other close gaps",len(idle),min(idle),max(idle))
for name, data in [("B3_ARM_TRANSITIONS.csv",buf),("B3_CLOSE.csv",out)]:
    expected = subprocess.check_output(["git","show","origin/main:reports/audit_r35/"+name])
    assert expected == data.getvalue().encode(), name
print("Both reviewer tables match.")
PY
```

该程序检查公开物理窗摘要和指令先后关系。F7 逐行比对事件的公共字段，再从 A 的 11 列原字符串重建规范化摘要。仅凭摘要无法独立辨认原始物理状态或重评分 500 Hz 的每一帧。不得在控制循环中使用这些事后标签。
