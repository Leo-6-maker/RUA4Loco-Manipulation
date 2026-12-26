"""Profile the first broken contract without connecting a plant."""

import math
import os
from pathlib import Path

from paired import encode, lines, obj


def gap(a, b):
    return math.dist(a[:3], b[:3]) * 1000


def theta(p, q):
    x, y = p[3:], q[3:]
    return 2 * math.acos(
        min(
            1,
            abs(sum(a * b for a, b in zip(x, y, strict=True))) / (math.hypot(*x) * math.hypot(*y)),
        )
    )


def compare(o, f):
    info = {}
    for k in ("original1", "continuation1"):
        d = o / "port" / k
        logs = lines(d / "events.jsonl")
        reports = obj(d / "inspection.json")
        obs = obj(d / "windows.json")
        assert len(obs) == 2
        packets = []
        for times, payload, *_ in obs:
            edge = list(zip(payload, payload[1:], strict=False))
            packets.append(
                dict(
                    count=len(times),
                    t=times[0],
                    first_mm=gap(*edge[0]),
                    first_rad=theta(*edge[0]),
                    worst_mm=max(gap(a, b) for a, b in edge),
                    old_to_start_mm=gap(
                        payload[0], reports[len(packets) if k == "continuation1" else 0]["old"]
                    ),
                )
            )
        info[k] = dict(
            packets=packets,
            checks=sum(e["event"] == "comparison" for e in logs),
            vetoes=sum(e["event"] == "veto" for e in logs),
        )
        assert all(q["carried"] for q in reports)
    # Same historical TCP inputs for both bindings. An envelope check, not live authorization.
    sample = {x["label"]: x for x in obj(f / "prior/binding.json")["inputs"] if x["tag"] == "V1"}
    rows = lines(f / "prior/V1/ros.jsonl")
    x = [
        e
        for _, k, e in rows
        if k == "ee" and e[2] == 1 and sample["B0"]["epoch"] <= e[0] <= sample["lastB"]["epoch"]
    ]
    old = sample["B0"]["old"]
    path = obj(o / "port/continuation1/windows.json")[0][1]
    assert gap(old, path[0]) < 1e-7
    check = []
    for t, p, _mode in x:
        check.append(
            [t, gap(p, old), gap(p, path[1]), gap(p, path[-1]), max(gap(p, v) for v in path)]
        )
    assert len(check) > 100
    info["V1"] = dict(
        start=check[0][0],
        last=check[-1][0],
        rows=len(check),
        minimum=list(map(min, zip(*check, strict=True)))[1:],
        eligible=sum(v[1] <= 10 and v[4] <= 10 for v in check),
    )
    (o / "V1_gap.csv").write_text(
        "t,old_mm,legacy_jump_mm,end_mm,furthest_mm\n"
        + "".join(",".join(map(str, v)) + "\n" for v in check)
    )
    for key in ("p1", "p2"):
        q = obj(o / ("mrt/" + key + ".json"))
        assert [len(v["matched"]) for v in q["rows"]] == [2, 1]
        info[key] = [q["before_rad"], q["after_rad"]]
    (o / "native.json").write_text(encode(info))
    print(info)


if __name__ == "__main__":
    compare(Path(os.environ["O"]), Path(os.environ["F"]))
