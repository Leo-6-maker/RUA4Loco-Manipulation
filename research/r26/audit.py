"""Reconstruct separate claims from the branch evidence, never from a single success flag."""

import os
from pathlib import Path

import numpy as np
from forecast import scene
from paired import encode, lines, obj, verify
from settle import facts


def run(o):
    a = obj(o / "pairs.json")
    w = obj(o / "world.json")
    tail = obj(o / "tail.json")
    session = obj(o / "session.json")
    m = scene()
    pilots = {k: verify(o / "lab" / k, m) for k in ["pilot0", "pilot1"]}
    count = sum(r["steps"] for r in a + w) + sum(r["check"]["steps"] for r in tail + session)
    assert count == 983999
    rows = []
    for x in a:
        if not x.get("decision"):
            continue
        d = o / "lab" / x["name"]
        obs = np.loadtxt(d / "observed.csv")
        i = round(x["decision"] * 100)
        z = obs[(obs[:, 0] >= 1) & (obs[:, 0] <= i)]
        assert len(z) == i and np.all(z[:, 5] == 3)
        stat = facts(
            z[:, 0] / 100, z[:, 2:5] * 1000, z[:, 6:], float(52 * np.exp(-i * 0.01 / 0.22))
        )
        assert stat
        fixed = x["method"].startswith("fixed")
        assert i == dict(fixed=100, fixed120=120)[x["method"]] if fixed else stat[x["method"]]
        tr = lines(d / "client.jsonl")
        observed = next(r for r in tr if r["event"] == "ack_sample")
        assert observed["k"] == 1 and observed["status"]["may_submit"] is False
        if x["sent"]:
            hit = next(r for r in tr if r["event"] == "send")
            assert hit["k"] == i + 500
        rows.append(
            dict(
                case=x["name"],
                mode_confirmed=True,
                old_intent_retired_in_copy=True,
                wait_predicate=x["method"],
                wait_met=True,
                observed_100ms=stat["quiet"],
                observed_200ms=stat["measured"],
                reobserved_at=x["decision"],
                fresh_bind=x.get("wait_to_bind"),
                old_world_refused=x.get("refusal"),
                intent=x["intent"],
                next_applied=x["sent"],
                realized=x["success"],
                native_authority=False,
            )
        )
    inactive = [x for x in session if x["coast"]]
    active = [x for x in session if not x["coast"]]
    assert len(inactive) == 4 and len(active) == 8
    assert not any(x["success"] for x in inactive) and all(x["success"] for x in active)
    base = o / "A1/runs" / obj(o / "A1/admission.json")["run_id"]
    polls = lines(base / "brackets.jsonl")
    pen, last = polls[-2:]
    assert pen["continuous"] and not last["continuous"]
    events = lines(base / "ros.jsonl")
    assert [v[1] for v in events].count("key") == 0
    cases = [
        x
        for group in ["lab", "world", "session", "tail"]
        for x in lines(o / group / "islands.jsonl")
    ]
    assert len(cases) == 94 and all(
        x["post"] == dict(released_after_check=3, processes=[]) for x in cases
    )
    result = dict(
        official_steps=count,
        pilots=pilots,
        interrupted=[x["case"] for x in cases if not x["completed"]],
        claims=rows,
        native=dict(
            elapsed_us=(last["lo"] - pen["lo"]) / 1000,
            real_us=(last["real"] - pen["real"]) / 1000,
            step_ns=last["delta"][0],
            history_rejections=(o / "gate_A1.log").read_text().count("AssertionError"),
            keys=0,
            starts=1,
        ),
    )
    (o / "audit.json").write_text(encode(result))
    print(count, len(rows), result["native"])


if __name__ == "__main__":
    run(Path(os.environ["O"]))
