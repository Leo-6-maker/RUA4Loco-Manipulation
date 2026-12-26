"""Within-prefix timelines, resource and safety accounting. Missing trials remain in the denominator."""

import csv
import itertools

import numpy as np
from criteria31 import totals
from paired import encode, lines, load
from trials import o, obj


def first(a, b, start):
    n = min(len(a), len(b))
    v = np.flatnonzero((a[:n] != b[:n]).any(axis=1))
    if len(v):
        return int(v[0] - start)
    return None if len(a) == len(b) else n - start


def divergence(study, arms):
    arrays = {k: load(o / study / v["id"]) for k, v in arms.items() if v["known"]}
    diff = []
    for left, r in itertools.combinations(sorted(arrays), 2):
        a, u = arrays[left]
        b, v = arrays[r]
        k = arms[left]["k"]
        assert k == arms[r]["k"]
        pre = int(
            min(arms[left]["b"] - (1900 if arms[left]["wait"] >= 3.90 else 0), arms[left]["b"]) + k
        )
        x0, y0 = a[pre, :], b[pre, :]
        sa = [(i["issue"], i["command"]) for i in arms[left]["paths"]]
        sb = [(i["issue"], i["command"]) for i in arms[r]["paths"]]
        call = next(
            (
                min(x[0], y[0])
                for x, y in itertools.zip_longest(sa, sb, fillvalue=(10**7, []))
                if x != y
            ),
            None,
        )
        decisions = [
            [(e["tick"], e["action"]) for e in arms[q]["decisions"] if e["event"] == "decide"]
            for q in (left, r)
        ]
        decision = next(
            (
                min(x[0], y[0]) * 5
                for x, y in itertools.zip_longest(*decisions, fillvalue=(10**7, None))
                if x != y
            ),
            None,
        )

        def commands(key, study=study, arms=arms):
            w = o / study / arms[key]["id"] / "wire.jsonl"
            return [row["tx"][:-1] for row in lines(w) if row["tx"][0] == 1]

        offered = next(
            (
                min(x[3], y[3]) * 5 - 25
                for x, y in itertools.zip_longest(
                    commands(left), commands(r), fillvalue=[0, 0, 0, 10**7]
                )
                if x != y
            ),
            None,
        )
        if offered is not None and offered >= 0:
            decision = offered if decision is None else min(decision, offered)
        same = np.array_equal(a[:pre, :], b[:pre, :]) and np.array_equal(
            u[u[:, 0] < pre, 4:], v[v[:, 0] < pre, 4:]
        )
        drive = first(u[:, 5:17], v[:, 5:17], 0)
        physical = first(a[:, 6:59], b[:, 6:59], k)
        act = first(a[:, 59:79], b[:, 59:79], k)
        tip = first(a[:, 91:94], b[:, 91:94], k)
        target = first(u[:, 27:34], v[:, 27:34], 0)

        def delta(i, k=k):
            return int(i * 5 // 2 - k) if i is not None else None

        diff.append(
            dict(
                study=study,
                id=arms[left]["id"].split("_")[0],
                left=left,
                right=r,
                prefix=bool(same),
                pre=pre - k,
                tip_mm=float(np.linalg.norm(x0[91:94] - y0[91:94]) * 1000),
                q_max=float(max(abs(x0[6:33] - y0[6:33]))),
                decision=decision,
                action=call,
                solver_target=delta(target),
                drive=delta(drive),
                ctrl=act,
                state=physical,
                tcp=tip,
            )
        )
    return diff


def write(name, rows):
    with (o / name).open("w") as f:
        w = csv.DictWriter(
            f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), extrasaction="ignore"
        )
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    k: encode(v).replace("\n", "") if type(v) in (dict, list) else v
                    for k, v in r.items()
                }
            )


def summarize(study, rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["id"].split("_")[0], {})[row["arm"]] = row
    pairs = list(groups.values())
    recover = [
        p
        for p in pairs
        if "S" in p
        and p["S"]["known"]
        and p["S"]["handoff"] > 0.5
        and any(z.get("eligible") and z.get("recovery") for z in p.values())
    ]
    data = {}
    for key in sorted(pairs[0]):
        assigned = [r[key] for r in pairs if key in r]
        a = [r for r in assigned if r["known"]]
        if not a:
            continue
        cost = [t for r in a for t in r["decision_us"]]
        data[key] = dict(
            n=len(assigned),
            known=len(a),
            **{
                k: sum(r[k] for r in a)
                for k in [
                    "clean",
                    "wrong",
                    "wrong_request",
                    "miss",
                    "strict",
                    "stale",
                    "false",
                    "receipt",
                    "recovery",
                    "requested",
                    "gaps",
                    "offers",
                    "shift_change",
                ]
            },
            calls=sum(len(r["ids"]) for r in a),
            used=sum(3 in r["ids"] for r in a),
            travel=sum(r["travel"] for r in a),
            extra=sum(x["mm"] for r in a for x in r["paths"] if x["id"] == 2),
            opp=len(recover),
            saved=sum(p.get(key, {}).get("clean", False) for p in recover),
            us=np.percentile(cost, [50, 95, 100]) if cost else [],
            wall=np.median([r["wall_s"] for r in a]),
            handoff=np.median([r["handoff"] for r in a]),
            release=np.percentile([r["release_mm"] for r in a], [0, 50, 100]),
            phase_misses=sum(1 for r in a if r["handoff"] > 0.5),
            outside=sum(r["reason"] == "outside" for r in a),
        )
    comparisons = {
        k: totals(pairs, *k)
        for k in ["RK", "RF", "VF", "RV", "RX", "RT", "KT"]
        if set(k) <= set(pairs[0])
    }
    return dict(arms=data, comparisons=comparisons), [
        r for p in pairs for r in divergence(study, p)
    ]


def main(names):
    result = {}
    div = []
    ledger = []
    for name in names:
        rows = obj(o / (name + ".scores"))
        ledger += rows
        summary, forks = summarize(name, rows)
        result[name] = summary
        div += forks
        print(
            name,
            [(k, r["clean"], r["known"], r["n"]) for k, r in summary["arms"].items()],
            "mismatch",
            sum(not r["prefix"] for r in forks),
        )
    write("Ledger.csv", ledger)
    write("Divergence.csv", div)
    (o / "results.json").write_text(encode(result))
    (o / "interruptions.json").write_text(encode([r for r in ledger if not r["known"]]))


if __name__ == "__main__":
    import sys

    main(sys.argv[1:])
