# J1 只读交叉核验

本页只复算已提交证据，不启动 SDK、仿真或任何写端。代码与结果提交分开，结果提交只在 reports/r36_joint 下新增证据。完整执行候选见 [checks.json](checks.json)。应在结果提交根目录运行，代码需与候选一致。表中历史原件路径与锁定环境要求见 [B 侧报告](../r36b/g1/REPORT.md)。在原机重新获得 SDK 数据见 [独立复算入口](ENTRY.md)。网络和设备隔离、共享锁均由 SDK 脚本处理。

## 复原 35 对数值内核会话

这两份记录是合成输入下的审查摘要，保留原始输入前缀、逐拍提议、选择、SDK 请求摘要、门控、撤回与接收端证据。两个内核逐会话相同的字段只存一次。不同字段按内核分列。脚本合成的活动编号和忙位不提供实物受理、驱动或完成真值。

```bash
set -euo pipefail
source .venv/bin/activate
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export D=$(mktemp -d)
R=reports/r36_joint
J=72916f103516e8b4bcb3913d1faa8d3416e48c9d
git diff --exit-code "$J" HEAD -- research tests src uv.lock "$R"/{lock,selector,sources}.json
sha256sum --check --quiet "$R/SHA256SUMS"
python - <<'PY'
import json, os, hashlib
from pathlib import Path
R=Path("reports/r36_joint")
read=lambda p:json.loads(p.read_bytes())
rows=[r for p in (R/"sdk").glob("*.json") for r in read(p)]
rows.sort(key=lambda r:r["index"])
assert [r["index"] for r in rows]==list(range(35))
for k,d in read(R/"sdk-index.json").items():
    assert all(not r["shared"].keys() & r[k].keys() for r in rows)
    data=dict(d["header"],sessions=[r["shared"] | r[k] for r in rows])
    raw=(json.dumps(data,sort_keys=True,allow_nan=False)+"\n").encode()
    assert hashlib.sha256(raw).hexdigest()==d["sha256"]
    (Path(os.environ["D"])/(k+".json")).write_bytes(raw)
PY
python -m research.r36_joint.recount --sdk "$D/SkylakeX.json" "$D/Nehalem.json" | cmp - "$R/comparison.json"
python -m research.r36_joint.fx | cmp - "$R/fx.json"
python -m research.r36_joint.stress | cmp - "$R/stress.json"
python -I -B tests/r36b/g1/emit_cases.py | cmp - reports/r36b/g1/terminals.csv
python -m pytest -q -p no:cacheprovider tests/r36_joint tests/r36b/g1
```

最后一个断流反例会在子进程 stderr 出现 partial frame。只要父进程成功且 22 行与封存表逐字节一致，代表反例被保留。160 格逐字节对比只在相同数值分派下要求成立。异机可重算配对一致性并另报浮点分量变化，不能以跨内核容差替代本机重放。

```bash
flock -w 300 "$HOME/.cache/rua/r35-physics.lock" python -m research.r36_joint.recount | cmp - reports/r36_joint/matrix.json
```

## 来源和机会表

需已获取 agy 的固定提交。下列命令验证两侧清单、全部导入 blob，以及从 A 的两张表独立复算首差类数和 D3 的预算摘要。无原始轨迹重建，获益和损失均不能从这些行直接推断。

```bash
python - <<'PY'
import csv, hashlib, json, subprocess
from pathlib import Path
from collections import Counter
from research.r36b.policy import _sha
R=Path("reports/r36_joint")
meta=json.loads((R/"sources.json").read_bytes())
A=meta["A"]
def show(rel):
    return subprocess.check_output(["git","show",A+":"+rel])
def sha(raw):
    return hashlib.sha256(raw).hexdigest()
base="reports/r36a/g1/"
raw=show(base+"manifest.json")
assert sha(raw)==meta["manifest_sha256"]
m=json.loads(raw)
files=m["code_sha256"] | {base+k:v for k,v in m["files_sha256"].items()}
assert len(files)==15 and all(sha(show(p))==h for p,h in files.items())
for name,v in meta["imports"].items():
    assert Path(name).read_bytes()==show(name)
    assert subprocess.check_output(["git","rev-parse",A+":"+name],text=True).strip()==v["git_blob"]
b=json.loads(Path("reports/r36b/g1/manifest.json").read_bytes())["sha256"]
assert len(b)==44 and all(sha(Path(k).read_bytes())==v for k,v in b.items())
def records(file):
    return csv.DictReader(show(base+file+".csv").decode().splitlines())
d=list(records("first_differences"))
f=[r for r in d if r["alt_policy"]=="H2_full"]
t=json.loads((R/"risk.json").read_bytes())
assert len({(r["run_id"],r["alt_policy"]) for r in d})==len(d)==108
assert len(f)==36 and Counter(r["category"] for r in f)==t["categories"]
assert Counter(r["alt_policy"] for r in d if r["diverged"]=="True")==t["changed_by_policy"]
for flag,k in [("True","H1_win_exposed"),("False","H1_fail_possible")]:
    assert Counter(r["alt_action"] for r in f if r["diverged"]=="True" and r["historical_h1_phys_success"]==flag)==t[k]
ages=[[r["state_id"],int(r["vision_repeat_age"]),r["chosen_action"],
       *(float(r[a+"_"+k]) for a in ("arm","base") for k in ("phys_budget_s","phys_margin_s","claim_diag_margin_s"))]
      for r in records("age_sweep") if r["table_kind"]=="v2_static_geometry_probe" and r["source_batch"]=="A2-CF"]
assert len(ages)==28 and _sha(ages)==t["A2_CF_geometry_digest"]==json.loads((R/"stress.json").read_bytes())["d3"]["projection_sha256"]
PY
```

## 供 agy 独立核验的最小索引

| 项目 | 建议检查的封存位置 |
|---|---|
| 5 个 FX × 三策略 | [cases](fx.json) 的 traces、without_active_id、differences |
| 两项 D2 压力 | [stress](stress.json) 的 d2_busy、d2_wait、d2_signed 及 [stall](sdk/stall.json) 的开爪前一拍 |
| 7 个恢复几何 | d3.static 共 28 行。用上面的 age_sweep 投影另算 |
| 失效事务 | retired.rejections、[race](sdk/race.json)、[revoke](sdk/revoke.json) |
| F4 目标切换 | goal_update 两路。先核同前缀，再查 1060 拍目标版本和动作 |
| 缺证终态 | [terminals.csv](../r36b/g1/terminals.csv) 的 no_record、lost_ack、invalid、torn。复核摘要不可推导缺失签收 |
| 签收方式 | 只读核联合执行 SHA，在 research/r36a-agy 发布独立结果和完整 SHA。联合树不代签 |
