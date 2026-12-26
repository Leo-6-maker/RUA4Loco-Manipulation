"""Read-only Python 3.11+ verifier. No simulator or ROS imports."""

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
        raise RuntimeError("assertions required")
    delivery = (root / "Measurements.zip").is_file()
    if delivery:
        hashes = dict(
            row.split("  ", 1)[::-1] for row in (root / "WSL-SHA256SUMS").read_text().splitlines()
        )
        arc = zipfile.ZipFile(root / "Measurements.zip")
        assert len(set(arc.namelist())) == len(arc.namelist())
        for name in arc.namelist():
            assert name.startswith("c01/") and ".." not in name.split("/")
            with arc.open(name) as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == hashes[name], name
        for key in [
            "Review.html",
            "Ledger.csv",
            "scores.json",
            "identity.json",
            "pairs.json",
            "failures.json",
            "results.json",
            "factors.json",
            "SYS0_R28.md",
            "REPRODUCE.md",
            "check_export.py",
        ]:
            assert (root / key).read_bytes() == arc.read("c01/" + key), key

    def raw(name):
        return arc.read("c01/" + name) if delivery else (root / name).read_bytes()

    def obj(name):
        return json.loads(raw(name + ".json"))

    def same(a, b):
        assert math.isclose(a, b, abs_tol=1e-8, rel_tol=1e-9), (a, b)

    s = obj("A1/score")
    target = [1000 * x for x in obj("factors")["A1"]["reset"][:3]]
    rows = list(csv.DictReader(io.StringIO(raw("A1/physical.csv").decode())))
    gaps = [
        math.dist([float(v[k + "_mm"]) for k in "xyz"], target)
        for v in rows
        if s["phases"]["B_hold"] <= float(v["wall"]) < s["precheck"]
    ]
    assert (
        len(gaps) == s["B_frames"]
        and min(gaps) > 10
        and s["chain_ok"]
        and s["qualified"]
        and s["task_writes"] == 0
    )
    same(min(gaps), s["B_gap_mm"][0])
    same(max(gaps), s["B_gap_mm"][1])
    ledger = list(csv.DictReader(io.StringIO(raw("Ledger.csv").decode("utf-8-sig"))))
    scores = obj("scores")
    summary = obj("results")
    assert len(scores) == summary["verified"] and len(ledger) == summary["total_rows"]
    assert len(obj("failures")) == summary["failure_count"]
    count = frames = routes = 0
    for key, z in scores.items():
        directory = z["group"] + "/" + key + "/"
        states = raw(directory + "states.bin")
        assert len(states) == 134 * 8 * z["frames"]
        frames += z["frames"]

        def tip(k, data=states):
            return [1000 * x for x in struct.unpack_from("<3d", data, (134 * k + 91) * 8)]

        for e in z["epochs"]:
            b = e["b"]
            r = [math.dist(tip(k), e["target"]) for k in range(b, b + 2000)]
            same(max(r), e["installed"]["max"])
            same(math.sqrt(sum(x * x for x in r) / len(r)), e["installed"]["rms"])
            assert sum(v <= 10 for v in r) == e["installed"]["under"]
            for j in (e["entry"], e["hold"] - 1, e["hold"]):
                assert struct.unpack_from("<2d", states, (134 * j + 4) * 8) == (15.0, 0.0)
        if z["group"] != "line":
            continue
        e = z["epochs"][-1]
        echo = [math.dist(tip(k), e["origin"]) for k in range(e["hold"] - 500, e["hold"])]
        same(max(echo), z["end_gap"]["max"])
        same(echo[-1], z["end_gap"]["last"])
        paths = obj(directory + "paths")
        assert not obj(directory + "requests")
        for path, m in zip(paths, z["moves"], strict=True):
            k = e["entry"] + path[1] * 5 // 2
            assert (
                k == m["step"]
                and e["installed"]["max"] <= 10
                and len(path[4]["ee"]["waypoints"]) == 51
            )
            same(tip(k + 1750)[2] - tip(k)[2], m["delta"][2])
            points = [[x * 1000 for x in r["position"]] for r in path[4]["ee"]["waypoints"]]
            residual = []
            for j in range(1751):
                a, u = divmod(min(j, 1250), 25)
                q = [
                    x + (y - x) * u / 25
                    for x, y in zip(points[a], points[min(50, a + 1)], strict=True)
                ]
                residual.append(math.dist(tip(k + j), q))
            same(math.sqrt(sum(v * v for v in residual) / len(residual)), m["absolute"]["rms"])
            same(max(residual), m["absolute"]["max"])
            count += 1
        routes += 1
    assert count == summary["paths"] and frames == summary["physical_frames"]
    for pair in obj("pairs"):
        if "net" in pair:
            same(
                scores[pair["active"]]["moves"][0]["delta"][2]
                - scores[pair["control"]]["moves"][0]["delta"][2],
                pair["net"],
            )
    print(
        "verified",
        len(scores),
        "completed copies",
        frames,
        "frames",
        routes,
        "ROS route sessions",
        count,
        "paths",
        len(gaps),
        "native B observations",
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
