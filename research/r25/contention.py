"""Graph-free contention test of the original Source.poll path under a busy Python peer.
The fixture emits no simulator or mode events and provides no startup authorization.
"""

import json
import os
from pathlib import Path

from r7_exit import ownership
from r12_life import PRIVATE
from r13_environment import island
from r17_batch import WS, legacy, own

BENCH = (
    PRIVATE.split("lttng-sessiond")[0]
    + r"""
mount -n --bind "$WBC_ROOT_R8" "$WBC_ROOT_R8"
mount -n -o remount,bind,ro "$WBC_ROOT_R8"
export PYTHONPATH="$2:$PYTHONPATH"
cd "$1"
/usr/bin/python3 -B - <<'END'
import json,time,sys,subprocess,threading,statistics
from pathlib import Path
from r14_online import Source
root=Path.cwd()
original=sys.getswitchinterval()
assert original==.005
summary=[]
with open('sim.log','xb') as f,subprocess.Popen(['/bin/sleep','30'],stdout=f) as p:
 src=Source(root,p,'fixture')
 try:
    for j,interval in enumerate([original,.00025,.00025,original,original,.00025,.00025,original]):
        sys.setswitchinterval(interval)
        stop=threading.Event()
        def busy():
            while not stop.is_set():pass
        worker=threading.Thread(target=busy)
        worker.start()
        begin=time.perf_counter()
        cost=[]
        try:
            while time.perf_counter()-begin<.65:
                t=time.perf_counter_ns()
                src.poll()
                cost.append((time.perf_counter_ns()-t)/1e6)
        finally:
            stop.set()
            worker.join(1)
        assert not worker.is_alive() and src.gate.state=='NEW'
        summary.append(dict(order=j,switch_s=interval,median=statistics.median(cost),max=max(cost),samples_ms=cost))
 finally:
    p.terminate()
    src.close()
    sys.setswitchinterval(original)
z=[statistics.median([r['median'] for r in summary if r['switch_s']==k]) for k in [original,.00025]]
json.dump(dict(measured_ms=z,blocks=summary),open('result.json','w'))
print(z)
END"""
)


def run(o):
    save = o / "stress"
    save.mkdir()
    assert ownership() == dict(processes=[], released_after_check=3)
    with own(WS, legacy.native.r3.r2.OUT):
        island(save, Path("scripts"), "bound", BENCH, {})
    print(json.loads((save / "result.json").read_text())["measured_ms"])


if __name__ == "__main__":
    run(Path(os.environ["O"]))
