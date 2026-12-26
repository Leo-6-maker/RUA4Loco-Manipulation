"""Offline stdlib check, on the unzipped WSL folder or the exported local package."""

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
    delivery = (root / "Measurements.zip").is_file()
    if delivery:
        hashes = dict(
            row.split("  ", 1)[::-1] for row in (root / "WSL-SHA256SUMS").read_text().splitlines()
        )
        arc = zipfile.ZipFile(root / "Measurements.zip")
        assert len(set(arc.namelist())) == len(arc.namelist())
        for name in arc.namelist():
            assert name.startswith("c01/") and ".." not in name
            with arc.open(name) as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == hashes[name], name
        for k in (
            "results.json",
            "Ledger.csv",
            "scores.json",
            "pairs.json",
            "identity.json",
            "native.json",
        ):
            assert (root / k).read_bytes() == arc.read("c01/" + k)

    def raw(name):
        return arc.read("c01/" + name) if delivery else (root / name).read_bytes()

    def get(name):
        return json.loads(raw(name + ".json"))

    table = list(csv.DictReader(io.StringIO(raw("Ledger.csv").decode("utf-8-sig"))))
    stats = get("results")["stats"]
    results = get("scores")
    pairs = get("pairs")
    assert len(table) == stats["started"] and len(results) == stats["complete"]
    assert set(results) == {r["run"] for r in table if r["complete"] == "1"}
    steps = paths = checked = 0
    xyz = {}
    for row in table:
        k = row["run"]
        path = row["path"] + "/"
        if k not in results:
            assert row["interrupted"] == "1" and not raw(path + "wire.jsonl")
            assert b"TERMINATED:" in raw(path + "island.log")
            continue
        r = results[k]
        scenario = get(path + "scenario")
        assert r["scenario"] == scenario
        entry = (2300 + scenario["shift"]) * 5 // 2
        data = raw(path + "states.bin")
        n = len(data) // 1072
        assert n == r["physics"] and len(data) == n * 1072
        steps += n

        def point(i, data=data):
            return struct.unpack_from("<3d", data, i * 1072 + 91 * 8)

        assert list(point(entry)) == r["p0"]
        for i in range(n):
            assert struct.unpack_from("<d", data, i * 1072)[0] == i
        events = list(csv.DictReader(io.StringIO(raw(path + "effect.csv").decode())))
        effect = [e for e in events if e["event"] == "submit"]
        assert len(effect) == len(r["paths"]) == int(row["consumed"])
        for u, e in zip(r["paths"], effect, strict=True):
            paths += 1
            start = entry + int(e["tick"]) * 5
            g = [float(e["g" + v]) for v in "xyz"]
            assert start == u["issued"] and u["target"] == g and u["apply"] >= start
            if not u["completed"]:
                assert r["gated"] and r["release"] < start + 1800
                continue
            peak = 1000 * max(math.dist(point(j), g) for j in range(start + 1300, start + 1801))
            assert abs(peak - u["peak"]) < 1e-8 and u["success"] == (peak <= 0.500000001)
            checked += 1
        if k.removesuffix("S") in pairs:
            t2 = entry + scenario["at"][1] * 5
            t3 = t2 + 1800
            z = 1000 * (point(t2)[2] - point(t3)[2])
            g = list(point(entry))
            first = g[:2] + [g[2] + 0.005]
            last = g[:2] + [g[2] + 0.002]
            peak_a = 1000 * max(
                math.dist(point(i), first) for i in range(entry + 1300, entry + 1801)
            )
            peak_b = 1000 * max(math.dist(point(i), last) for i in range(t3 - 500, t3 + 1))
            xyz[k] = z, peak_a, peak_b
    for k, r in pairs.items():
        active, a, b = xyz[k]
        silent, s, m = xyz[k + "S"]
        assert abs(active - silent - r["extra_down_mm"]) < 1e-7
        assert a <= 0.5 and b <= 0.5 and s <= 0.5 and m > 0.5 and active - silent >= 2
    assert steps == stats["physics"] and paths == stats["applied"]
    for tag in ("a", "b", "c"):
        assert get("results")["cases"]["C_" + tag + "2"]["ok"]
        assert not get("results")["cases"]["C_" + tag + "1"]["ok"]
    if delivery:
        print("hashed", len(arc.namelist()))
        arc.close()
    print(
        "verified",
        len(table),
        "launches",
        steps,
        "steps",
        paths,
        "effects",
        checked,
        "windows",
        len(pairs),
        "pairs",
    )


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions required")
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
