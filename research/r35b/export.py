"""Read sealed files, re-score raw physics and build the compact review tables."""

import argparse
import csv
import hashlib
import json
import math
import struct
from itertools import combinations
from pathlib import Path

from .judge import compare, score
from .recount import EPISODE

FEED = struct.Struct("<52dQ")
CMD = struct.Struct("<12d")
HERE = Path(__file__).resolve().parent


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def read(p):
    return json.loads(p.read_text())


def stats(label, values):
    x = sorted(i for i in values if i is not None)
    return {
        f"{label}_{k}_ms": round(x[math.ceil(len(x) * p) - 1], 6) if x else None
        for k, p in (("p50", 0.5), ("p95", 0.95), ("max", 1))
    }


def table(path, rows, keys=()):
    fields = list(dict.fromkeys([*keys, *(k for r in rows for k in r)]))
    with path.open("x", newline="") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        for r in rows:
            w.writerow(
                {
                    k: int(v)
                    if isinstance(v, bool)
                    else json.dumps(v, separators=(",", ":"))
                    if isinstance(v, (dict, list))
                    else v
                    for k, v in r.items()
                }
            )


def content(p, kind):
    if kind == "policy":
        return list(CMD.iter_unpack((p / "policy.bin").read_bytes()))
    return [(*r[:3], 0.0, *r[4:52]) for r in FEED.iter_unpack((p / "feed.bin").read_bytes())]


def parity(a, b):
    res = dict(left=a.name, right=b.name, **compare(a, b))
    for kind in ("feed", "policy"):
        lft, rgt = content(a, kind), content(b, kind)
        first, col = None, None
        peak = 0.0
        for i, (x, y) in enumerate(zip(lft, rgt, strict=False)):
            for j, (u, v) in enumerate(zip(x, y, strict=True)):
                if struct.pack("<d", u) != struct.pack("<d", v):
                    if first is None:
                        first, col = i, j
                    peak = max(peak, abs(u - v))
        if first is None and len(lft) != len(rgt):
            first = min(len(lft), len(rgt))
        res.update(
            {
                kind + "_equal": first is None,
                kind + "_first_tick": first,
                kind + "_col": col,
                kind + "_max": peak,
                kind + "_lengths": [len(lft), len(rgt)],
            }
        )
        res["equal"] &= first is None

    def steps(path):
        with (path / "decisions.csv").open() as f:
            return [(r["tick"], r["phase"]) for r in csv.DictReader(f)]

    res["phases_equal"] = steps(a) == steps(b)
    res["equal"] &= res["phases_equal"]
    return res


def process(p, spec):
    hashes = read(p / "hashes.json")
    if any(sha(p / k) != v for k, v in hashes.items()):
        raise ValueError("seal mismatch " + p.name)
    inputs = read(p / "inputs.json")
    if any(v != inputs[k] for k, v in spec.items()):
        raise ValueError("assignment")
    verdict = score(p, (0.425, 0.900))
    data = read(p / "result.json")
    if verdict != data["score"]:
        raise ValueError("independent score mismatch")
    apps = verdict.pop("applications")
    origin = verdict["origin_step"]
    agent = data["agent"]
    rows = list(FEED.iter_unpack((p / "feed.bin").read_bytes()))
    with (p / "decisions.csv").open() as f:
        decisions = list(csv.DictReader(f))
    idx = {int(d["tick"]): (d, x) for d, x in zip(decisions, content(p, "policy"), strict=True)}
    sent = data["sent"]
    rpc = data["xr"].get("requests", [])
    revoked = data["revocation"]
    claimed = agent["claimed_success"]
    claim = agent["done_tick"] if claimed else None
    eligible = bool(verdict["at42"] and claimed and 0 <= claim <= 4200)
    ok = data["receipts_ok"]
    if ok and not data.get("payload_ok"):
        raise ValueError("missing payload match")
    status = data.get("task", {}).get("status")
    if spec["transport"] == "reference":
        status = "unknown"
        if verdict["safe"] and verdict["control_ok"] and not data["exit_code"] and ok:
            status = (
                "verified"
                if eligible
                else "refused"
                if agent["aborted"] and verdict["hold_step"]
                else "failed"
            )
    denied = revoked.get("denied_id")
    trace = data.get("trace", [])
    cancel = next((t for t in trace if t["event"] == "cancel"), {})
    settle = next((t for t in trace if t["event"] == "settled"), {})
    events = []

    def record(tick, event, reason, epoch=None, cid=None, **extra):
        events.append(
            dict(
                run_id=p.name,
                sim_step=origin + 5 * tick,
                tick=tick,
                event=event,
                request_id=cid,
                epoch=epoch,
                phase=idx.get(tick, ({"phase": ""},))[0]["phase"],
                reason=reason,
                evidence_id=hashes["result.json"],
                **extra,
            )
        )

    times = []
    apply = []
    for entry in data["ledger"]:
        cid, tick = entry["request"], entry["tick"]
        info, pkt = idx[tick]
        if int(pkt[1]) != cid or int(pkt[2]) != entry["epoch"]:
            raise ValueError("identity mismatch")
        physical = entry["application"] or {}
        write = sent.get(str(cid), {})
        rx = physical.get("mono_ns")
        if rx and write:
            times.append((rx - write["send_ns"]) * 1e-6)
        if physical.get("apply_delay_ms") is not None:
            apply.append(physical["apply_delay_ms"])
        tx = next((r for r in rpc if r["cid"] == cid), {})
        payload = hashlib.sha256(CMD.pack(*pkt)).hexdigest()
        if tx and tx["payload_sha256"] != payload:
            raise ValueError("host payload")
        record(
            tick,
            "command",
            entry["op"],
            entry["epoch"],
            cid,
            op=int(pkt[0]),
            owner=entry["owner"],
            digest=payload,
            received=entry["received"],
            state=entry["state"],
            request_ns=int(info["decision_ns"]),
            rpc_id=tx.get("request_id"),
            rpc_ms=tx.get("latency_ms"),
            rpc_terminal=tx.get("terminal"),
            err_code=tx.get("err_code"),
            dispatch_ns=write.get("send_ns"),
            latest_tick=write.get("latest_tick"),
            received_ns=rx,
            received_step=physical.get("step"),
            applied_step=physical.get("apply_step"),
            level=physical.get("level"),
            basis=physical.get("evidence"),
        )
    for tick, phase in agent["trace"]:
        record(tick, "phase", phase)
    if claimed:
        record(claim, "claim", status)
    if revoked:
        missing = [
            i
            for i in revoked["prior_ids"]
            if not any(a["id"] == i and a["mono_ns"] <= revoked["fence_ns"] for a in apps)
        ]
        for t in trace:
            record(t["tick"], t["event"], "revoke", t["epoch"], detail=t)
        record(
            cancel["tick"],
            "old_worker",
            revoked.get("denial"),
            cancel["epoch"],
            denied,
            prior_ids=revoked["prior_ids"],
            in_flight_at_fence=missing,
            last_possible=revoked["last_possible"],
            old_owner=revoked["old_owner"],
            new_owner=revoked.get("new_owner"),
            denial_rpc=next((r for r in rpc if r["cid"] == denied), None),
        )
    events.sort(key=lambda e: e["tick"])
    feed = [r for r in rows if not r[29]]
    row = dict(
        **spec,
        **verdict,
        case_key=spec["family"] + "_0",
        route="B",
        condition="revoke" if spec["revoke"] else "delivery" if spec["family"] != "F8" else "floor",
        policy="H1+G1",
        seed=0,
        claimed=claimed,
        claim_tick=claim,
        verified_claim42=bool(status == "verified" and eligible),
        evidence_sha256=sha(p / "hashes.json"),
        execution_sha=inputs["sha"],
        status=status,
        receipts_ok=ok,
        payload_ok=data.get("payload_ok"),
        requests=len(data["ledger"]),
        matched=sum(e["received"] for e in data["ledger"]),
        denial=revoked.get("denial"),
        denied_writes=sum(a["id"] == denied for a in apps) + int(str(denied) in sent),
        revoke_tick=cancel.get("tick"),
        stand_ok=bool(
            settle
            and settle["steps"] >= 55
            and settle["feet"] == 15
            and not settle["busy"]
            and settle["speed"] < 0.035
            and abs(settle["yaw_rate"]) < 0.08
        ),
        floor_seen=any(int(r[37]) & 2 and int(r[0]) in idx for r in feed),
        abort_reason=agent["abort_reason"],
        guard_steps=settle.get("steps"),
        rpc_count=len(rpc),
        physical_gap=int(feed[-1][0]) + 1 - len(feed) if feed else None,
        decision_skips=len(rows) - len(decisions),
        feed_frames=len(rows),
        decision_frames=len(decisions),
        stale=sum(r[1] - r[2] > 0.025 for r in feed),
        rpc_errors=sum(bool(q["err_code"]) for q in rpc),
        inferred=sum(a["level"] == "inferred" for a in apps),
        drive=sum(a["level"] == "drive" for a in apps),
        unresolved=sum(a["level"] == "unknown" for a in apps)
        + sum(not e["received"] for e in data["ledger"]),
        exit_code=data["exit_code"],
        **stats("rpc", [q.get("latency_ms") for q in rpc if q.get("sent")]),
        **stats("send_rx", times),
        **stats("rx_apply_sim", apply),
        **stats("feed_wall", [(r[52] - r[3]) * 1e-6 for r in feed]),
    )
    return row, events


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=Path)
    ap.add_argument("destination", type=Path)
    args = ap.parse_args()
    out = args.destination
    out.mkdir()
    rows, log, pairs = [], [], []
    matrix = read(HERE / "matrix.json")
    for spec in matrix:
        p = args.root / spec["run_id"]
        if not p.exists():
            continue
        row, events = process(p, spec)
        rows.append(row)
        log.extend(events)
    for family in ("F1", "F2", "F8"):
        for x, y in combinations(
            [r["run_id"] for r in rows if r["run_id"].startswith("sync_" + family + "_")], 2
        ):
            pairs.append(parity(args.root / x, args.root / y))
    table(out / "episodes.csv", rows, EPISODE.split())
    table(out / "parity.csv", pairs)
    with (out / "events.jsonl").open("x") as f:
        for e in log:
            f.write(json.dumps(e, separators=(",", ":"), allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
