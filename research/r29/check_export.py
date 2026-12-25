"""Python 3.11+, read only. Rebuild scores without the controller, NumPy, or live verdicts."""

import csv
import hashlib
import io
import json
import math
import struct
import sys
import zipfile
from pathlib import Path


def check(root):
    if not __debug__:
        raise RuntimeError("checks require assertions")
    archive = (root / "Measurements.zip").is_file()
    if archive:
        hashes = dict(
            line.split("  ", 1)[::-1] for line in (root / "WSL-SHA256SUMS").read_text().splitlines()
        )
        z = zipfile.ZipFile(root / "Measurements.zip")
        assert len(set(z.namelist())) == len(z.namelist())
        for key in z.namelist():
            assert key.startswith("c01/") and ".." not in key.split("/")
            with z.open(key) as f:
                assert hashlib.file_digest(f, "sha256").hexdigest() == hashes[key], key
        for name in [
            "Ledger.csv",
            "identity.json",
            "Review.html",
            "results.json",
            "B1.json",
            "Report.html",
            "check_export.py",
        ]:
            assert hashlib.sha256((root / name).read_bytes()).hexdigest() == hashes["c01/" + name]

    def read(key):
        return z.read("c01/" + key) if archive else (root / key).read_bytes()

    def obj(key):
        return json.loads(read(key))

    def rows(key, n):
        return list(struct.iter_unpack("<" + str(n) + "d", read(key)))

    def near(a, b):
        assert abs(a - b) < 1e-6, (a, b)

    def xyz(a, k):
        return struct.unpack_from("<3d", a, 8 * (134 * k + 91))

    def markers(d):
        return [
            (x["event"], int(x["step"]))
            for x in csv.DictReader(io.StringIO(read(d + "markers.csv").decode()))
        ]

    def angle(a, r, k):
        x, y, z, w = r[3:7]
        m = math.sqrt(sum(v * v for v in [x, y, z, w]))
        x, y, z, w = x / m, y / m, z / m, w / m
        R = (
            1 - 2 * (y * y + z * z),
            2 * (x * y - w * z),
            2 * (x * z + w * y),
            2 * (x * y + w * z),
            1 - 2 * (x * x + z * z),
            2 * (y * z - w * x),
            2 * (x * z - w * y),
            2 * (y * z + w * x),
            1 - 2 * (x * x + y * y),
        )
        actual = struct.unpack_from("<9d", a, 8 * (134 * k + 94))
        trace = sum(x * y for x, y in zip(R, actual, strict=True))
        return math.degrees(math.acos(min(1, max(-1, (trace - 1) / 2))))

    data = obj("B1.json")["data"]
    total = 0
    count = 0
    paths = 0
    settled = 0
    validated = 0
    for name in [*data, *obj("B1-stop.json")]:
        d = "fork/" + name + "/"
        a = read(d + "states.bin")
        n = len(a) // 1072
        assert len(a) == 1072 * n
        total += n
        count += 1
        drives = rows(d + "ticks.bin", 46)
        live = [row for row in drives if row[24]]
        first = int(live[0][0])
        ref = live[0][27:30]
        if name in data:
            near(
                math.sqrt(
                    math.fsum(
                        math.dist(xyz(a, k), ref) ** 2 for k in range(first + 500, first + 2500)
                    )
                    / 2000
                )
                * 1000,
                data[name]["rms"],
            )
            plans = rows(d + "plans.bin", 73)
            for c, p in zip(live, plans, strict=True):
                assert c[23] <= p[0] and p[0] + 0.15 < c[26]
                assert struct.pack("<6f", *p[31:37]) == struct.pack("<6f", *c[5:11])
                assert struct.pack("<6f", *[x * 0.4 for x in p[67:73]]) == struct.pack(
                    "<6f", *c[11:17]
                )
            assert len({v[25] for v in live}) == 1 + (name[0] != "N")
        else:
            h = dict(markers(d))["HOLD"]
            near(
                max(math.dist(xyz(a, k), xyz(a, h)) * 1000 for k in range(h, n)),
                obj("B1-stop.json")[name]["sweep"],
            )
    for name in obj("results.json")["line"]:
        d = "line/" + name + "/"
        score = obj("measures/line-" + name + ".json")
        a = read(d + "states.bin")
        n = score["n"]
        assert len(a) == 1072 * n
        count += 1
        total += n
        pol = obj(d + "policies.json")
        r = pol[0][5] if pol else None
        drives = rows(d + "ticks.bin", 46)
        commands = obj(d + "commands.json")
        marks = markers(d)
        sub = [v for v in obj(d + "events.json") if v[1] == "submit"]
        assert len(set(v[2] for v in sub)) == len(sub)
        for v in sub:
            matches = [
                p for p in pol if p[1] == v[2] and p[0] >= v[0] and p[4] == v[7] and p[5] == v[8]
            ]
            if score["done"]:
                assert matches
            validated += int(bool(matches))
        if name.startswith("V"):
            for i in {p[1] for p in pol if p[2] == 2}:
                p = next(p for p in pol if p[1] == i and p[2] == 2)
                if score["done"]:
                    assert abs(p[3] - p[4]) < 1e-6 and len(p[5]) == 7
        for c in drives:
            if c[0] >= n:
                continue
            if c[17] > 0:
                u = commands[int(c[17]) - 1]
                assert u[2] == 2 and tuple(u[4:]) == c[5:17]
                assert struct.unpack_from("<d", a, 1072 * int(c[0]) + 16)[0] == 2
        paths += len(obj(d + "paths.json"))
        if not score["done"]:
            continue
        assert marks[-1] == ("simulation_end", n)
        h = dict(marks)["HOLD"]
        settled += 1

        def err(i, raw=a, ref=r):
            return math.dist(xyz(raw, i), ref[:3]) * 1000

        near(max(err(k) for k in range(h - 501, h)), score["tail_peak_mm"])
        near(max(angle(a, r, k) for k in range(h - 501, h)), score["tail_peak_deg"])
        near(
            max(math.dist(xyz(a, h), xyz(a, k)) * 1000 for k in range(h, n)),
            score["hold"]["max_tcp_excursion_from_request_mm"],
        )
        assert (
            next((2 * (k - h) for k in range(h, n) if err(k) > 10 + 1e-9), None)
            == score["hold"]["first_outside_ms"]
        )
        for e in score["epochs"]:
            first = e["start"] + 500
            near(
                math.sqrt(sum(err(k) ** 2 for k in range(first, first + 2000)) / 2000),
                e["B"]["rms"],
            )
    for name in obj("results.json")["early"]:
        d = "early/" + name + "/"
        s = obj(d + "comparison.json")
        a = read(d + "states.bin")
        parent = read("line/" + name + "/states.bin")
        k = s["k"]
        assert a[: k * 1072] == parent[: k * 1072]
        r = obj("line/" + name + "/policies.json")[0][5][:3]
        for title, body in [("hold", a), ("active", parent)]:
            near(max(math.dist(xyz(body, j), r) for j in range(k, k + 501)) * 1000, s[title]["sec"])
        assert len(a) == s["n"] * 1072
        total += s["n"]
        count += 1
    for name in ["legacy", "legacy2", "guarded", "guarded2"]:
        events = obj("wire/" + name + "/events.json")
        assert events[-3][1] == "complete" and (events[-3][-1] == 0) == name.startswith("guarded")
    assert obj("results.json")["ticks"] == total
    print(
        "verified",
        count,
        "physics records,",
        total,
        "ticks,",
        validated,
        "solver bindings,",
        paths,
        "requests,",
        settled,
        "complete physical windows",
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]))
