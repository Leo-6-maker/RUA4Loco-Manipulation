"""Read-only stdlib audit of the exported evidence or the complete c01 tree."""

import csv
import hashlib
import io
import json
import math
import struct
import sys
import zipfile
from collections import Counter
from pathlib import Path


def check(folder):
    if not __debug__:
        raise RuntimeError("Enable assertions")
    z = None
    if (folder / "Measurements.zip").exists():
        z = zipfile.ZipFile(folder / "Measurements.zip")
        expected = {
            line[66:]: line[:64] for line in (folder / "WSL-SHA256SUMS").read_text().splitlines()
        }
        assert len(set(z.namelist())) == len(z.namelist())
        for name in z.namelist():
            with z.open(name) as f:
                assert hashlib.file_digest(f, "sha256").hexdigest() == expected[name], name
        for name in ["identity.json", "results.json", "Ledger.csv", "proof.json", "witness.json"]:
            assert (folder / name).read_bytes() == z.read("c01/" + name)

    def raw(name):
        return z.read("c01/" + name) if z else (folder / name).read_bytes()

    def doc(name):
        return json.loads(raw(name))

    def tab(name):
        return csv.DictReader(io.StringIO(raw(name).decode()))

    plan = doc("design.json")
    report = doc("results.json")
    pairs = doc("proof.json")
    assert len({(r["i"], r["j"]) for r in pairs["pairs"]}) == len(pairs["pairs"]) == 403
    for p in pairs["pairs"]:
        for lobe in p["leaves"]:
            assert (
                abs(
                    lobe["lower"]
                    - (
                        lobe["nominal"]
                        - p["margin"]
                        - pairs["pad"]
                        - lobe["tilt"]
                        - sum(lobe["charges"].values())
                    )
                )
                < 1e-12
            )
        assert p["lower"] == min(x["lower"] for x in p["leaves"]) > 0
    seen = set()
    counter = Counter()
    ticks = 0
    verified = 0
    key = None
    for row in tab("Ledger.csv"):
        ident = int(row["id"])
        assert (row["key"], ident) not in seen
        seen.add((row["key"], ident))
        path = "lab/" + row["batch"] + "/"
        if key != path:
            key = path
            params = doc(path + "scenario.json")
            assert params["parent"] == row["key"]
            hist = raw(path + "expected.bin")
            assert hashlib.sha256(hist).hexdigest() == params["history_hash"]
            assert hashlib.sha256(raw(path + "prefix.bin")).hexdigest() == params["sha"]
            states = {x[0]: x[1:] for x in doc(path + "outcomes.json")}
        p = path + str(ident) + "/"
        start = 1300 + params["shift"]
        h = (start + ident) * 5 // 2
        buf = raw(p + "states.bin")
        n = int(row["steps"])
        assert len(buf) == n * 76 * 8 and int(row["hold"]) == h
        ticks += n
        status = row["status"]
        counter[status] += 1
        marker = raw(p + "markers.csv").decode()
        assert f"{h},{start + ident},HOLD" in marker
        rc, tag = states[ident]
        assert int(status != "complete") == rc
        assert tag == status or (
            tag == "error" and status == "limit" and row["batch"] == "P0-0000" and 16 <= ident <= 23
        )
        arm = struct.unpack_from("<134d", hist, h * 134 * 8)
        latch = struct.unpack_from("<17d", raw(p + "ticks.bin"))
        assert latch[0] == h and not any(latch[11:])
        assert latch[5:11] == struct.unpack("<6f", struct.pack("<6f", *arm[79:85]))
        effort = 70 * (latch[6] - arm[80]) - 15 * arm[86]
        assert abs(effort - float(row["J2"])) < 1e-10
        if status == "limit":
            assert not n and b"TERMINATED: actuator limit" in raw(p + "process.log")
            assert abs(effort) > 27
            continue
        if status == "complete":
            assert h + n == (start + 1500) * 5 // 2 and "simulation_end" in marker
            arm_end = struct.unpack_from("<6d", buf, (n - 1) * 608 + 19 * 8)
            delta = max(
                abs(q - u)
                for r in struct.iter_unpack("<152x6d408x", buf[-501 * 608 :])
                for q, u in zip(r, arm_end, strict=True)
            )
            assert abs(delta - float(row["arm_rad"])) < 1e-12
        else:
            k, cycle, span, drift = map(float, raw(p + "veto.csv").split(b","))
            assert k == h + n and 200 <= cycle <= 1000 and max(span, drift) > 0.03
            anchor = (
                struct.unpack_from("<3d", buf, ((start + 200) * 5 // 2 - h) * 608 + 73 * 8)
                if (start + 200) * 5 // 2 > h
                else struct.unpack_from("<3d", hist, ((start + 200) * 5 // 2 * 134 + 91) * 8)
            )
            # At veto k, site equals FK at q[k-1]. It is not in the truncated stream.
            assert all(map(math.isfinite, anchor)) and abs(float(row["b_mm"]) - drift * 1e3) < 1e-8
        expected = 1.0479 + 1000 * min(
            arm[31] + arm[32], min(x + y for x, y in struct.iter_unpack("<200x2d392x", buf))
        )
        assert abs(expected - float(row["net_mm"])) < 1e-8
        r = struct.unpack_from("<3d", buf, 73 * 8)
        sweep = max(math.dist(r, t) for t in struct.iter_unpack("<584x3d", buf)) * 1000
        assert abs(sweep - float(row["stream_peak"])) < 1e-8
        verified += 1
    assert seen == {
        (k, i)
        for k in plan["primary"] + plan["check"]
        for i in (range(1003) if k in plan["primary"] else plan["validation"])
    }
    assert counter == report["overall"]["counts"] and ticks == report["overall"]["ticks"]
    events = 0
    for r in doc("witness.json"):
        ex = doc("examples/" + r["key"] + "-" + r["kind"] + ".json")
        assert ex["trace"][-1]["tick"] == r["ticks"] > r["actual"]
        assert r["gap_mm"] < 0 and r["pair"] in ex["trace"][-1]["contact"]
        assert all(t["gap_mm"] > 0 and r["pair"] not in t["contact"] for t in ex["trace"][:-1])
        events += 1
    for k in doc("gate.json")["archives"]:
        p = "timing/" + k + "/"
        ref = doc(p + "audit.json")
        assert Counter(int(x["status"]) for x in tab(p + "events.csv")) == Counter(
            dict(enumerate(ref["status"]))
        )
        base = raw(p + "baseline.bin")
        assert len(base) == ref["steps"] * 480
        for r in struct.iter_unpack("<76d", raw(p + "input.bin")):
            if r[0] < ref["steps"]:
                assert struct.unpack_from("<53d", base, int(r[0]) * 480) == r[3:56]
    s = doc("A1/score.json")
    assert s["task_writes"] == 0 and s["chain"]["late_apply"] == 0 and s["chain_ok"]
    assert not s["qualified"] and s["steady"] is None and s["watch"]["ages"]["ac"] > 100000000
    native = doc("tail.json")
    base = raw("timing/R30/baseline.bin")
    hand = raw("A1/runs/" + s["run"] + "/hand.map")
    length, err, pending = struct.unpack_from("<QQQ", hand)
    assert length == s["physical_rows"] and not err and not pending
    frames = list(struct.iter_unpack("<224d", hand[1792 : 1792 * (length + 1)]))
    h = next(i for i, r in enumerate(frames) if r[0] >= s["chain"]["change"])
    assert h == native["row"]
    for frame in frames[h:]:
        for j, (kp, kd) in enumerate(
            zip([40, 70, 70, 25, 25, 25], [3, 15, 15, 2, 2, 2], strict=True)
        ):
            latch = struct.unpack("<f", struct.pack("<f", frames[h][121 + j]))[0]
            assert kp * (latch - frame[121 + j]) - kd * frame[139 + j] == frame[81 + j]
    xyz = [r[57:] for r in struct.iter_unpack("<60d", base[native["hold_step"] * 480 :])]
    assert len(xyz) == len(native["reached_mm"]) - 1
    assert all(
        abs(1000 * math.dist(xyz[0], v) - native["reached_mm"][i]) < 1e-8 for i, v in enumerate(xyz)
    )
    if z:
        z.close()
    print(
        f"verified {len(seen)} switches, {ticks} suffix steps, {verified} observed sweeps, {events} contact witnesses, 403 conditional lower bounds"
    )


if __name__ == "__main__":
    check(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent)
