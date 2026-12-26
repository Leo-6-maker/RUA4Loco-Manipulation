"""Paired replay. Only independent JSON copies cross the isolated worker boundary."""

import json

from r4_custody import R2, need, read, sha
from r4_replay import replay

from rua.evaluation.record import write_json
from rua.evaluation.rr import evaluate


def positive(d):
    # An unrelated, real nonzero request and its own measurements. Never pair it with an M0.
    (run,) = R2.glob("*6b2e5597")
    need(sha(run / "ros.jsonl") == read(run / "hashes.json")["ros.jsonl"], "guard input")
    events = [json.loads(line) for line in (run / "ros.jsonl").read_text().splitlines()]
    send, req = next((t, v) for t, k, v in events if k == "send")
    need(req["ee"]["waypoints"][-1]["position"][2] > 0, "expected Z+")
    t, w = next((t, v) for t, k, v in events if k == "target_window" and t > send)
    tick = {
        k: next(v for wall, name, v in events if name == k and v[0] == w[0][0])
        for k in ("ee", "obs")
    }
    initial = {
        k: next(v for wall, name, v in reversed(events) if name == k and wall < send)
        for k in ("ee", "obs")
    }
    r = next(
        v[1][-1] for wall, name, v in reversed(events) if name == "policy_window" and wall < send
    )
    data = dict(
        r=r,
        initial=initial,
        send=send,
        last_marker=next(
            wall for wall, name, v in reversed(events) if name == "target_window" and wall < send
        ),
        request=req,
        ticks=[dict(**tick, receipt=t)],
        declared_rr=True,
    )
    a = replay(data, "M0")
    b = replay(data, "guard")
    write_json(d / "positive.json", dict(run=run.name, input=data, stock=a, guard=b, original=w))
    need(
        a == b
        and a["binds"][0]["source"] == "M"
        and [b["windows"][0][k] for k in ("t", "p")] == w
        and b["windows"][0]["p"][0] != b["windows"][0]["p"][-1],
        "nonzero regression",
    )


def paired(d, x, c):
    names = c["arms"]
    outputs = {}
    scores = {}
    for arm in names:
        y = replay(x, arm)
        outputs[arm] = y
        write_json(d / (arm + ".json"), y)
        scores[arm] = evaluate(x, outputs["N"], y, arm, c)
        write_json(d / (arm + ".score.json"), scores[arm])
    a, b = outputs["RR-stock"], outputs["RR-keep"]
    for k in ("request", "states", "logs", "interpolation", "python", "modules"):
        need(a[k] == b[k], k)
    for k in ("base", "t", "before", "waypoints", "path_start", "right"):
        need(a["binds"][0][k] == b["binds"][0][k], k)
    for i, (w, z) in enumerate(zip(a["windows"], b["windows"], strict=True)):
        need(
            w["t"] == z["t"]
            and w["u"] == z["u"]
            and w["p"][int(i == 0) :] == z["p"][int(i == 0) :],
            "additional change",
        )
    need(
        a["preview"][0]["t"] == b["preview"][0]["t"]
        and a["preview"][0]["p"][1:] == b["preview"][0]["p"][1:],
        "preview change",
    )
    return {arm: v["checks"] for arm, v in scores.items()}
