"""Score a shared stop before B. No assumption of a delivered or settled tail."""

import json
import struct

import numpy as np
from branches import o, obj

from rua.evaluation.r2 import hold_chain, table


def score():
    slot = o / "A1"
    (d,) = (slot / "runs").iterdir()

    def lines(p):
        return [json.loads(x) for x in (d / (p + ".jsonl")).read_text().splitlines()]

    e = lines("ros")
    rows = lines("supervision")
    a = lines("early")
    c = hold_chain(d, sorted(e + obj(d / "emergency.json"), key=lambda x: x[0]))
    phases = {v: t for t, k, v in e if k == "phase"}
    assert "abort" in phases and "B_hold" not in phases
    m = next(t for t, k, v in e if k == "mode" and v == "OCS2")
    i = next(i for i, x in enumerate(rows) if x["event"] == "TRIP")
    last, trip = rows[i - 1 : i + 1]
    assert last["ages"]["ac"] > 100_000_000 and last["ages"]["odom"] < 100_000_000
    prev = next(x for x in reversed(rows[:i]) if x.get("key") == "ac")
    after = next(x for x in rows[i:] if x.get("key") == "ac")
    assert trip["due"] == prev["source"] + 100000001
    n, bad, pending = struct.unpack("<QQQ", (d / "hand.map").open("rb").read(24))
    h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(n + 1, 224))[1:]
    assert n == c["cycles"] and not bad and not pending
    raw = table(d, "sim2")
    app = raw[(raw[:, 3] == 9) & (raw[:, 4] == 1), 1]
    hold = next(x["ns"] * 1e-9 for x in a if x.get("value") == "HOLD")
    gate = (
        c["class"] == "PASS"
        and c["callbacks"] == 1
        and c["publish"]
        <= c["callback"]
        <= c["read"]
        <= c["accept"]
        <= c["change"]
        <= hold
        <= c["ack"]
        and not (app > c["change"]).any()
    )
    assert gate and (o / "STOP").exists()
    r = obj(d / "final22.json")
    watch = lines("cursor")
    assert not r["clock"] and not obj(o / "leases/A1/close.json")["fault"]
    assert all(
        x["ok"] and x["no_step"]
        for x in map(json.loads, (o / "host.jsonl").read_text().splitlines())
    )
    key = [v for t, k, v in e + obj(d / "emergency.json") if k == "key"]
    assert key == ["0", "1", "3", "4", "2"]
    run = obj(slot / "admission.json")
    assert run["run_id"] == d.name and run["slot"] == "D0"
    lag = dict(
        source_commit_ms=(prev["ns"] - prev["source"]) * 1e-6,
        transport_ms=(prev["received"] - prev["dds"]) * 1e-6,
        commit_to_watch_ms=(last["ns"] - prev["ns"]) * 1e-6,
        after_deadline_ms=(trip["ns"] - trip["due"]) * 1e-6,
        next_commit_ms=(after["ns"] - trip["ns"]) * 1e-6,
        source_to_next_ms=(after["source"] - prev["source"]) * 1e-6,
        receipt_before_trip_ms=(last["real_ages"]["ac"] + prev["header"] - after["received"])
        * 1e-6,
        take_after_watch_ms=(after["take"] - last["ns"]) * 1e-6,
    )
    return dict(
        tag="A1",
        run=d.name,
        revision=run["revision"],
        keys=key,
        mode=m,
        phases=phases,
        current_feedback=r,
        clock_ok=True,
        guard=False,
        completed=False,
        qualified=False,
        steady=None,
        trip=trip,
        pretrip=prev,
        watch=last,
        next_received=after,
        lag=lag,
        chain=c,
        chain_ok=gate,
        task_writes=0,
        physical_rows=n,
        after_ack_rows=int((h[:, 0] >= c["ack"]).sum()),
        after_ack_ms=float((h[-1, 0] - c["ack"]) * 1e3),
        watched_through=watch[-1]["head"],
        supervised_after_ack_ms=float((watch[-1]["source"] - c["ack"]) * 1e3),
        tail_end=float(h[-1, 0]),
        trip_after_mode_ms=trip["ns"] * 1e-6 - m * 1000,
        between_publish_change=int(((app >= c["publish"]) & (app < c["change"])).sum()),
        clean=obj(o / "A1_after.json"),
    )


if __name__ == "__main__":
    record = score()
    (o / "A1/score.json").write_text(json.dumps(record, indent=2, allow_nan=False))
    print(record["lag"])
