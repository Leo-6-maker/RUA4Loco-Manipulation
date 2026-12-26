"""Apply the same feedback stroke in the isolated R29 ROS consumer. Retain every admission check."""

import os
import subprocess
import traceback
from pathlib import Path

import series29 as bench
from trials import digest, o, obj, verify

base = Path(os.environ["P29"]) / "line/Vpost"


def source():
    p = base / "ros29.py"
    assert digest(p) == obj(base / "scenario.json")["sources"]["ros29.py"]
    a = p.read_text().replace(
        "    def offer(n, row, reverse=False):",
        "    origin31=[]\n    def offer(n, row, reverse=False):",
    )
    prefix = a.index("        end[2] += amount * 0.001")
    suffix = a.index("        gap = math.dist(old[:3],xyz)", prefix)
    return (
        a[:prefix]
        + """        if n==1000:
            assert not origin31
            origin31.extend(xyz)
        elif n==1760:
            final=[v[6:9] for v in samples[-241:]]
            peak31=max(math.dist(x, [*origin31[:2],origin31[2]+.005]) for x in final)
            record("predecessor",n,peak31)
            if len(final)!=241 or peak31>.0005:
                return
        else:
            return
        z=5 if n==1000 else 2
        target=[*origin31[:2],origin31[2]+z*.001]
        drift=(-.5849043931767661,.3548583591982471,-.021621700439511393)
        inv=((5.629165374797893,.12013295705131542,-.17399177557737816),
          (.20444289246281355,4.09650199573876,.01424056534859043),
          (-.30040945074997055,.003113263107696571,1.4726615301284798))
        bias=(0,0,0) if n==1000 else (.31,.06,0)
        delta=[1000*(target[i]-xyz[i])-drift[i]-bias[i] for i in range(3)]
        step=[sum(r[i]*delta[i] for i in range(3)) for r in inv]
        record("r31",n,list(xyz),target,step,list(old),list(owner.ee_state.position))
        if math.dist(target,xyz)>.005001 or math.hypot(*step)>10:
            record("outside",n)
            return
        end[:3]=[x+.001*v for x,v in zip(old,step)]
        amount=step[2]
        twist=0
"""
        + a[suffix:]
    )


def limited(d, script, slot, program, params):
    params["EXTEND"] = "1520"
    return island(d, script, slot, program, params)


island = bench.island


def run(mode):
    verify()
    bench.root = o / "transfer"
    bench.source = source
    # Set session length before both provenance capture and execution.
    original = bench.write

    def write(path, x):
        if path.name == "scenario.json":
            x["env"]["EXTEND"] = "1520"
        original(path, x)

    bench.write = write
    bench.island = limited
    jobs = {
        "transfer": [("ros1", 1, -28), ("ros2", 2, 20)],
        "cal": [("cal1", 1, -28), ("cal2", 2, 20)],
        "bounded": [("arc2", 2, 20), ("arc3", 3, -24), ("arc0", 0, 8)],
        "linear": [("fit1", 1, -28), ("fit2", 2, 20), ("fit3", 3, -24)],
    }
    if mode == "cal":
        bench.source = lambda: source().replace(
            "bias=(0,0,0) if n==1000 else (.31,.06,0)",
            "bias=(.8,-.04,.26) if n==1000 else (.58,-.1,.10)",
        )
    if mode in ("linear", "bounded"):
        bench.source = lambda: source().replace(
            "bias=(0,0,0) if n==1000 else (.31,.06,0)",
            "bias=(.34,-.02,.25) if n==1000 else (.58,-.1,.10)",
        )
    if mode == "bounded":
        linear = bench.source()
        marker = '        record("r31",n'
        assert linear.count(marker) == 1
        # Plan a new admissible endpoint without editing any issued sample or physical goal.
        bench.source = lambda: linear.replace(
            marker,
            """        if n==1760:
            ideal=[x+v*.001 for x,v in zip(old,step)]
            scale=min(1,.00980/math.dist(ideal,xyz))
            plan=[x+(v-x)*scale for x,v in zip(xyz,ideal)]
            record("design31",n,target,ideal,scale,plan)
            step=[1000*(v-x) for v,x in zip(plan,old)]
"""
            + marker,
        )
    for name, ph, shift in jobs[mode]:
        try:
            bench.run(name, "A", ph, shift)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            assert bench.ownership() == dict(processes=[], released_after_check=3)
            (bench.root / name / "exception.log").write_text(traceback.format_exc())
        print(name, flush=True)


if __name__ == "__main__":
    import sys

    run(sys.argv[1] if len(sys.argv) > 1 else "transfer")
