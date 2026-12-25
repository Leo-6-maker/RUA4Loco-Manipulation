"""Write a self-contained offline review with all scientific scores computed before rendering."""

import json
import os
from pathlib import Path

import numpy as np
from paired import obj


def build(o):
    def chart(folder, name, stride):
        data = np.loadtxt(o / folder / (name + ".csv"), delimiter=",", skiprows=1)
        ix = np.unique(np.r_[np.arange(0, len(data), stride), len(data) - 1])
        return data[ix].round(7).tolist()

    s = obj(o / "sweeps.json")
    w = obj(o / "world.json")
    r = obj(o / "session.json")
    payload = dict(
        session=r,
        world=w,
        sweeps=s,
        pairs=obj(o / "pairs.json"),
        stats=obj(o / "analysis.json"),
        traces={x["name"]: chart("sweeps", x["name"], 1) for x in s},
        actions={
            x["name"]: chart(f, x["name"], 5)
            for f, data in [("world", w), ("session", r)]
            for x in data
        },
        torque=chart("sweeps", "transition", 1),
    )
    template = Path(__file__).with_name("review.html").read_text()
    (o / "Review.html").write_text(
        template.replace("/*DATA*/", json.dumps(payload, allow_nan=False, separators=(",", ":")))
    )


if __name__ == "__main__":
    build(Path(os.environ["O"]))
