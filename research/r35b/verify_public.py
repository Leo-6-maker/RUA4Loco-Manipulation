"""Portable independent checks of the compact R35-B published tables.

Usage: python3 -I -B research/r35b/verify_public.py [reports/r35b]
No binary trace or testbed dependency. Does not attest original file possession.
"""

import csv
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def require(condition, label):
    if not condition:
        raise ValueError(label)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def records(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def keyed(path):
    rows = records(path)
    by = {r["run_id"]: r for r in rows}
    require(len(rows) == len(by), f"duplicate run in {path}")
    return by


def close(x, y):
    return math.isclose(float(x), float(y), rel_tol=1e-12, abs_tol=1e-9)


def stats(row, key, samples):
    a = sorted(samples)
    for q, prob in (("p50", 0.5), ("p95", 0.95), ("max", 1)):
        val = row[f"{key}_{q}_ms"]
        target = round(a[math.ceil(len(a) * prob) - 1], 6) if a else None
        require(
            (val == "" and target is None) or (val and target is not None and close(val, target)),
            row["run_id"] + " " + key + " " + q,
        )


def verify(out):
    manifest = json.loads((out / "manifest.json").read_text())
    for p, h in manifest["sha256"].items():
        require(digest(Path(p)) == h, p)
    for p, h in manifest["summaries"].items():
        require(digest(out / p) == h, p)
    episodes = keyed(out / "episodes.csv")
    hashes = keyed(out / "evidence.csv")
    raw = keyed(out / "raw_audit.csv")
    require(
        episodes.keys() == hashes.keys() == raw.keys() == manifest["execution_sha"].keys(),
        "different inventories",
    )
    windows = defaultdict(list)
    commands = defaultdict(list)
    denied = defaultdict(list)
    for w in records(out / "windows.csv"):
        require(w["run_id"] in episodes, "orphaned window")
        windows[w["run_id"]].append(w)
    with (out / "events.jsonl").open() as f:
        for line in f:
            e = json.loads(line)
            rid = e["run_id"]
            require(e["evidence_id"] == hashes[rid]["result.json"], rid + " receipt source")
            if e["event"] == "command":
                commands[rid].append(e)
            if e["event"] == "old_worker":
                denied[rid].append(e)
    for rid, r in episodes.items():
        require(r["evidence_sha256"] == hashes[rid]["seal_sha256"], rid + " original seal")
        require(r["execution_sha"] == manifest["execution_sha"][rid], rid + " execution")
        require(close(raw[rid]["task_path_m"], r["task_path_m"]), rid + " path")
        tail = windows[rid]
        n = min(100, max(0, int(r["post_frames"]) - 20900))
        begin = int(r["origin_step"]) + 20900
        require([int(w["step"]) for w in tail] == list(range(begin, begin + n)), rid + " cutoff")
        if n == 100:
            for name, field in (("max_speed_mm_s", "speed_mm_s"), ("max_xy_mm", "xy_mm")):
                require(close(r[name], max(float(w[field]) for w in tail)), rid + " " + field)
            require(
                all(int(w["support"]) & 4 for w in tail) == bool(int(r["supported"])),
                rid + " support",
            )
            require(all(int(w["pads"]) == 0 for w in tail) == bool(int(r["unheld"])), rid + " pads")
            require(
                close(
                    1000 * float(r["min_tcp_object_m"]), min(float(w["tcp_gap_mm"]) for w in tail)
                ),
                rid + " TCP",
            )
        else:
            require(r["at42"] == "", rid + " no complete window")
        calls = commands[rid]
        require(len(calls) == int(r["requests"]), rid + " request count")
        require(len(denied[rid]) == int(r["revoke"]), rid + " revocations")
        for d in denied[rid]:
            proof = d["denial_rpc"]
            require(
                d["new_owner"] != d["old_owner"] == proof["owner"]
                and not proof["sent"]
                and not proof["attempted"]
                and proof["err_code"] == "PERMISSION_DENIED",
                rid + " denial",
            )
            require(
                all(
                    c["request_id"] != d["request_id"]
                    and c["owner"] == (d["old_owner"] if c["tick"] < d["tick"] else d["new_owner"])
                    for c in calls
                ),
                rid + " fence",
            )
        for c in calls:
            require(c["sim_step"] == int(r["origin_step"]) + 5 * c["tick"], rid + " clock")
            if c["received"]:
                require(
                    c["request_ns"] <= c["dispatch_ns"] <= c["received_ns"]
                    and c["received_step"] >= c["sim_step"],
                    rid + " causal order",
                )
            if c["applied_step"] is not None:
                require(c["received_step"] <= c["applied_step"], rid + " application")
            if c["state"] == "sent" and r["transport"] == "xr":
                require(
                    c["rpc_terminal"] == "succeeded"
                    and not c["err_code"]
                    and c["rpc_id"].endswith("-" + str(c["request_id"])),
                    rid + " XR terminal",
                )
        for name in ("drive", "inferred"):
            require(
                sum(c["level"] == name for c in calls) == int(r[name]), rid + " control evidence"
            )
        stats(r, "rpc", [c["rpc_ms"] for c in calls if c["rpc_ms"] is not None])
        stats(
            r,
            "send_rx",
            [(c["received_ns"] - c["dispatch_ns"]) * 1e-6 for c in calls if c["received"]],
        )
        stats(
            r,
            "rx_apply_sim",
            [
                (c["applied_step"] - c["received_step"]) * 2
                for c in calls
                if c["applied_step"] is not None
            ],
        )
    # The main ledger credits accepted applications. Cross-check rejected
    # arm proposals as explicit plant events rather than assuming lost ACKs.
    arm = {(rid, c["request_id"]): c for rid in episodes for c in commands[rid] if c["op"] == 1}
    for record in records(out / "arm_receipts.csv"):
        rid = record["run_id"]
        c = arm.pop((rid, int(record["cid"])))
        require(
            int(record["proposal_tick"]) == c["tick"]
            and int(record["latest_tick"]) == c["latest_tick"],
            rid + " decision/dispatch",
        )
        require(
            c["tick"] <= c["latest_tick"] <= int(record["receive_tick"]), rid + " receive order"
        )
        require(
            int(record["receive_step"])
            == int(episodes[rid]["origin_step"]) + 5 * int(record["receive_tick"]),
            rid + " plant step",
        )
        require(
            record["result"] in ("submit", "busy")
            and (record["result"] == "submit") == c["received"],
            rid + " arm receipt",
        )
        require(
            int(record["posthoc_would_veto"]) == int(record["busy_before_send"]), rid + " veto flag"
        )
    require(not arm, "missing arm records")
    for pair in records(out / "parity.csv"):
        a, b = pair["left"], pair["right"]
        if pair["equal"] == "1":
            require(raw[a]["physical_sha256"] == raw[b]["physical_sha256"], "state hashes")
            require(
                [x["digest"] for x in commands[a]] == [x["digest"] for x in commands[b]],
                "ordered payload digests",
            )
    print(
        len(episodes),
        "episodes,",
        sum(map(len, windows.values())),
        "samples,",
        sum(map(len, commands.values())),
        "requests,",
        sum(map(len, denied.values())),
        "denials cross-checked",
    )


if __name__ == "__main__":
    verify(Path(sys.argv[1] if len(sys.argv) > 1 else "reports/r35b"))
