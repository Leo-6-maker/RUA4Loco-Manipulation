"""No ROS graph. Test that timestamp collection is bounded by independent enclosing reads.
The archived adverse trace must still trip the unmodified gate.
"""

import json
import os
import sys
import time
from pathlib import Path


def verify(o, third):
    sys.path.insert(0, str(o / "observer"))
    from r22_clock_guard import ClockGate, Credential, Tick, snapshot25

    (d,) = (third / "T1/runs").iterdir()
    identity = Credential(**json.loads((d / "final22.json").read_text())["auth"])
    gate = ClockGate(identity)
    for line in (d / "brackets.jsonl").read_text().splitlines():
        x = json.loads(line)
        gate.accept(
            Tick(identity, x["lo"], x["real"], x["bt"], x["hi"], x["pulse"], True, x["continuous"])
        )
        assert gate.fault == x["fault"]
    assert gate.fault == "width"
    a = []
    for _ in range(20000):
        lo = time.monotonic_ns()
        rt = time.time_ns()
        bt = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        x = snapshot25()
        assert (
            lo <= x[0] <= x[-1] <= time.monotonic_ns()
            and rt <= x[1] <= time.time_ns()
            and bt <= x[2] <= time.clock_gettime_ns(time.CLOCK_BOOTTIME)
        )
        a.append(x[-1] - x[0])
    result = dict(
        n=len(a),
        min_ns=min(a),
        max_ns=max(a),
        over_1ms=sum(k > 1000000 for k in a),
        replay=gate.fault,
    )
    print(result)
    (o / "stamps.json").write_text(json.dumps(result))


if __name__ == "__main__":
    verify(Path(os.environ["O"]), Path(os.environ["THIRD"]))
