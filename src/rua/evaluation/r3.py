"""Read-only event reconstruction. One outstanding request, Linux CLOCK_MONOTONIC."""

import json
from math import dist

import numpy as np

from rua.evaluation.r1 import angles
from rua.evaluation.r2 import table


def offset(a, b):
    return dict(mm=1000 * dist(a[:3], b[:3]), deg=float(angles(a[3:7], b[3:7])))


def timeline(folder, events):
    result = []

    def add(t, label, x=None):
        result.append(
            dict(
                t=float(t),
                label=label,
                seq=int(x[0]) if x is not None else None,
                pid=int(x[2]) if x is not None else None,
                tid=int(x[87]) if x is not None and x[87] else None,
                cycle=int(x[86]) if x is not None and x[86] else None,
            )
        )

    key = next((t for t, k, v in events if k == "key" and v == "2"), None)
    if key is None:
        return []
    add(key, "request")
    ack = next((t for t, k, v in events if t >= key and k == "mode" and v == "HOLD"), None)
    if ack:
        add(ack, "ack")
    if (folder / "sim2.bin").exists():
        raw = table(folder, "sim2")
        reads = raw[raw[:, 3] == 3]
        uses = raw[(raw[:, 3] == 9) & (raw[:, 4] == 1)]
        if len(uses):
            add(uses[-1, 1], "last WBC", uses[-1])
        cb = raw[(raw[:, 3] == 1) & (raw[:, 4] == 1) & (raw[:, 1] >= key)]
        if len(cb):
            j = np.searchsorted(reads[:, 1], cb[0, 1])
            start = reads[max(0, j - 1), 1]
            stop = reads[min(j + 1, len(reads) - 1), 1]
            for x in raw:
                kind = int(x[3])
                if start <= x[1] <= stop and kind in (3, 6, 7):
                    label = {3: "read", 6: "pre-clear", 7: "cleared"}[kind] + f" {int(x[4])}"
                    if kind == 3 and x[5] == 1:
                        label = "consume"
                elif x[1] >= key and kind in (1, 2, 4, 5, 14, 15) and x[4]:
                    label = {
                        1: "callback",
                        2: "write",
                        4: "dispatch",
                        5: "mode",
                        14: "take",
                        15: "rejected",
                    }[kind]
                else:
                    continue
                add(x[1], label, x)
                result[-1]["cycle"] = (
                    int(x[7])
                    if kind == 14
                    else int(np.searchsorted(reads[:, 1], x[1], side="right"))
                    if kind not in (1, 2, 15)
                    else None
                )
    result.sort(key=lambda x: (x["t"], x["seq"] or 0))
    raw = np.fromfile(folder / "sim.bin", dtype="<f8").reshape(-1, 32)
    for i, r in enumerate(result):
        r["us"] = round((r["t"] - key) * 1e6, 3)
        r["unknown"] = any(
            round(a["t"] * 1e6) == round(r["t"] * 1e6)
            for a in result[max(0, i - 1) : i + 2]
            if a is not r
        )
        k = int(np.searchsorted(raw[:, 0], r["t"]))
        if 0 < k < len(raw):
            r["interval_ms"] = (raw[k, 0] - raw[k - 1, 0]) * 1000
            r["nearest_ms"] = min(abs(raw[k - 1 : k + 1, 0] - r["t"])) * 1000
    return result


def qualified(folder, variant):
    result = json.loads((folder / "metrics.json").read_text())
    a = table(folder, "sim2")
    keys = [json.loads(line) for line in (folder / "ros.jsonl").read_text().splitlines()]
    chain = result["chain"]
    if not result["ready"] or result["status"] != "PASS" or chain["class"] != "PASS":
        raise ValueError("R2 gates")
    if [v for _, k, v in keys if k == "key"] != list("01352") or sum(
        k == "send" for _, k, v in keys
    ):
        raise ValueError("Non-H0")
    codes = a[:, 3]
    if np.any((codes == 15) | (codes == 16)) or list(a[(codes == 3) & (a[:, 4] > 0), 4]) != [
        27,
        28,
        30,
        32,
        29,
    ]:
        raise ValueError("Input conflict or incorrect read sequence")
    for code in (1, 2, 4, 5):
        if sum((codes == code) & (a[:, 4] == 1) & (a[:, 1] >= chain["publish"])) != 1:
            raise ValueError("Duplicate or missing")
    if variant == "fixed":
        for code in (1, 2, 14):
            rows = a[codes == code]
            if (
                list(rows[:, 5]) != list(range(1, 6))
                or not (rows[:, 6] == 1).all()
                or list(rows[:, 4]) != [0, 0, 0, 0, 1]
            ):
                raise ValueError("Ticket mismatch")
        taken = a[codes == 14]
        if not np.array_equal(taken[:, 7], a[(codes == 3) & (a[:, 4] > 0), 86]):
            raise ValueError("Cycle mismatch")
    seq = [chain[k] for k in ("publish", "callback", "injected", "read", "accept", "change", "ack")]
    if (
        not all(x < y for x, y in zip(seq, seq[1:], strict=False))
        or chain["last_apply"] >= chain["change"]
    ):
        raise ValueError("Ordering")
    q = a[codes == 10]
    if not np.array_equal(q[:, 86], np.arange(1, len(q) + 1)) or np.any(
        np.diff(q[q[:, 1] >= chain["change"], 5:7], axis=0)
    ):
        raise ValueError("Gap or late application")
    if (
        result["layers"]["missing_native"]
        or result["v1"]["interventions"]
        or result["exits"] != [0, 0]
    ):
        raise ValueError("Evidence or protection")
    counts = np.searchsorted(a[codes == 3, 1], seq, side="right")
    return dict(
        chain=timeline(folder, keys),
        ms=(1000 * np.diff(seq)).tolist(),
        cycles=np.diff(counts).tolist(),
        control=len(q),
        overflow=False,
        drop=0,
    )
