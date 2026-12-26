"""Keep the same worker from OCS2 reset through two intents. No native I/O."""

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
from campaign import batch
from forecast import scene
from paired import encode, eq, lines, load, norm, obj, verify
from stage import once


def install(o):
    d = o / "session"
    d.mkdir()
    for f in [
        "agent.py",
        "base_client.py",
        "physical_handoff.py",
        "settle.py",
        "launch.py",
        "build.py",
        "cal.json",
    ]:
        shutil.copy2(o / "world" / f, d / f)
    for f in ["plant.cpp", "solver.cpp", "async_driver.hpp"]:
        shutil.copy2(o / "lab" / f, d / f)
    p = d / "plant.cpp"
    s = once(
        p.read_text(),
        'event("reset_OCS2");',
        """event("reset_OCS2");
        check(paced && same && brake==360,"only normal completion here");
        pipeline.reset(new Pipeline(api));""",
    )
    s = once(s, "pipeline->pump(drive-again", "pipeline->pump(drive-entry")
    s = once(
        s,
        "if (drive>=send && drive!=stop",
        """if (drive==stop+20) check(intent && !pipeline->pending && u[19]==51,"previous intent must have reached output");
      if (drive>=send && drive!=stop""",
    )
    p.write_text(s)
    p = d / "agent.py"
    s = once(
        p.read_text(),
        "        u = base.local(",
        """        if self.s['coast']:
            self.log(k, "withheld", goal=self.goal.tolist())
            self.dead=True
            return 0,base.zero
        u = base.local(""",
    )
    p.write_text(s)
    cases = {}
    for method, sign in [("continue", 1), ("reverse", -1), ("coast", 1)]:
        for k in ("F", "G"):
            cfg = obj(o / "world" / (k + "_normal") / "scenario.json")
            label = k + "_" + method
            cases[label] = dict(
                cfg,
                delta=[sign * x for x in cfg["delta"]],
                paced=True,
                coast=method == "coast",
                generation=label,
            )
    (d / "design.json").write_text(encode(cases))
    (d / "build").mkdir()
    shutil.copy2(o / "lab/build/solver.o", d / "build/solver.o")
    subprocess.run(
        [sys.executable, d / "build.py", os.environ["W"], d / "build", "plant", "link"], check=True
    )


def score(o):
    d = o / "session"
    m = scene()
    result = []
    for z in lines(d / "islands.jsonl"):
        if not z["completed"]:
            continue
        p = d / z["case"]
        v = obj(p / "scenario.json")
        a, b = load(p)
        x = a[:, 91:94] * 1000
        j = {
            r["event"]: int(r["step"])
            for r in csv.DictReader((p / "markers.csv").read_text().splitlines())
        }
        assert not {"HOLD_applied", "reenter"}.intersection(j)
        i = j["prior"]
        early = max(norm(x[i + 1300 : i + 1801] - x[i] - v["prior"]))
        t = i + 1850
        hit = next(r for r in lines(p / "client.jsonl") if r["event"] == "decision")
        eq(x[t], hit["x"])
        eq(x[t - 55] + v["delta"], hit["goal"])
        goal = hit["goal"]
        read = verify(p, m)
        assert early <= 0.5 and ("next" not in j if v["coast"] else j["next"] == t)
        peak = max(norm(x[t + 1300 : t + 1801] - goal))
        move = x[t + 1800] - x[t]
        arrival = np.loadtxt(p / "arrival.csv", delimiter=",", skiprows=1)
        bind = arrival[arrival[:, 6] == 1]
        assert len(bind) == (2 if v["coast"] else 3)
        assert len(read["consumed"]) == len(bind)
        for consumed, hit_at in zip(read["consumed"], bind, strict=True):
            assert consumed["first"] == j["reset_OCS2"] + int(hit_at[4]) * 5 // 2
        result.append(
            dict(
                name=p.name,
                coast=v["coast"],
                goal=goal,
                prior_peak=early,
                peak=peak,
                move=move,
                start=x[t],
                success=bool(peak <= 0.5),
                check=read,
                bind=bind,
                servo_outputs=len(arrival),
                max_lag_ms=5 * max(arrival[:, 4] - arrival[:, 0]),
            )
        )
        np.savetxt(
            d / (p.name + ".csv"),
            np.c_[a[i:, 1] - a[i, 1], x[i:], norm(x[i:] - goal)],
            delimiter=",",
            fmt="%.8f",
            header="time,x,y,z,miss",
            comments="",
        )
    (o / "session.json").write_text(encode(result))
    print([(r["name"], r["peak"], r["move"][2]) for r in result])


if __name__ == "__main__":
    o = Path(os.environ["O"])
    d = o / "session"
    if not d.exists():
        install(o)
    if "--score" not in sys.argv:
        c = obj(d / "design.json")
        batch(d, {k: c[k] for k in sys.argv[1:]} if sys.argv[1:] else c)
    score(o)
