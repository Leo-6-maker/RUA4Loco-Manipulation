"""Keep 1 ms rejection. Capture the same four raw Linux clocks in one small C routine."""

import json
import os
import subprocess
from pathlib import Path

from cooperative import build
from stage import change, digest

BINDING = """
_snapshot=c.PyDLL(str(Path(__file__).with_name("stamps.so"))).stamps
_snapshot.argtypes=[c.POINTER(c.c_int64)]
_snapshot.restype=c.c_int

def snapshot25():
    values=(c.c_int64*4)()
    if _snapshot(values)!=0:raise OSError("clock_gettime failed")
    return tuple(values)
"""


def stage(o):
    build(o)
    f = o / "observer"
    p = f / "online25.py"
    s = change(p.read_text(), '("T1","T2")', '("U1","U2")').replace("SYS0-R25.2", "SYS0-R25.3")
    p.write_text(s)
    subprocess.run(
        [
            "cc",
            "-std=c11",
            "-O2",
            "-fPIC",
            "-shared",
            "-Wall",
            "-Werror",
            Path(__file__).with_name("stamps.c"),
            "-o",
            f / "stamps.so",
        ],
        check=True,
    )
    p = f / "r22_clock_guard.py"
    before = p.read_text()
    s = (
        change(
            before,
            """                lo = clock()
                real = time.time_ns()
                bt = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                hi = clock()""",
            """                lo,real,bt,hi = snapshot25()""",
        )
        + BINDING
    )
    assert (
        before[before.index("                t = Tick(") :]
        == s[s.index("                t = Tick(") : -len(BINDING)]
    )
    p.write_text(s)
    for p in f.glob("*.py"):
        compile(p.read_text(), p.name, "exec")
    (f / "pin.json").write_text(
        json.dumps({p.name: digest(p) for p in f.iterdir() if p.suffix in (".py", ".so")}, indent=2)
    )


def closed(third):
    (d,) = (third / "T1/runs").iterdir()
    ev = list(map(json.loads, (d / "ros.jsonl").read_text().splitlines()))
    assert not any(k in ("key", "ac", "bc") for _, k, v in ev)
    assert [v for _, k, v in ev if k == "exit"] == [0, 0]
    v = json.loads((d / "final22.json").read_text())
    assert v["clock"] == "width" and all(v[k + "_joined"] for k in ["watch", "reader", "meter"])
    assert json.loads((third / "T1_after.json").read_text()) == dict(
        released_after_check=3, processes=[]
    )
    raw = list(map(json.loads, (d / "brackets.jsonl").read_text().splitlines()))
    fault = next(r for r in raw if r["fault"])
    width = fault["hi"] - fault["lo"]
    assert width > 1000000
    (third / "T1/score.json").write_text(
        json.dumps(
            dict(
                tag="T1",
                run=d.name,
                qualified=False,
                stage="before first key",
                fault="width",
                width_ns=width,
                task_writes=0,
                keys=[],
                clean=True,
            )
        )
    )


if __name__ == "__main__":
    closed(Path(os.environ["THIRD"]))
    stage(Path(os.environ["O"]))
