"""Standard-library cross-check of historical G1 pairs, separate from D/V."""

import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from .records import REPORT, check, csvfile, data, rows, save


def exact(a, b):
    n = a + b
    if not n:
        return None
    return min(1.0, sum(math.comb(n, k) for k in range(min(a, b) + 1)) / 2 ** (n - 1))


def counts(table, key):
    return Counter(r[key] for r in table)


def bit(x):
    check(x in {"0", "1", "NA"}, "bad bit")
    return {"0": 0, "1": 1, "NA": None}[x]


def measure(r):
    if bit(r["violation"]):
        return 0, 0
    if bit(r["full_window"]) != 1 or bit(r["clean_end"]) != 1:
        return None, None
    check(r["safe"] == "1" and r["observed"] == "21000", "unknown safety")
    good = int(
        not any(int(r["bad_" + key]) for key in ("chain", "position", "support", "pad", "speed"))
    )
    clear = r["retract_phase_exit"] == "1" and r["tail_clear"] == "1" and r["last_chain"] == "1"
    return good, int(good and clear)


def summary(pairs, key):
    observed = [(bit(h[key]), bit(b[key])) for b, h in pairs]
    diff = Counter(a - b for a, b in observed if None not in (a, b))
    same = sum(a == b == 1 for a, b in observed)
    n = len(pairs)
    h, b = zip(*observed, strict=True)
    credit = h.count(1) - b.count(1)
    return dict(
        n=n,
        B1=b.count(1),
        H1=h.count(1),
        B1_na=b.count(None),
        H1_na=h.count(None),
        positive=diff[1],
        negative=diff[-1],
        both_success=same,
        both_failure=diff[0] - same,
        unknown=n - diff.total(),
        delta_pp=100 * credit / n,
        bounds_pp=[100 * (credit - b.count(None)) / n, 100 * (credit + h.count(None)) / n],
        exact_known=exact(diff[1], diff[-1]),
    )


def distances(pairs):
    def path(i):
        return [float(t[i]["path_m"]) for t in pairs if t[i]["path_m"] != "NA"]

    amounts = [math.fsum(path(i)) for i in range(2)]
    sizes = [len(path(i)) for i in range(2)]
    return dict(
        measured=sizes,
        total_m=amounts,
        mean_m=[t / n if n else None for t, n in zip(amounts, sizes, strict=True)],
        conditional_saving_percent=(
            100 * (1 - amounts[1] / amounts[0])
            if sizes[0] and sizes[0] == sizes[1] and amounts[0]
            else None
        ),
    )


def verify_frame_limits(src, ledger):
    samples = defaultdict(list)
    for r in rows(src / "deadline.csv"):
        samples[r["name"]].append(r)
    expected = {
        r["name"]
        for r in ledger
        if (r["legacy_success"] == r["late_row"] == "1") or r["prior_label_agrees"] == "0"
    }
    check(set(samples) == expected, "deadline membership")
    readings = []
    for row in ledger:
        name = row["name"]
        if name not in samples:
            continue
        trace = samples[name]
        check([int(r["ms"]) for r in trace] == list(range(41800, 42000, 2)), "incomplete deadline")
        report = dict(name=name)
        for key, f in (
            ("speed", lambda x: float(x["speed_mm_s"]) >= 15),
            ("pad", lambda x: int(x["pad"]) != 0),
            ("support", lambda x: int(x["support"]) & 4 == 0),
            ("position", lambda x: float(x["xy_mm"]) > 15),
            ("wrist", lambda x: float(x["wrist_mm"]) < 20),
            ("distance", lambda x: float(x["distance_mm"]) < 80),
            ("rise", lambda x: float(x["rise_mm"]) < 40),
            ("overlap", lambda x: float(x["gap_mm"]) < 0),
        ):
            failed = [int(z["ms"]) for z in trace if f(z)]
            report[key] = dict(
                n=len(failed), first=min(failed, default=None), last=max(failed, default=None)
            )
            if key in ("speed", "pad", "support", "position"):
                check(len(failed) == int(row["bad_" + key]), "bad frame count")
        check(
            row["last_chain"] == "1" and row["safe"] == "1" and int(row["bad_chain"]) == 0,
            "chain/safety",
        )
        valid = not any(report[key]["n"] for key in ("pad", "wrist", "distance", "rise"))
        check(int(valid) == bit(row["tail_clear"]), "wrong withdrawal")
        readings.append(report)
    return readings


def run(src, write=False):
    ledger = rows(src / "ledger.csv")
    packets = data(src / "inputs.json")
    check(len(ledger) == 96 and len(packets) == 673, "R34 coverage")
    by_key = {}
    for r in ledger:
        check((r["pair"], r["arm"]) not in by_key, "repeated trial")
        by_key[r["pair"], r["arm"]] = r
        check(measure(r) == (bit(r["at42"]), bit(r["delivered_exit42"])), "different grade")
        check(
            (r["claim_tick"] != "NA" and int(r["claim_tick"]) <= 4200) == bool(bit(r["on_time"])),
            "claim time",
        )
    matched = rows(src / "alignment.csv")
    pairs = [(by_key[x["pair"], "B1"], by_key[x["pair"], "H1"]) for x in matched]
    check(
        len({x["pair"] for x in matched}) == 48
        and all(b["legacy_refusal"] == h["legacy_refusal"] for b, h in pairs),
        "pairs",
    )
    result = {}
    for label in ("all", "0", "1"):
        part = [(b, h) for b, h in pairs if label == "all" or b["legacy_refusal"] == label]
        result[label] = {
            k: summary(part, k)
            for k in ("legacy_success", "at42", "delivered_exit42", "delivered_and_timed")
        }
        result[label]["path"] = distances(part)
        for key in ("at42", "delivered_exit42"):
            result[label][key]["both_path"] = distances(
                [(b, h) for b, h in part if b[key] == h[key] == "1"]
            )
    result["deadline"] = verify_frame_limits(src, ledger)
    result["after"] = dict(
        (r["name"], json.loads(r["post_limit_events"]))
        for r in ledger
        if r["post_limit_events"] not in ("NA", "[]")
    )
    result["alignment"] = dict(counts(matched, "same_A"))
    desc = rows(src / "departures_b1.csv")
    result["B1_departures"] = {
        key: dict(
            n=len(q),
            loss_above_5=sum(float(r["falls_to_min_mm"]) > 5 for r in q),
            max_loss_mm=max(float(r["falls_to_min_mm"]) for r in q),
            loss_above_5_and_negative=sum(
                float(r["falls_to_min_mm"]) > 5 and float(r["margin_mm"]) < 0 for r in q
            ),
            alarm=counts(q, "table_alarm")["1"],
        )
        for key, q in (
            ("overlap", [r for r in desc if float(r["at_up_gap_mm"]) < 0]),
            ("apart", [r for r in desc if float(r["at_up_gap_mm"]) >= 0]),
        )
    }
    reports = []
    for b, h in pairs:
        row = dict(pair=b["pair"], legacy_refusal=b["legacy_refusal"])
        for key in ("legacy_success", "at42", "delivered_exit42", "delivered_and_timed"):
            pair = bit(h[key]), bit(b[key])
            row[key] = (
                "?"
                if None in pair
                else (
                    "B1"
                    if pair == (0, 1)
                    else "H1"
                    if pair == (1, 0)
                    else "both"
                    if pair[0]
                    else "neither"
                )
            )
        reports.append(row)
    if write:
        csvfile(src / "pairs.csv", reports)
        save(src / "summary.json", result)
    else:
        check(
            rows(src / "pairs.csv") == reports and data(src / "summary.json") == result,
            "historical summary changed",
        )
    print("Historical G1", result["all"]["at42"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=REPORT / "historical")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    run(args.src, args.write)
