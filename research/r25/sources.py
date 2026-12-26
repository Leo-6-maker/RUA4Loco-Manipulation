"""Collect the provenance bracket in one native call too. Keep original clock and age predicates."""

import json
import os
import sys
from pathlib import Path

from stage import change, digest
from stamp_stage import BINDING, stage


def setup(o):
    stage(o)
    f = o / "observer"
    p = f / "online25.py"
    p.write_text(
        change(p.read_text(), '("U1","U2")', '("V1","V2")').replace("SYS0-R25.3", "SYS0-R25.4")
    )
    p = f / "r17_feed.py"
    orig = p.read_text()
    s = change(
        orig,
        """    start = clock()
    rt = wall()
    end = clock()""",
        """    start,rt,_,end = snapshot25()""",
    )
    p.write_text(s + "\nimport ctypes as c\n" + BINDING)
    # Same source evidence, same older bound. Leave the gate and all failure paths untouched.
    assert s[s.index("    src = info") :] == orig[orig.index("    src = info") :]
    for p in f.glob("*.py"):
        compile(p.read_text(), p.name, "exec")
    (f / "pin.json").write_text(
        json.dumps({p.name: digest(p) for p in f.iterdir() if p.suffix in (".py", ".so")}, indent=2)
    )


def verify(o, previous):
    (d,) = (previous / "U1/runs").iterdir()

    def rows(k):
        return list(map(json.loads, (d / (k + ".jsonl")).read_text().splitlines()))

    before = rows("supervision")
    dual = rows("dual")
    event = next(r for r in dual if not r["accepted"])
    packet = {
        r["key"]: r for r in before if r["event"] == "COMMIT" and r["seq"] == event["seq"][r["key"]]
    }
    widths = {k: v["hi"] - v["lo"] for k, v in packet.items()}
    assert widths["ac"] > 1000000 >= widths["odom"]
    assert all(0 <= event[k][1] <= event[k][3] <= event[k][2] <= 100000000 for k in widths)
    assert json.loads((previous / "U1/score.json").read_text())["chain_ok"]
    sys.path.insert(0, str(o / "observer"))
    import time

    import r17_feed

    data = []
    for _ in range(20000):
        lo = time.monotonic_ns()
        rt = time.time_ns()
        x = r17_feed.snapshot25()
        assert lo <= x[0] <= x[3] <= time.monotonic_ns() and rt <= x[1] <= time.time_ns()
        data.append(x[-1] - x[0])
    r = dict(
        widths_ns=widths,
        source_packet=event,
        n=len(data),
        peak_ns=max(data),
        over_1ms=sum(k > 1000000 for k in data),
    )
    print(widths, max(data))
    (o / "source_check.json").write_text(json.dumps(r, indent=2))


if __name__ == "__main__":
    out = Path(os.environ["O"])
    setup(out)
    verify(out, Path(os.environ["FOURTH"]))
