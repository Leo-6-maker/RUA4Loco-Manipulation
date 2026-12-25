"""Portable, standard-library-only second scorer. Accept either the WSL c01 folder or Windows export."""

import csv
import hashlib
import io
import json
import math
import sys
import zipfile
from array import array
from pathlib import Path


def scan(root):
    zipped = (root / "Measurements.zip").exists()
    if zipped:
        z = zipfile.ZipFile(root / "Measurements.zip")
        names = z.namelist()
        assert len(set(names)) == len(names)
        hashes = {
            p: h
            for h, p in (x.split("  ", 1) for x in z.read("c01/SHA256SUMS").decode().splitlines())
        }
        for name in names:
            assert name.startswith("c01/") and ".." not in name.split("/")
            if name != "c01/SHA256SUMS":
                assert hashes[name[4:]] == hashlib.sha256(z.read(name)).hexdigest(), name
        print("validated", len(names), "archive members")

    def get(path):
        return z.read("c01/" + path) if zipped else (root / path).read_bytes()

    def table(path):
        return list(csv.DictReader(io.StringIO(get(path).decode())))

    def doubles(path, width):
        x = array("d")
        x.frombytes(get(path))
        if sys.byteorder != "little":
            x.byteswap()
        assert len(x) % width == 0
        return x

    ledger = table("Ledger.csv")
    results = json.loads(get("results.json"))
    tested = steps = success = binds = stopped = 0
    for r in ledger:
        sub = r["study"] + "/" + r["id"] + "/"
        cfg = json.loads(get(sub + "scenario.json"))
        markers = table(sub + "markers.csv")
        if r["known"] == "False":
            stopped += 1
            assert r["clean"] == "False"
            assert r["reason"] in get(
                sub + ("island.log" if cfg["paced"] else "process.log")
            ).decode(errors="replace")
            continue
        a = doubles(sub + "states.bin", 134)
        t = doubles(sub + "ticks.bin", 46)
        n = len(a) // 134
        steps += n
        tested += 1
        assert (
            n == int(r["steps"]) == int(markers[-1]["step"])
            and markers[-1]["event"] == "simulation_end"
        )
        assert markers[-2]["event"] == "HOLD"

        def tip(i, a=a):
            return a[i * 134 + 91 : i * 134 + 94]

        k = (2300 + cfg["shift"]) * 5 // 2
        b = (cfg["duration"] - 245 - (740 if cfg["task"] == "via" else 360)) * 5
        z2 = 3.5 if cfg["task"] == "change" else 2
        goals = {1: (0, 5), 2: (b - 1900, 5), 3: (b, z2), 4: (b + 1900, 0)}

        def loss(end, mm, k=k, n=n, tip=tip):
            goal = tip(k)
            goal[2] += mm * 0.001
            assert end >= 500 and k + end < n
            return 1000 * max(math.dist(tip(k + i), goal) for i in range(end - 500, end + 1))

        via = cfg["task"] == "via"
        finish = b + (3700 if via else 1800)
        assert all(
            a[i * 134] == i and a[i * 134 + 2] == 2 and a[i * 134 + 4] == 15 and a[i * 134 + 5] == 0
            for i in range(k, k + finish + 1)
        )
        events = table(sub + "effect.csv")
        sent = [x for x in events if x["event"] == "submit"]
        ids = [int(x["id"]) for x in sent]
        assert json.loads(r["ids"]) == ids and ids == sorted(set(ids))
        targets = table(sub + "targets.csv")
        assert len(targets) == len(ids) * 51 + 1
        binds += len(ids)
        for j, (key, x) in enumerate(zip(ids, sent, strict=True)):
            issued, mm = goals[key]
            assert int(x["tick"]) * 5 == issued
            assert int(x["version"]) == (
                2 if cfg["task"] in ["renew", "change"] and key == 3 else 1
            )
            ref = tip(k)
            ref[2] += mm * 0.001
            assert math.dist(ref, [float(x["g" + i]) for i in "xyz"]) < 1e-12
            when = float(targets[1 + 51 * j]["time"])
            tick = next(v for v in range(0, len(t), 46) if t[v + 25] == when)
            assert k + issued <= t[tick] < k + issued + 50 and t[tick + 24] == 51
            assert list(t[tick + 27 : tick + 30]) == [
                float(targets[51 * (j + 1)][i]) for i in "xyz"
            ]
            state = int(t[tick]) * 134
            for joint in range(6):
                u = (t[tick + 5 + joint] - a[state + 79 + joint]) * [40, 70, 70, 25, 25, 25][
                    joint
                ] + (t[tick + 11 + joint] - a[state + 85 + joint]) * [3, 15, 15, 2, 2, 2][joint]
                assert u == a[state + 71 + joint] == a[state + 118 + joint]
        gates = [loss(1800, 5), loss(b, 5), loss(b + 1800, z2)]
        for name, val in zip(["first", "handoff", "second"], gates, strict=True):
            assert abs(float(r[name]) - val) < 1e-9
        if 2 in ids:
            gates.append(loss(b - 100, 5))
        if via:
            gates.extend([loss(b + 1900, z2), loss(finish, 0)])
        ok = (
            all(ref in ids for ref in ([1, 3, 4] if via else [1, 3]))
            and max(gates) <= 0.5
            and cfg["task"] != "expire"
            and cfg["strategy"] != "S"
        )
        if via:
            rot = a[k * 134 + 94 : k * 134 + 103]
            lo = min(
                sum(x * y for x, y in zip(rot, a[i * 134 + 94 : i * 134 + 103], strict=True))
                for i in range(k, k + finish + 1)
            )
            ok = ok and lo >= 1 + 2 * math.cos(math.radians(0.5))
        assert ok == (r["clean"] == "True"), sub
        success += int(ok)
    for study, s in results.items():
        for key, x in s["arms"].items():
            rows = [r for r in ledger if r["arm"] == key and r["study"] == study]
            assert len(rows) == x["n"] and sum(r["clean"] == "True" for r in rows) == x["clean"]
    switches = table("Switches.csv")
    assert [int(r["index"]) for r in switches] == list(range(1003))
    assert (
        sum(
            int(r["index"]) > 14 and r["N0_status"] == r["P0_status"] == "complete"
            for r in switches
        )
        == 185
    )
    assert len(table("Replay.csv")) == 1 * len(ledger) + len(json.loads(get("ros.json")))
    replay = {r["file"]: r for r in table("Replay.csv")}
    assert len(replay) == len(ledger) + 10
    for r in json.loads(get("ros.json")):
        d = "transfer/" + r["id"] + "/"
        a = doubles(d + "states.bin", 134)
        marks = table(d + "markers.csv")
        k = [int(x["step"]) for x in marks if x["event"] == "reset_OCS2"][-1] + 2500
        assert k == r["origin"] and len(a) == int(replay[d + "states.bin"]["steps"]) * 134
        paths = json.loads(get(d + "paths.json"))
        assert len(paths) == len(r["paths"])
        independently = []
        for key, end, mm in [("first", 1800, 5), ("handoff", 1900, 5), ("second", 3700, 2)]:
            target = a[134 * k + 91 : 134 * k + 94]
            target[2] += mm * 0.001
            value = 1000 * max(
                math.dist(target, a[i * 134 + 91 : i * 134 + 94])
                for i in range(k + end - 500, k + end + 1)
            )
            assert abs(value - r[key]) < 1e-9
            independently.append(value)
        assert r["clean"] == (len(paths) == 2 and max(independently) <= 0.5)
    for r in ledger:
        path = r["study"] + "/" + r["id"] + "/states.bin"
        assert path in replay and (r["known"] == "False" or replay[path]["steps"] == r["steps"])
    assert sum(int(row["steps"]) for row in replay.values()) == 2427160
    if zipped:
        for p in [
            "Ledger.csv",
            "Switches.csv",
            "Divergence.csv",
            "identity.json",
            "Review.html",
            "results.json",
        ]:
            assert get(p) == (root / p).read_bytes()
        z.close()
    print(
        "verified",
        tested,
        "completed records,",
        stopped,
        "interruptions,",
        steps,
        "steps,",
        binds,
        "real bindings,",
        success,
        "clean local chains",
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    scan(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
