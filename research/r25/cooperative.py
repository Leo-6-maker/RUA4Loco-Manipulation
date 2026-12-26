"""Separate stand-only observer with shorter local Python GIL timeslice. No simulation clock change."""

import json
import os
from pathlib import Path

from defer import derive
from stage import change, digest


def score_startup(o):
    (d,) = (o / "S1/runs").iterdir()

    def rows(k):
        return list(map(json.loads, (d / (k + ".jsonl")).read_text().splitlines()))

    ros = rows("ros")
    front = rows("foreground")
    final = json.loads((d / "final22.json").read_text())
    clean = json.loads((o / "S1_after.json").read_text()) == dict(
        released_after_check=3, processes=[]
    )
    assert [v for _, k, v in ros if k == "key"] == ["0"]
    assert not any(v == "OCS2" for t, k, v in ros if k == "mode")
    assert not any(k in ("ac", "bc") for _, k, v in ros)
    assert [v for _, k, v in ros if k == "exit"] == [0, 0] and clean
    assert not any(final[k] for k in ("clock", "error", "watch"))
    assert all(final[k + "_joined"] for k in ("meter", "watch", "reader"))
    t, _, fault = next(x for x in ros if x[1] == "abort_cause")
    summary = dict(
        qualified=False,
        stage="GETUP",
        ocS2=False,
        task_writes=0,
        run=d.name,
        keys=["0"],
        fault=fault,
        at=t,
        joined=True,
        clean=clean,
        queue=[[(r[1] - r[0]) * 1e-6, r[2], r[3]] for r in front[-4:]],
    )
    (o / "S1/score.json").write_text(json.dumps(summary, indent=2))


def build(o):
    derive(o)
    f = o / "observer"
    p = f / "online25.py"
    s = change(p.read_text(), '("S1","S2")', '("T1","T2")').replace("SYS0-R25.1", "SYS0-R25.2")
    s = change(
        s,
        "    captured = {}",
        """    assert sys.getswitchinterval()==.005
    sys.setswitchinterval(.00025)
    assert sys.getswitchinterval()==.00025
    (Path(sys.argv[1])/'observer_interval.json').write_text(json.dumps(dict(seconds=sys.getswitchinterval(),pid=os.getpid())))
    captured = {}""",
    )
    s = change(
        s,
        "            self.foreground25=[]",
        "            self.foreground25=[]\\n            self.read25=None".replace("\\n", "\n"),
    )
    compile(s, p.name, "exec")
    p.write_text(s)
    (f / "pin.json").write_text(json.dumps({p.name: digest(p) for p in f.glob("*.py")}, indent=2))


if __name__ == "__main__":
    import sys

    if sys.argv[1] == "audit":
        score_startup(Path(os.environ["SECOND"]))
    else:
        build(Path(os.environ["O"]))
