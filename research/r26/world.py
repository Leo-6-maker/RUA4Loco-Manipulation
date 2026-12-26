"""Branch once at a verified normal boundary. Test the same world goal on both routes."""

import os
import shutil
from pathlib import Path

import numpy as np
from campaign import batch, matrix
from forecast import scene
from paired import encode, eq, lines, load, norm, verify


def main(o):
    here = Path(__file__).resolve().parent
    root = o / "world"
    root.mkdir()
    for k in ("build.py", "cal.json", "launch.py"):
        shutil.copyfile(o / "lab" / k, root / k)
    (root / "build").mkdir()
    shutil.copy2(o / "lab/build/testbed", root / "build/testbed")
    shutil.copyfile(here / "world_client.py", root / "agent.py")
    shutil.copyfile(here / "client.py", root / "base_client.py")
    shutil.copyfile(here / "settle.py", root / "settle.py")
    shutil.copyfile(Path("src/rua/harness/physical_handoff.py"), root / "physical_handoff.py")
    cases = {}
    for prefix in ("F", "G"):
        for k, method, duration in [("normal", "same", 390), ("release", "measured", 220)]:
            name = prefix + "_" + k
            cases[name] = dict(
                matrix()[prefix + "C"],
                intent="world",
                normal=True,
                generation=name,
                method=method,
                duration=duration,
            )
    (root / "design.json").write_text(encode(cases))
    batch(root, cases)


def review(o):
    root = o / "world"
    m = scene()
    result = []
    for p in ("F", "G"):
        pairs = []
        for kind in ["normal", "release"]:
            d = root / (p + "_" + kind)
            audit = verify(d, m)
            log = lines(d / "client.jsonl")
            v = next(x for x in log if x["event"] == "decision")
            a, b = load(d)
            x = a[:, 91:94] * 1000
            stop = (2300 + matrix()[p + "C"]["shift"] + 720) * 5 // 2
            i = stop + v["k"] * 5
            eq(x[i], v["x"])
            target = np.array(v["goal"])
            np.testing.assert_allclose(target, x[stop - 5] + matrix()[p + "C"]["delta"], atol=1e-12)
            q = dict(
                name=d.name,
                disposition=v["result"],
                wait=v["k"] * 0.01,
                distance=norm(x[i] - target),
                goal=target,
                position=x[i],
                observed=x[stop - 5],
                consumed=audit["consumed"],
                steps=len(a),
                issued=any(r["event"] == "send" for r in log),
            )
            if kind == "normal":
                pre = a[:stop].copy()
                assert q["issued"] and audit["consumed"][-1]["event"] == "next"
                q.update(peak=max(norm(x[i + 1300 : i + 1801] - target)), end=x[i + 1800])
                q.update(success=bool(q["peak"] <= 0.5))
            else:
                eq(pre, a[:stop])
                eq(pairs[0]["goal"], target)
                assert not q["issued"] and q["disposition"] == "REPLAN"
                q.update(residual=max(norm(x[i:] - x[i])))
            pairs.append(q)
            np.savetxt(
                root / (d.name + ".csv"),
                np.c_[a[stop:, 1] - a[stop, 1], x[stop:], norm(x[stop:] - target)],
                delimiter=",",
                fmt="%.8f",
                header="time,x,y,z,miss",
                comments="",
            )
        result += pairs
    (o / "world.json").write_text(encode(result))
    print([(v["name"], v.get("peak"), v["distance"]) for v in result])


if __name__ == "__main__":
    folder = Path(os.environ["O"])
    if not (folder / "world").exists():
        main(folder)
    review(folder)
