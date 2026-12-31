"""R37 review of a fixed public snapshot. No controller, replay engine or launch path."""

import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

BASE = Path(sys.argv[1] if len(sys.argv) == 2 else ".").resolve()
R = BASE / "reports/r37"
A = BASE / "reports/audit_r37"
M = "0966b6017a98f16559a4295efe35fbfff68f886d"
H = "2c96a32a1418bb014a66586560719bb211b25f24"


def check(test, what):
    if not test:
        raise ValueError(str(what))


def read(path):
    return json.loads(path.read_bytes())


def table(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def lines(path):
    return [json.loads(t) for t in path.read_bytes().splitlines()]


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(obj):
    return digest(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def verify_gate(name, count, starts, closed):
    folder = R / name
    info = read(folder / "stage.json")
    auth = R / "acceptance" / name
    binding = read(auth / "binding.json")
    check((info["M"], info["H"]) == (M, H), "source")
    for key in ("E", "H", "M", "stage", "grant", "execution", "session"):
        check(info[key] == binding[key], key)
    check((info["assigned"], info["started"], info["closed"]) == (count, starts, closed), name)
    check(info["assignment"] == binding["allocation"], "allocation")
    check(info["consumed"] and info["complete"] == (name == "D"), "consumption")
    check(digest((auth / "binding.json").read_bytes()) == info["binding"], "binding")
    check(len(binding["groups"]) == 9, "groups")
    for filename, sha in binding["groups"].items():
        check(digest((auth / filename).read_bytes()) == sha, filename)
    for path, expected in [
        (R / f"execution-{name}.json", info["execution"]),
        (R / "ENDPOINTS.md", binding["endpoints"]),
        (A / "CONDITIONAL.json", info["grant"]),
        (folder / "ledger.csv", info["ledger"]),
        (folder / "raw_index.csv", info["raw_index"]),
        (folder / "physical.jsonl", info["physical"]),
    ]:
        check(digest(path.read_bytes()) == expected, path)
    log = lines(folder / "watch.jsonl")
    check(log[0]["receipt"] == info["spent"], "receipt")
    seq = [("consumed", None)]
    for i in range(1, starts + 1):
        seq.extend([("begin", i), ("spawn", i)])
        if i <= closed:
            seq.append(("sealed", i))
    if name == "D":
        seq.append(("complete", None))
        check(log[-2]["seal"] == info["batch"], "D seal")
    else:
        check(info["halt"]["order"] == 17 and canonical(info["halt"]) == info["stop"], "STOP")
        check(log[-2]["mono_ns"] < info["halt"]["monotonic_ns"] < log[-1]["mono_ns"], "stop time")
    seq.append(("returned", None))
    check([(e["stage"], e.get("order")) for e in log] == seq, "dispatcher order")
    check(all(u["mono_ns"] < v["mono_ns"] for u, v in zip(log, log[1:], strict=False)), "clock")
    check(log[-1]["free"] and log[-1]["consumed"] and log[-1]["stop"] == (name == "V"), "return")
    plan = A / ("DEV8.csv" if name == "D" else "EVAL24.csv")
    check(digest(plan.read_bytes()) == binding["matrix"], "matrix")
    blocks = table(plan)
    rows = table(folder / "ledger.csv")
    assigned = table(folder / "assignments.csv")
    check(len(rows) == len(assigned) == count == len(blocks) * 4, "matrix size")
    for i, (row, spec) in enumerate(zip(rows, assigned, strict=True)):
        b = blocks[i // 4]
        check(row["arm"] == b[f"arm_{i % 4 + 1}"], "arm order")
        for key in ("block_id", "template", "phase", "shift", "vision_seed", "xr_added_ms"):
            check(row[key] == b[key], key)
        check(all(row[k] == v for k, v in spec.items() if k != "disturbances"), spec["run_id"])
        check(int(row["order"]) == i + 1 and row["stage"] == name, "order")
        check(int(row["started"]) == int(row["dispatched"]) == int(i < starts), "dispatch")
        check(int(row["finished"]) == int(i < closed), "closed")
        if i >= starts:
            check(row["status"] == "not_started" and row["primary_credit"] == "0", "unstarted")
            for key in ("at42", "measured_exit42", "full_acceptance", "observed_s", "evidence"):
                check(row[key] == "NA", (i, key))
    raw = table(folder / "raw_index.csv")
    idx = {p["key"] for p in raw}
    check(len(idx) == len(raw) == info["n_raw"], "index")
    packets = lines(folder / "physical.jsonl")
    check([p["order"] for p in packets] == list(range(1, starts + 1)), "packet coverage")
    for row, packet in zip(rows[:starts], packets, strict=True):
        for filename in ("start.json", "dispatch.json", "physical.json"):
            check(row["run_id"] + "/" + filename in idx, "raw assignment")
        check(canonical(packet["proof"]) == row["evidence"], "physical proof")
    return rows, packets


def physical(row, p):
    """Reconstruct the 500 Hz predicates that are observable in the public projection."""
    if p["safety"]["stop"]:
        check((row["stage"], row["order"]) == ("V", "17"), "unexpected stop")
        check(p["safety"]["stop"] == [[3065, "table_collision"]] and p["n"] == 3065, "alarm")
        check(p["safety"]["exit"] == 2 and row["terminal"] == "native_protection", "terminal")
        check(row["trigger_count"] == row["place_reached"] == row["changed"] == "0", "timing")
        return "0"
    check(p["safety"]["exit"] == p["safety"]["collision"] == p["safety"]["floor"] == 0, "safety")
    if p["n"] < 21000:
        check(row["category"] == "refusal_short_window", "short record")
        return "NA"

    def frames(key):
        return {t for a, b in p[key] for t in range(a, b)}

    close = max(t for t, aperture in p["grip"] if aperture == 0)
    opened = min(t for t, aperture in p["grip"] if aperture > 0 and t > close)
    lift = frames("both") & frames("free") & frames("high") & set(range(close, opened))
    tail = set(range(20900, 21000))
    touch = frames("contact")
    carried = bool(lift) and set(range(min(lift), opened)) <= touch and opened in touch
    placed = tail <= frames("align") & frames("b") & frames("slow") and not (touch & tail)
    check(carried and placed and opened < 20900, "unexpected long-window evidence")
    return "1"


def pairs(folder, rows):
    data = table(folder / "paired.csv")
    lookup = {(r["block_id"], r["arm"]): r for r in rows}
    seen = set()
    for p in data:
        b, tag, target = p["block_id"], p["comparison"], p["endpoint"]
        check(tag in ("C3-C0", "C3-C1", "C3-C2"), tag)
        seen.add((b, tag, target))
        x, y = lookup[b, "C3"][target], lookup[b, tag[-2:]][target]
        check((x, y) == (p["trial"], p["reference"]), (b, target))
        check(int(p["credited_delta"]) == (x == "1") - (y == "1"), "credit")
        check(int(p["min_delta"]) == (x == "1") - (y != "0"), "lower")
        check(int(p["max_delta"]) == (x != "0") - (y == "1"), "upper")
    check(
        {k[2] for k in seen}
        == {"at42", "measured_exit42", "delivered_exit42", "credible_claim", "full_acceptance"},
        "endpoints",
    )
    check(len(data) == len(seen) == len(rows) // 4 * 15, "pair coverage")
    return len(data)


def observation_screen(folder, proofs):
    # Compare XY decisions at existing B-table verification times only.
    # This is a retrospective diagnostic, never a replacement for a physical score.
    t = {(x["order"], x["tick"], x["point"]): x for x in table(folder / "transitions.csv")}
    points = []
    for v in table(folder / "verification.csv"):
        if v["point"] == "D3_recover_a" or v["reason"] == "unrecoverable_drop_off_table":
            continue
        u = t[v["order"], v["tick"], v["point"]]
        check(v["source"] == u["source_tick"] and int(v["source"]) <= int(v["tick"]), "frame")
        check(v["visible_B"] == "1" and v["visible_pads"] == "0", "scope")
        p = proofs[int(v["order"]) - 1]["proof"]
        end = int(v["tick"]) * 5
        check(100 <= end <= p["n"], "observation time")
        truth = all(
            any(lo <= end - 100 and hi >= end for lo, hi in p[key])
            for key in ("align", "slow", "b")
        ) and not any(lo < end and hi > end - 100 for lo, hi in p["contact"])
        check(truth == bool(int(v["cutoff_pass"])), "preceding window")
        single = float(v["visible_xy_mm"])
        median = float(u["median_five_xy_mm"])
        check((single <= 15) == bool(int(v["public_pass"])), "original XY")
        points.append((single, median, truth, v["order"]))
    tests = {}
    for label, i, threshold in (("single15", 0, 15), ("median15", 1, 15), ("single17", 0, 17)):
        miss = [x[3] for x in points if x[i] > threshold and x[2]]
        extra = [x[3] for x in points if x[i] <= threshold and not x[2]]
        tests[label] = {"miss": miss, "extra": extra}
    return {
        "n": len(points),
        "positive": sum(p[2] for p in points),
        "orders_by_error": tests,
        "positive_max_negative_min_mm": {
            key: [
                round(max(x[i] for x in points if x[2]), 4),
                round(min(x[i] for x in points if not x[2]), 4),
            ]
            for i, key in enumerate(("single", "median"))
        },
    }


def describe(name, counts):
    folder = R / name
    rows, packets = verify_gate(name, *counts)
    delays = {"contact": [], "both": []}
    for row, packet in zip(rows[: len(packets)], packets, strict=True):
        p = packet["proof"]
        score = physical(row, p)
        check(score == row["at42"], ("physical", name, row["order"]))
        close = min(t for t, width in p["grip"] if width == 0)
        for key in delays:
            if score == "0":
                check(not p[key] and (p["n"] - close) * 2 == 50, "early stop")
            else:
                delays[key].append(2 * (p[key][0][0] - close))
    choices = table(folder / "choices.csv")
    moves = [r for r in choices if r["move"] == "1" and float(r["dz_mm"]) < 0]
    known = [r for r in moves if r["lower"] != "NA"]
    negative = [r for r in known if float(r["lower"]) < 0]
    risk = [
        r
        for r in negative
        if r["progress"] != "NA"
        and float(r["bottom"]) <= 5
        and float(r["wrist"]) + float(r["lower"]) <= 20
    ]
    arms = {}
    for arm in ("C0", "C1", "C2", "C3"):
        group = [r for r in rows if r["arm"] == arm and r["started"] == "1"]
        arms[arm] = {
            "observations": dict(Counter(r["at42"] for r in group)),
            "intervened": sum(r["changed"] == "1" for r in group),
        }
    return {
        "started": len(packets),
        "assigned": len(rows),
        "pairs": pairs(folder, rows),
        "first_close_to_contact_ms_no_alarm": {
            k: [len(v), min(v), max(v)] for k, v in delays.items()
        },
        "by_arm": arms,
        "short": dict(
            Counter(r["abort_reason"] for r in rows if r["category"] == "refusal_short_window")
        ),
        "all_b_checks": observation_screen(folder, packets),
        "placement": {
            "choices": len(choices),
            "down": len(moves),
            "calculable": len(known),
            "negative": len(negative),
            "underlying_risk": len(risk),
            "risk_by_block": dict(Counter(r["block_id"] for r in risk)),
            "minimum_lower_mm": round(min(float(r["lower"]) for r in known), 4),
            "extra_decisions": sum(r["action"] != "KEEP" for r in choices),
        },
    }


def main():
    pins = read(Path(__file__).with_name("public_sha256.json"))
    for relative, expected in pins.items():
        check(digest((BASE / relative).read_bytes()) == expected, relative)
    d = read(R / "D/stage.json")
    v = read(R / "acceptance/V/binding.json")
    check(d["spent"] == v["G2"]["D_spent"] and d["batch"] == v["G2"]["D_batch"], "D to V")
    check(d["session"] == v["session"], "T0")
    result = {"D": describe("D", (32, 32, 32)), "V": describe("V", (96, 17, 16))}
    result["V02"] = {
        r["arm"]: [int(r["pad_during_ms"]), round(float(r["y_drift_during_mm"]), 3)]
        for r in table(R / "V/waves.csv")
        if r["block_id"] == "V02" and r["trigger"] == "release_b"
    }
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
