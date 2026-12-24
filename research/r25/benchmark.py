"""Paired computation-only timing on first-generation immutable inputs."""

import json
import os
from pathlib import Path

from r7_exit import ownership
from r12_life import PRIVATE
from r13_environment import island
from r17_batch import WS, legacy, own

PROGRAM = (
    PRIVATE.split("lttng-sessiond")[0]
    + r"""
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export PYTHONPATH="$1/../observer:$PYTHONPATH"
cd "$1"
/usr/bin/python3 -B - <<'TEST'
import online25,sys0_probe,r2_probe,r1_probe,json,time,statistics
from pathlib import Path
from r16_path import world,bound,inspect
from go2_x5_planning import ee_trajectory
assert Path(sys0_probe.__file__).parent==online25.here and not Path('/dev/input').exists()
x=json.load(open('snapshot.json'))
d=x["pre"]
old=d["reference_window"][1][-1]
pose=d["actual"]
def work():
 first=r2_probe.prior.preview(r2_probe.prior.request("C2"),pose,x["base"],d["controller"])
 check=[]
 for name in ("M0","C2"):
    doc=world(old,pose,name)
    w=bound(ee_trajectory,doc,pose,d["controller"])
    check.append(inspect(old,pose,doc,w))
 return first,check
def suspend():
 return json.dumps((r2_probe.prior.request("C2"),pose,x["base"],d["controller"]),allow_nan=False)
rows=[]
for i in range(16):
 z={}
 for fun in ([work,suspend] if i%2==0 else [suspend,work]):
    lo=time.monotonic_ns()
    v=fun()
    z[fun.__name__]=(time.monotonic_ns()-lo)/1e6
    if fun is work:
        assert v[1]==x['detail'] and v[0]==x['legacy']
    else:assert r2_probe.prior.preview(*json.loads(v))==x['legacy']
 rows.append(z)
json.dump(dict(rows=rows,old=statistics.median(x["work"] for x in rows),snapshot=statistics.median(x["suspend"] for x in rows),same=True),open('measured.json','w'))
TEST"""
)


def run(o, d):
    save = o / "latency"
    save.mkdir()
    events = [json.loads(t) for t in (d / "ros.jsonl").read_text().splitlines()]
    snap = json.loads((d / "preview22.json").read_text())
    t, _, legacy_result = next(r for r in events if r[1] == "sys0_preview")
    base = next(v[1] for a, k, v in reversed(events) if a < t and k == "obs")
    (save / "snapshot.json").write_text(
        json.dumps(
            dict(
                pre=snap["pre"],
                legacy=legacy_result,
                detail=[x["detail"] for x in snap["rows"]],
                base=base,
            )
        )
    )
    assert ownership() == dict(processes=[], released_after_check=3)
    with own(WS, legacy.native.r3.r2.OUT):
        island(save, Path("scripts"), "timing", PROGRAM, {})
    print((save / "measured.json").read_text()[-90:])


if __name__ == "__main__":
    run(Path(os.environ["O"]), next((Path(os.environ["FIRST"]) / "N1/runs").iterdir()))
