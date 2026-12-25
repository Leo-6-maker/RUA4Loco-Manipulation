"""Run with standard Python only. Reads compressed raw records without extracting them."""

import csv
import hashlib
import io
import json
import math
import struct
import sys
import zipfile
from pathlib import Path


def check(folder):
    assert __debug__
    expected = {}
    for row in (folder / "WSL-SHA256SUMS").read_text(encoding="utf8").splitlines():
        h, p = row.split("  ", 1)
        expected[p] = h
    with zipfile.ZipFile(folder / "Measurements.zip") as z:
        names = set(z.namelist())
        assert len(names) == len(z.namelist())
        for name in names:
            with z.open(name) as f:
                h = hashlib.sha256()
                while b := f.read(1048576):
                    h.update(b)
                assert expected[name] == h.hexdigest(), name

        def read(p):
            return z.read("c01/" + p)

        def doc(p):
            return json.loads(read(p))

        def rows(p):
            return list(csv.DictReader(io.StringIO(read(p).decode("utf-8-sig"))))

        def tip(buf, k):
            return tuple(v * 1000 for v in struct.unpack_from("<3d", buf, (134 * k + 91) * 8))

        log = rows("Ledger.csv")
        assert len(log) == 95 and (folder / "Ledger.csv").read_bytes() == read("Ledger.csv")
        native = log[0]["file"]
        bracket = json.loads(read(native + "/brackets.jsonl").splitlines()[-1])
        assert not bracket["continuous"] and bracket["delta"][0] > 900000000
        assert not any(json.loads(a)[1] == "key" for a in read(native + "/ros.jsonl").splitlines())
        assert doc("A1_after.json") == dict(processes=[], released_after_check=3)
        assert {r["name"] for r in log if r["trace_complete"] == "False"} == {"DB", "NW"}
        count = 0
        for r in log[1:]:
            if not r["peak_mm"]:
                continue
            p = r["file"] + "/"
            cfg = doc(p + "scenario.json")
            marks = {v["event"]: int(v["step"]) for v in rows(p + "markers.csv")}
            buf = read(p + "states.bin")
            assert len(buf) == marks["simulation_end"] * 134 * 8
            j = marks["prior"] + 1850 if cfg.get("coast") else marks["next"]
            goal = json.loads(r["goal"])
            peak = max(math.dist(tip(buf, k), goal) for k in range(j + 1300, j + 1801))
            assert abs(peak - float(r["peak_mm"])) < 1.0e-8
            if r["backend"] == "session":
                assert "HOLD_applied" not in marks
                assert (peak <= 0.5) == (not cfg["coast"])
                assert j == marks["prior"] + 1850
                assert (
                    math.dist(
                        goal, [x + y for x, y in zip(tip(buf, j - 55), cfg["delta"], strict=True)]
                    )
                    < 1.0e-8
                )
            count += 1
        assert count == 68
        for stem in ("G", "F"):
            a, b = [doc("world.json")[i] for i in ([0, 1] if stem == "F" else [2, 3])]
            assert (
                a["goal"] == b["goal"] and a["success"] and not b["issued"] and b["distance"] > 48
            )
        for x in doc("sweeps.json")[1:]:
            p = x["name"] + "/"
            ref = read("lab/" + p + "states.bin")
            long = read("tail/" + p + "states.bin")
            assert long.startswith(ref)
            for key in ["quiet", "fixed", "fixed120", "measured", "predicted", "ack"]:
                t = x["brake"] + round(x["shadows"][key]["wait"] * 500)
                errors = [math.dist(tip(long, t), tip(long, t + k)) for k in range(1001)]
                assert max(errors) > 0.5
                if key in ("measured", "predicted", "fixed120"):
                    assert max(errors[:501]) <= 0.5
        s = doc("prior/V1/score.json")
        v = [
            tuple(float(r[k + "_mm"]) for k in "xyz")
            for r in rows("prior/V1/physical.csv")
            if float(r["wall"]) >= s["chain"]["ack"]
        ]
        assert len(v) == 288 and round(math.dist(v[0], v[-1]), 2) == 51.33
        print(dict(files=len(names), ledger=len(log), rescored=count, V1=len(v), tails=9))


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
