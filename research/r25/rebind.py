"""Isolated planner only. Directional probes use the first R24 command on the C2 clock.
No graph, no send, no new endpoint, no completion claim."""

import json
import os
from pathlib import Path

from benchmark import PROGRAM
from r7_exit import ownership
from r13_environment import island
from r17_batch import WS, legacy, own

WORK = (
    PROGRAM.split("x=json.load")[0]
    + r"""
x=json.load(open('samples.json'))
rows=[]
for v in x["inputs"]:
 old,pose=v["old"],v["pose"]
 for k,u in dict(M0=None,C2=None,**x["coeff"]).items():
    doc=world(old,pose,k if not u else "C2")
    if u:
        for pt in doc["ee"]["waypoints"]:
            frac=(pt["position"][2]-old[2])/.01
            pt["position"]=[a+frac*b/1000 for a,b in zip(old[:3],u)]
    win=bound(ee_trajectory,doc,pose,v["epoch"])
    metrics=inspect(old,pose,doc,win)
    assert 'ANCHOR' not in metrics["reject"]
    rows.append(dict(tag=v["tag"],label=v["label"],kind=k,metrics=metrics))
json.dump(rows,open('results.json','x'),indent=2,allow_nan=False)
TEST"""
)


def main(o):
    save = o / "bindings"
    save.mkdir()
    (save / "samples.json").write_bytes((o / "binding.json").read_bytes())
    clean = dict(processes=[], released_after_check=3)
    assert ownership() == clean
    with own(WS, legacy.native.r3.r2.OUT):
        island(save, Path("scripts"), "bindings", WORK, {})
    assert ownership() == clean
    a = json.loads((save / "results.json").read_text())
    for flag in [True, False]:
        group = [z["metrics"] for z in a if (z["label"] == "ready") == flag]
        print(
            flag,
            len(group),
            sum(not x["reject"] for x in group),
            min(x["first_jump_m"] for x in group),
        )
    print([x["metrics"]["reject"] for x in a if x["tag"] == "V1" and x["label"] == "lastB"])


if __name__ == "__main__":
    main(Path(os.environ["O"]))
