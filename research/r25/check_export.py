"""Standard-library cross-check for the portable evidence, never executes archived code."""

import csv
import hashlib
import io
import json
import math
import statistics
import sys
import zipfile
from pathlib import Path


def check(folder):
    def parse(lines):
        return dict(
            (name, token) for token, name in (row.split("  ", 1) for row in lines.splitlines())
        )

    full = parse((folder / "WSL-SHA256SUMS").read_text(encoding="utf8"))
    with zipfile.ZipFile(folder / "Measurements.zip") as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        for k in names:
            with archive.open(k) as handle:
                h = hashlib.sha256()
                for chunk in iter(lambda: handle.read(1024**2), b""):
                    h.update(chunk)
                assert full[k] == h.hexdigest(), k

        def read(k):
            return json.loads(archive.read(k))

        geometry = read("c06/geometry.json")
        assert [x["tag"] for x in geometry if x["qualified"]] == ["V1"]
        assert sum(x["task_writes"] for x in geometry) == 0 and len(geometry) == 7
        assert len([z for z in names if z.endswith("/admission.json")]) == 7
        checked = b = under = ok = 0
        for x in geometry:
            if "frames" not in x:
                continue
            (name,) = [z for z in names if z.endswith("/" + x["tag"] + "/score.json")]
            s = read(name)
            pre = name.rsplit("/", 1)[0] + "/"
            rows = list(csv.DictReader(io.StringIO(archive.read(pre + "physical.csv").decode())))
            assert len(rows) == s["frames"] and all(
                int(y["index"]) == s["first"] + j for j, y in enumerate(rows)
            )
            checked += len(rows)
            observed = [
                y for y in rows if s["phases"]["B_hold"] <= float(y["wall"]) < s["precheck"]
            ]
            b += len(observed)
            under += sum(float(y["gap_mm"]) <= 10 for y in observed)
            ok += int(s["chain_ok"] and s["chain"]["late_apply"] == 0)
            if s["tag"] == "V1":
                xyz = [
                    [float(y[k + "_mm"]) for k in "xyz"]
                    for y in rows
                    if float(y["wall"]) >= s["chain"]["ack"]
                ]
                distance = math.dist(xyz[-1], xyz[0])
                lag = 1000 * (s["chain"]["ack"] - s["chain"]["publish"])
                assert len(xyz) == 288 and round(distance, 2) == 51.33 and round(lag, 2) == 3.77
                print("V1 ACK ms / travel mm", lag, distance)
        assert (checked, b, under, ok) == (4568, 2172, 0, 5)
        probes = read("c06/bindings/results.json")
        late = [q for q in probes if q["label"] != "ready"]
        assert len(late) == 68 and len(probes) == 88 and all(q["metrics"]["reject"] for q in late)
        hist = read("c06/history.json")
        assert (
            len(hist) == 40
            and round(statistics.median(r["prediction_mm"] for r in hist), 2) == 11.78
        )
        print("Verified", len(names), "entries and", checked, "frames")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("checks require assertions")
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent)
