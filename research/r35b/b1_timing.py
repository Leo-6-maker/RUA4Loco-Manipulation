"""Read-only G2 chronology. No policy, live gate, launcher, SDK or plant import."""

import argparse
import csv
import hashlib
import json
import math
import struct
from collections import Counter
from pathlib import Path
from statistics import median

REPORT = Path(__file__).resolve().parents[2] / "reports/r35b"
PUBLIC = REPORT / "b1/timing"
EVIDENCE = "a24027293055eba1d9b615ee7661ff42fe260bc3c77f3d7bfbdc476a1439650c"
BASE = "3e1ef948f1b02eaeb658642f348551ee163fccc4"
FEED = struct.Struct("<52dQ")
POLICY = struct.Struct("<12d")
COUNTS = {"direct": 88, "xr": 92}
CLOCKS = (
    "proposal_capture_ms",
    "latest_capture_ms",
    "proposal_latest_sim_ms",
    "proposal_wall_ms",
    "latest_wall_ms",
    "latest_wire_ms",
    "decision_ms",
    "decision_send_ms",
    "decision_pending_ms",
    "pending_send_ms",
    "pending_rpc_ms",
    "rpc_ms",
    "rpc_to_dispatch_ms",
    "dispatch_write_ms",
    "socket_ms",
    "send_rx_ms",
    "end_rx_ms",
    "rx_feed_event_ms",
    "latest_rx_sim_ms",
    "rx_apply_sim_ms",
)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    with path.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def write(path, rows):
    with path.open("x", newline="", encoding="utf-8") as file:
        w = csv.DictWriter(file, rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def pins():
    evidence = REPORT / "evidence.csv"
    require(digest(evidence) == EVIDENCE, "untrusted G2 commitments")
    return {r["run_id"]: r for r in read(evidence)}


def observed_after(feed, tick):
    """Only materialize subsequent observed samples for offline analysis."""
    first = feed[tick + 1]
    idle = next((t for t in range(tick + 1, len(feed)) if not feed[t][7]), None)
    require(idle is not None, "incomplete idle evidence")
    return dict(
        next_active=int(first[6]),
        next_busy=int(first[7]),
        idle_tick=idle,
        idle_active=int(feed[idle][6]),
    )


def ms(end, start):
    return (end - start) / 1e6


def collect(path, pin):
    for name in (
        "result.json",
        "feed.bin",
        "events.csv",
        "decisions.csv",
        "policy.bin",
        "inputs.json",
        "hashes.json",
    ):
        require(
            digest(path / name) == pin.get(name, pin["seal_sha256"]), f"{path.name}/{name} seal"
        )
    data = json.loads((path / "result.json").read_text())
    spec = json.loads((path / "inputs.json").read_text())
    require(data["run_id"] == spec["run_id"] == path.name, "run binding")
    feed = list(FEED.iter_unpack((path / "feed.bin").read_bytes()))
    require(
        all(f[0] == i and f[3] <= f[-1] and f[1] >= f[2] for i, f in enumerate(feed)),
        "feed gap or clock",
    )
    receipts = data["ledger"]
    rpcs = {r["cid"]: r for r in data["xr"].get("requests", []) if r["sent"]}
    issued = [
        (row, p)
        for row, p in zip(
            read(path / "decisions.csv"),
            POLICY.iter_unpack((path / "policy.bin").read_bytes()),
            strict=True,
        )
        if p[0]
    ]
    for (decision, packet), led, ev, app in zip(
        issued, receipts, read(path / "events.csv"), data["score"]["applications"], strict=True
    ):
        cid = int(packet[1])
        tick = int(decision["tick"])
        op = int(packet[0])
        require(
            cid == led["request"] == int(ev["id"]) == app["id"] and tick == led["tick"], "identity"
        )
        require(
            not packet[8]
            and hashlib.sha256(json.dumps(list(packet)).encode()).hexdigest() == led["digest"],
            "proposal digest",
        )
        require(
            ev["event"] == app["event"]
            and int(ev["step"]) == app["step"]
            and int(ev["mono_ns"]) == app["mono_ns"],
            "plant event",
        )
        w = data["sent"][str(cid)]
        latest = w["latest_tick"]
        rx = int(ev["tick"])
        first, last = feed[tick], feed[latest]
        send, end = w["send_ns"], w["end_ns"]
        ns = int(decision["decision_ns"])
        require(
            tick <= latest <= rx
            and first[-1] == int(decision["arrival_ns"]) <= ns <= send <= end
            and last[-1] <= send <= app["mono_ns"],
            "noncausal clock",
        )
        require(
            first[5] == last[5] == packet[2] == led["epoch"] and led["state"] == "sent",
            "epoch or send",
        )
        rpc = rpcs.get(cid)
        require((rpc is not None) == (spec["transport"] == "xr"), "RPC coverage")
        if rpc:
            require(
                rpc["owner"] == led["owner"]
                and rpc["epoch"] == packet[2]
                and rpc["payload_sha256"] == hashlib.sha256(POLICY.pack(*packet)).hexdigest()
                and ns <= rpc["start_ns"] <= rpc["dispatch_ns"] <= send <= end <= rpc["end_ns"],
                "RPC attribution",
            )
        applied = app["apply_step"]
        require((applied is None) == (ev["event"] == "busy"), "unexpected outcome")
        yield dict(
            run_id=path.name,
            transport=spec["transport"],
            delay_ms=spec["delay_ms"],
            cid=cid,
            op=op,
            epoch=int(packet[2]),
            digest=led["digest"],
            proposal_tick=tick,
            proposal_active=int(first[6]),
            proposal_busy=int(first[7]),
            latest_tick=latest,
            latest_active=int(last[6]),
            latest_busy=int(last[7]),
            receive_tick=rx,
            rx_feed_active=int(feed[rx][6]),
            rx_feed_busy=int(feed[rx][7]),
            receive_step=app["step"],
            result=ev["event"],
            apply_step=applied,
            level=app["level"],
            **(
                observed_after(feed, rx)
                if op == 1
                else dict.fromkeys(("next_active", "next_busy", "idle_tick", "idle_active"))
            ),
            proposal_capture_ms=round((first[1] - first[2]) * 1000, 6),
            latest_capture_ms=round((last[1] - last[2]) * 1000, 6),
            proposal_latest_sim_ms=round((last[1] - first[1]) * 1000, 6),
            proposal_wall_ms=ms(send, first[-1]),
            latest_wall_ms=ms(send, last[-1]),
            latest_wire_ms=ms(last[-1], int(last[3])),
            decision_ms=ms(ns, first[-1]),
            decision_send_ms=ms(send, ns),
            decision_pending_ms=ms(led["pending_ns"], ns) if "pending_ns" in led else None,
            pending_send_ms=ms(send, led["pending_ns"]) if "pending_ns" in led else None,
            pending_rpc_ms=ms(rpc["start_ns"], led["pending_ns"]) if rpc else None,
            rpc_ms=rpc["latency_ms"] if rpc else None,
            rpc_to_dispatch_ms=ms(rpc["dispatch_ns"], rpc["start_ns"]) if rpc else None,
            dispatch_write_ms=ms(send, rpc["dispatch_ns"]) if rpc else None,
            socket_ms=ms(end, send),
            send_rx_ms=ms(app["mono_ns"], send),
            end_rx_ms=ms(app["mono_ns"], end),
            rx_feed_event_ms=ms(app["mono_ns"], int(feed[rx][3])),
            latest_rx_sim_ms=10 * (rx - latest),
            rx_apply_sim_ms=2 * (applied - app["step"]) if applied is not None else None,
        )


def delayed(r):
    return int(r["delay_ms"]) == 40 and int(r["op"]) in (1, 3, 5)


def timing(rows):
    out = []
    for route, count in COUNTS.items():
        group = [r for r in rows if delayed(r) and r["transport"] == route]
        require(len(group) == count, "missing +40 motion/grip")
        for key in CLOCKS:
            values = sorted(float(r[key]) for r in group if r[key] not in (None, ""))
            if values:
                out.append(
                    dict(
                        transport=route,
                        metric=key,
                        n=len(values),
                        minimum=min(values),
                        median=round(median(values), 7),
                        p95=values[math.ceil(0.95 * len(values)) - 1],
                        maximum=max(values),
                    )
                )
    return out


def timeline(rows):
    result = []
    for i, r in enumerate(rows):
        if r["result"] != "busy":
            continue
        before, after = rows[i - 1], rows[i + 1]
        require(
            before["run_id"] == r["run_id"] == after["run_id"]
            and before["result"] == after["result"] == "submit"
            and r["proposal_tick"] == before["receive_tick"]
            and r["latest_active"] == before["cid"]
            and r["idle_tick"] == before["idle_tick"]
            and int(after["proposal_tick"]) >= int(r["idle_tick"]),
            "adjacent busy chronology",
        )
        for role, item in (("prior", before), ("refused", r), ("next", after)):
            result.append({"branch_cid": r["cid"], "role": role, **item})
    return result


def check(rows):
    require(
        len(rows) == 1132 and len({(r["run_id"], r["cid"]) for r in rows}) == 1132,
        "command population",
    )
    require({r["run_id"] for r in rows} == set(pins()), "run population")
    arm = [r for r in rows if int(r["op"]) == 1]
    require(Counter(r["result"] for r in arm) == {"submit": 266, "busy": 4}, "arm denominator")
    for r in arm:
        busy = r["result"] == "busy"
        require(
            int(r["proposal_busy"]) == 0
            and int(r["latest_busy"]) == busy
            and int(r["rx_feed_busy"]) == busy
            and int(r["next_busy"]) == 1
            and int(r["next_active"]) == int(r["latest_active"] if busy else r["cid"])
            and ((r["apply_step"] in ("", None)) == busy)
            and int(r["receive_tick"]) < int(r["idle_tick"]),
            "arm selection",
        )
    require(len(timeline(rows)) == 12, "busy subject")
    times = [float(r["proposal_latest_sim_ms"]) for r in rows if delayed(r)]
    require(len(times) == 180 and min(times) == 40 and max(times) == 110, "delayed population")
    return dict(
        commands=len(rows),
        arms=len(arm),
        admitted=266,
        busy=4,
        delayed=len(times),
        public_arm=sum(r["transport"] != "reference" for r in arm),
        public_commands=sum(r["transport"] != "reference" for r in rows),
        write_receive_overlap=sum(float(r["end_rx_ms"]) < 0 for r in rows),
    )


def export(src, out):
    rows = [row for name, pin in pins().items() for row in collect(src / name, pin)]
    summary = check(rows)
    out.mkdir(parents=True, exist_ok=False)
    write(out / "all_commands.csv", rows)
    write(out / "busy_timeline.csv", timeline(rows))
    write(out / "delays.csv", timing(rows))
    meta = dict(
        version="B1.2-v1",
        source_commit=BASE,
        evidence_sha256=EVIDENCE,
        summary=summary,
        files={p.name: digest(p) for p in sorted(out.glob("*.csv"))},
    )
    (out / "manifest.json").write_text(json.dumps(meta, indent=2) + "\n")


def verify(folder):
    require(
        digest(folder / "manifest.json")
        == "96ec847cf2656a81de98bc6169478185044397663c9a0565385344fca2bbd3d0",
        "G2 timing commitment",
    )
    meta = json.loads((folder / "manifest.json").read_text())
    require(meta["source_commit"] == BASE and meta["evidence_sha256"] == EVIDENCE, "commitment")
    for name in ("all_commands.csv", "busy_timeline.csv", "delays.csv"):
        require(meta["files"][name] == digest(folder / name), name)
    rows = read(folder / "all_commands.csv")
    require(
        check(rows) == meta["summary"] and timeline(rows) == read(folder / "busy_timeline.csv"),
        "published summary",
    )
    require(
        [{k: str(v) for k, v in r.items()} for r in timing(rows)] == read(folder / "delays.csv"),
        "delay distribution",
    )
    return meta["summary"]


if __name__ == "__main__":
    arg = argparse.ArgumentParser()
    arg.add_argument("--export", nargs=2, metavar=("SEALED_V2", "NEW_DIRECTORY"), type=Path)
    args = arg.parse_args()
    if args.export:
        export(*args.export)
    print(json.dumps(verify(args.export[1] if args.export else PUBLIC)))
