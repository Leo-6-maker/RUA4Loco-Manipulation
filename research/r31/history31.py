"""Reapply the archived R29 ruler and independent contract tests. No historical relabelling."""

import os
import sys
from pathlib import Path

import numpy as np
from paired import encode
from trials import o, obj

p29 = Path(os.environ["P29"])
sys.path.insert(0, str(p29 / "plan/docs/plans"))
import analysis29  # noqa: E402
import score_r29_pose  # noqa: E402


def main():
    result = {}
    analysis29.out = p29 / "distances"
    for path in sorted((p29 / "measures").glob("prior-*.json")):
        v = obj(path)
        if not v.get("done"):
            result[path.stem] = dict(done=False)
            continue
        g = np.fromfile(p29 / "distances" / (path.stem + ".bin")).reshape(-1, 17)[:-1]
        h = v["h"]
        s = score_r29_pose.summarize(
            dict(
                schema="rua.r29.pose.v1",
                frame="world",
                unit="m",
                step_ns=2000000,
                reset_xyzw=v["reset"],
                ticks=[[int(a[0]), *a[1:4], *a[5:8], a[4]] for a in g.tolist()],
                active_end_step=h - 1,
                hold_request_step=h,
            )
        )
        assert all(s[k] == v[k] for k in s if k not in ("scope",))
        result[path.stem] = s
    past = obj(p29 / "agent.json")
    receipts = []
    for name, old in past.items():
        path = p29 / "measures" / ("line-" + name + ".json")
        v = obj(path)
        r = analysis29.agent(v, p29 / "line" / name)
        assert __import__("json").loads(encode(r)) == old
        receipts.extend([dict(case=name, **x) for x in r["receipts"]])
    (o / "past.json").write_text(encode(dict(pose=result, receipts=receipts, agent=past)))
    print("historical agent", len(receipts), sum(r["error_complete"] for r in receipts))
    print(
        "old",
        [
            (
                k[-6:],
                round(v.get("tail_peak_mm", -1), 3),
                round(v.get("tail_peak_deg", -1), 2),
                (v.get("hold") or {}).get("first_outside_ms"),
            )
            for k, v in result.items()
        ],
    )


if __name__ == "__main__":
    main()
