# 独立复算 R35 G2 公开材料

[报告](../SYS0_R35_G2_AUDIT.md) · [A 的配对差值](decisions.csv) · [B 的通路分母](transports.csv)

在含两个提交对象的完整克隆根目录执行。可用 `git fetch origin` 取回两条研究线。以下命令读取固定 Git 对象，无需切换、合并或修改工作树。使用 Python 3.11 标准库，不开优化选项。审核时对按 Git blob 校验的原字节临时副本运行了等价的本地读取版本。

## 一　重计分母、时钟、里程和末窗

A 的原校验器会在 CSV 摘要处停止。这里明确输出异常，不修改文件，另核转为 CRLF 后的摘要以定位原因。前缀表核对的是发表的字段，无法据此重建完整动力学。B 的物理窗只对有完整窗口的交付组计分，历史终点、抓持和保护摘要仍来自执行者。

```bash
python3 -I -B - <<'PY'
import csv
import hashlib
import io
import json
import statistics
import subprocess
from collections import Counter
from itertools import combinations

A = "63e3165356f6c0236a58b0e4326d15a4e66d7e21"
B = "3e1ef948f1b02eaeb658642f348551ee163fccc4"


def read(ref, name):
    return subprocess.check_output(["git", "show", f"{ref}:{name}"])


def table(ref, name):
    return list(csv.DictReader(io.StringIO(read(ref, name).decode("utf-8-sig"))))


def events(ref, folder):
    return [json.loads(x) for x in read(ref, folder + "events.jsonl").splitlines()]


a, b = "reports/r35a/", "reports/r35b/"
manifest = json.loads(read(A, a + "manifest.json"))
for file, expected in manifest["artifacts_sha256"].items():
    blob = read(A, a + file)
    exact = hashlib.sha256(blob).hexdigest() == expected
    if not exact:
        assert file in {"episodes.csv", "branches.csv", "prefix_checks.csv"}
        assert b"\r" not in blob
        assert hashlib.sha256(blob.replace(b"\n", b"\r\n")).hexdigest() == expected
        print(file, "LF mismatch, CRLF matches", hashlib.sha256(blob).hexdigest())

m = json.loads(read(A, "research/r35a/matrix.json"))
aa = table(A, a + "episodes.csv")
runs = {r["run_id"]: r for r in aa}
assert len(aa) == len(runs) == 75
assert set(runs) == {c["run_id"] for c in m["cells"] + m["ineligible_cells"]}
assert all(runs[c["run_id"]]["terminal_reason"].startswith("ineligible:") for c in m["ineligible_cells"])
valid = [runs[c["run_id"]] for c in m["cells"]]
assert len({r["evidence_sha256"] for r in valid}) == 67
assert all(r["safety_stop"] == r["false_claim"] == "False" for r in valid)
p = table(A, a + "prefix_checks.csv")
assert len(p) == len({(r["case_key"], r["comparison"]) for r in p}) == 82
for col, n in [("prefix_exact_to_k_minus_1", 82), ("events_prefix_exact", 67),
               ("full_episode_exact", 30), ("plant_hidden_ckpt_match", 37),
               ("agent_hidden_ckpt_match", 37), ("hold_120_exact", 15)]:
    assert [r[col] for r in p if r[col]] == ["True"] * n

ae = events(A, a)
assert len(ae) == 635
for e in ae:
    r = runs[e["run_id"]]
    assert e["sim_step"] == int(r["origin_step"]) + 5 * e["tick"]
    assert r["evidence_sha256"].startswith(e["evidence_id"])
natural = {}
for e in ae:
    if e["event"] == "R35A_fork":
        r = runs[e["run_id"]]
        assert int(r["fork_tick"]) == e["tick"]
        route = {"arm_only": "ARM", "base_reposition": "BASE"}[e["meta"]["natural_route"]]
        if route == r["branch"]:
            assert r["case_key"] not in natural
            natural[r["case_key"]] = r
            assert r["at42"] == "False"
assert len(natural) == 15
diffs, base, times = [], [], []
for h in (r for r in valid if r["branch"] == "HOLD"):
    assert h["hold_to_42_stable"] == h["hold_to_44_stable"] == "True"
    assert h["at42"] == "False"
    k = h["case_key"]
    n = natural[k]
    z = runs["R35A_" + k + "_BASE"]
    diffs.append(float(n["post_fork_path_m"]) - float(h["post_fork_path_m"]))
    base.append(float(z["post_fork_path_m"]) - float(h["post_fork_path_m"]))
    if n["branch"] == "ARM":
        assert n["post_fork_walk_cmds"] == "0"
        times.append((k[:3], float(z["dt_fork_to_close_s"]) - float(n["dt_fork_to_close_s"])))
active = [r for r in valid if r["branch"] in ("ARM", "BASE")]
assert len(active) == 22 and len(diffs) == len(base) == 15
assert all((r["at42"], r["end42_pad"], r["end42_sup"], r["regrasp_dual_pad_lift_580"])
           == ("False", "3", "0", "True") for r in active)
print("A natural route - HOLD (m)", round(sum(diffs), 4), round(statistics.mean(diffs), 6))
print("A all BASE - HOLD (m)", round(sum(base), 4), round(statistics.mean(base), 6))
print("A time to contact, BASE - ARM (s)", [(k, round(t, 3)) for k, t in times])
hist = table(A, "reports/audit_r34/recoveries.csv")
mid = [r for r in hist if 10.8 <= float(r["t_rem_s"]) < 15.5]
print("R34 exploratory subset", [(r["id"], r["at42"], r["claim_strict"]) for r in mid])

bb = table(B, b + "episodes.csv")
raw = {r["run_id"]: r for r in table(B, b + "raw_audit.csv")}
be = events(B, b)
ws = table(B, b + "windows.csv")
arms = table(B, b + "arm_receipts.csv")
assert len(ws) == 1000 and len(be) == 1362 and len(arms) == 270
assert len(bb) == len({r["run_id"] for r in bb}) == 15
assert [r["run_id"] for r in bb] == [r["run_id"] for r in json.loads(read(B, "research/r35b/matrix.json"))]
counts = Counter()
sequences = {}
for r in bb:
    rid = r["run_id"]
    tail = [w for w in ws if w["run_id"] == rid]
    cmd = [e for e in be if e["run_id"] == rid and e["event"] == "command"]
    assert len(cmd) == len({e["request_id"] for e in cmd}) == int(r["requests"])
    assert r["safe"] == r["control_ok"] == "1" and r["safety_stop"] == "0"
    assert abs(float(raw[rid]["task_path_m"]) - float(r["task_path_m"])) < 1e-9
    sequences[rid] = [(e["tick"], e["epoch"], e["request_id"], e["phase"], e["digest"],
                       e["received_step"], e["applied_step"]) for e in cmd]
    path = "reference" if r["transport"] == "reference" else "public"
    cnt = sum(e["received"] and e["applied_step"] is not None for e in cmd)
    counts[path, "proposed"] += len(cmd)
    counts[path, "accepted"] += cnt
    if r["condition"] == "delivery":
        assert [int(w["step"]) - int(r["origin_step"]) for w in tail] == list(range(20900, 21000))
        assert all(int(w["support"]) & 4 and w["pads"] == "0" and float(w["xy_mm"]) <= 15
                   and float(w["speed_mm_s"]) < 15 for w in tail)
        assert int(raw[rid]["first_carried"]) < int(tail[0]["step"])
        counts[path, "physical"] += 1
        ok = (r["claimed"] == "1" and 0 <= int(r["claim_tick"]) <= 4200
              and len(cmd) == cnt and r["receipts_ok"] == "1" and r["status"] == "verified")
        counts[path, "accepted_delivery"] += ok
    elif r["condition"] == "floor":
        assert not tail and int(r["floor_step"]) < int(r["hold_step"])
        assert r["status"] == "refused" and r["hold_floor"] == "1" and r["claimed"] == "0"
        counts[path, "floor"] += 1
    else:
        assert not tail and r["status"] == "cancelled" and int(r["pre_hold_settled_steps"]) >= 55
        denial, = [e for e in be if e["run_id"] == rid and e["event"] == "old_worker"]
        assert not denial["in_flight_at_fence"] and not denial["denial_rpc"]["sent"]
        assert denial["denial_rpc"]["err_code"] == "PERMISSION_DENIED"
        assert all(c["request_id"] != denial["request_id"] for c in cmd)
        counts[path, "revocation"] += 1
for family in ["F1", "F2", "F8"]:
    ids = ["sync_" + family + "_" + route for route in ["reference", "direct", "xr"]]
    for i, j in combinations(ids, 2):
        assert sequences[i] == sequences[j]
        assert raw[i]["physical_sha256"] == raw[j]["physical_sha256"]
        counts["matching", "pairs"] += 1
for r in arms:
    assert r["result"] in {"busy", "submit"}
    assert (r["busy_before_send"] == "1") == (r["result"] == "busy")
    if r["result"] == "busy":
        last, = [x for x in arms if x["run_id"] == r["run_id"] and x["cid"] == r["last_submit"]]
        assert r["busy_at_proposal"] == "0" and r["proposal_tick"] == last["receive_tick"]
        assert int(r["proposal_tick"]) - int(last["proposal_tick"]) == 7
        counts["arm", "busy"] += 1
gaps = [10 * (e["latest_tick"] - e["tick"]) for e in be if e["event"] == "command"
        and e["run_id"].endswith("_40") and e["op"] in {1, 3, 5}]
print("B", counts)
print("B +40 proposal to latest frame (count, min, max ms)", len(gaps), min(gaps), max(gaps))
PY
```

应见 A 的两个配对合计 2.7847、4.3899 m，B 公共部分 8 个严格末窗、6 个原协议验收、895/899 条肯定接收与应用证据，9 对同步摘要一致，4 条 busy 和 180 条提议至写前最新观测的差值范围 40–110 ms。

## 二　CPU 负例

下面仅加载 B 固定提交的四个模块并在临时目录执行。观察和策略由假会话提供，send 仅给本地计数加一，没有建立设备或网络连接。这里单独检验公共接口，不依赖原实验运行器。

```bash
python3 -I -B - <<'PY'
import subprocess
import sys
import tempfile
from pathlib import Path

ref = "3e1ef948f1b02eaeb658642f348551ee163fccc4"
scratch = tempfile.TemporaryDirectory()
src = Path(scratch.name)
for rel in ["harness/mobile.py", "harness/receipts.py",
            "backends/go2x5_wire.py", "backends/system0.py"]:
    out = src / "rua" / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(subprocess.check_output(["git", "show", f"{ref}:src/rua/{rel}"]))
sys.path.insert(0, str(src))

from rua.backends.system0 import System0Session
from rua.harness.mobile import IDLE, MobileRequest, MobileTask, primitive
from rua.harness.receipts import Unresolved


def frame():
    row = [0.0] * 52
    row[:8] = [1000, 10.0, 10.0, 1.0, 2, 1, 1001, 0]
    row[14] = row[48] = 1
    row[28], row[32], row[36], row[45] = 15, 0.60, 3, 100
    return row


class Policy:
    phase = "DONE"
    walk_is_carry = False

    def __init__(self, request):
        self.claim = False

    def step(self, frame):
        self.claim = True
        return IDLE

    def summary(self):
        return dict(claimed_success=self.claim, done_tick=1000 if self.claim else -1, aborted=False)


class Session:
    def bind(self, task_id):
        self.first = True

    def observe(self):
        if self.first:
            self.first = False
            return tuple(frame())
        raise EOFError()

    def propose(self, row, packet, phase):
        assert packet == IDLE


task = MobileTask(MobileRequest("run-X"), Session(), Policy)
print(task.run())
other = dict(task_id="run-Y", goal_sha256="0" * 64, post_cutoff_actions=1,
             safe=True, control_ok=True, at42=True)
print(task.reconcile(exit_code=0, score=other, receipts_ok=True))


class Recorder:
    writes = 0

    def settimeout(self, value):
        pass

    def send(self, packet):
        self.writes += 1
        return len(packet)


for index, value in [(7, 1), (28, 7), (38, 1), (2, 9.96), (29, 1), (5, 2), (0, 4200)]:
    channel = Recorder()
    session = System0Session(channel, 0, src)
    last = frame()
    last[index] = value
    session.rows = [(tuple(last), 0)]
    raw = session._pack(primitive(1, 1002, 1, (0.01, 0, 0), 0.45))
    session._pending = raw
    try:
        session._write(raw)
    except Unresolved:
        pass
    print(index, value, channel.writes)

scratch.cleanup()
PY
```

固定版本先返回 unknown，随后对错误来源评分返回 verified。单独检查写入点时，按顺序得到写入次数 1、1、1、1、0、0、0。修订后错误来源不得产生 verified。写入检查属部件测试，不表示完整链路中实际发生了越权。
