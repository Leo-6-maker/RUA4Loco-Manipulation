"""Create a standalone local viewer. Preserve missing policy and missing tail as gaps."""

import json
import os
from pathlib import Path

import numpy as np
from geometry import load


def build(o):
    data = load(o / "geometry.json")
    for x in data:
        if not x.get("frames"):
            continue
        (slot,) = o.parent.glob("c??/" + x["tag"])
        score = load(slot / "score.json")
        table = np.loadtxt(slot / "physical.csv", delimiter=",", skiprows=1)
        t = table[:, 1]
        x["b"] = score["phases"]["B_hold"] - score["key"]["4"]
        x["gap"] = [
            [round(tt - score["key"]["4"], 6), round(g, 5), round(z, 4), int(i)]
            for i, tt, _, _, _, z, g, *_ in table
            if np.isfinite(g) and tt < score["key"]["2"]
        ]
        if x["steady"]:
            use = t >= score["chain"]["ack"]
            xyz = table[use, 3:6]
            dx = xyz - xyz[0]
            x["taildata"] = [
                [
                    round(tt - score["chain"]["ack"], 6),
                    round(np.linalg.norm(q), 5),
                    round(-q[2], 5),
                    int(i),
                ]
                for tt, q, i in zip(t[use], dx, table[use, 0], strict=True)
            ]
    html = Path(__file__).with_name("review.html").read_text()
    (o / "Review.html").write_text(
        html.replace("__R25__", json.dumps(data, allow_nan=False, separators=(",", ":")))
    )


if __name__ == "__main__":
    build(Path(os.environ["O"]))
