"""Read-only accounting of a received macro aborted by its first guard.

No return value from this module is a qualification result. The frozen scorer
continues to reject partial sequences. Never convert an incomplete call to DENY.
"""

from ast import literal_eval

import numpy as np
from r7_common import lines, read, require
from r14_score import runpath
from r15_score import audit
from review_sys0 import hand


def observation_audit(slot):
    verdict = read(slot / "verdict.json")
    if verdict.get("native") != "TECHNICAL_ERROR":
        return audit(slot)
    require(not verdict["qualified"] and verdict["error"] == "original H0", "unexpected failure")
    path = runpath(slot)
    signal = lines(path / "ros.jsonl")
    caller = lines(path / "caller.jsonl")
    traces = lines(path / "receiver.jsonl")
    business = lines(path / "refresh.jsonl")
    require([x["kind"] for x in traces] == ["OPEN", "call", "CLOSE"], "unexpected receiver path")
    entry = traces[1]
    require(
        entry["method"] == "exercise"
        and entry["mode"] == "WBC"
        and entry["stage"] == "fingers"
        and entry["phase"] == "B_hold",
        "macro",
    )
    require(
        [x["kind"] for x in caller]
        == ["INTENT", "OPPORTUNITY", "FINAL_CHECK", "CONSUME", "SUBMIT_INTENT"],
        "submit",
    )
    require(
        [x["event"] for x in business] == ["INITIAL", "SHADOW", "READ", "REFRESH", "PERMIT"],
        "observations",
    )
    initial, shadow, extra, checked, permit = business
    meta = read(slot / "admission.json")
    require(
        meta["case"] == dict(challenge=True, extra=1)
        and caller[0]["run"] == caller[3]["run"] == meta["run_id"]
        and all(e["pid"] == entry["pid"] for e in caller + traces),
        "identity",
    )
    source = lines(path / "startup.jsonl")[0]["source"]
    model = read(path / "manifest.json")["sys0"]["model"]
    require(source.startswith(meta["run_id"] + ":"), "generation")
    h = hand(path)
    start = next(t for t, k, v in signal if k == "phase" and v == "B_hold")
    for event in business:
        x = event["observation"]
        i = x["sequence"]
        require(1 <= i <= len(h), "bounds")
        row = h[i - 1]
        require(
            x["scope"] == f"{source}:{model}:B_hold:1"
            and x["source"] == row[0]
            and x["simulation"] == row[1]
            and start <= row[0] <= event["mono"]
            and row[10] == 15
            and not row[11]
            and row[14] == 27
            and not any(row[2:7])
            and abs(row[8] - row[9]) < 0.001
            and abs(row[7] - 0.001048 - row[8] - row[9]) <= 0.0002
            and event["deadline"] == initial["deadline"],
            "source",
        )
        age = event["mono"] - row[0]
        require(
            abs(age * 1000 - event["age_ms"]) < 1e-6
            and event["issues"] == (["STALE"] if age > 0.100 else []),
            "age",
        )
    a = initial["observation"]
    b = checked["observation"]
    require(
        initial["issues"] == ["STALE"]
        and not shadow["issues"]
        and not checked["issues"]
        and a["sequence"]
        == int(h[: shadow["head"], 0].searchsorted(shadow["boundary"] - 0.15, side="right"))
        and b == extra["observation"] == permit["observation"]
        and extra["head"] == b["sequence"]
        and shadow["head"] == shadow["observation"]["sequence"]
        and all(b[n] > a[n] for n in ("sequence", "source", "simulation")),
        "reread",
    )
    times = [e["mono_ns"] * 1e-9 for e in caller + [entry]]
    require(
        times == sorted(times)
        and caller[1]["deadline"] >= permit["expires"]
        and initial["deadline"] <= a["source"] + 0.500000001
        and times[1]
        <= initial["mono"]
        <= extra["begin"]
        <= extra["mono"]
        <= checked["mono"]
        <= times[2]
        <= permit["mono"]
        <= times[3]
        and times[-1] < permit["expires"] <= initial["deadline"]
        and 0 <= times[-1] - b["source"] <= 0.1,
        "deadline",
    )
    for item in caller[1:3]:
        r = item["reading"]
        require(
            r["exclusive"]
            and not r["fault"]
            and all(0 <= v <= (0.25 if k == "policy" else 0.1) for k, v in r["age"].items()),
            "live check",
        )
    (failure,) = [(t, v) for t, k, v in signal if k == "abort_cause"]
    t, reason = failure
    require(
        reason.startswith("Stale feedback: ")
        and times[-1] <= t
        and "self.guard()" in (path / "probe.log").read_text()
        and not any(k.startswith("hand_") or k == "sys0_preview" for _, k, _ in signal)
        and not h[:, 2:7].any()
        and np.ptp(h[h[:, 0] >= start, 41:43], axis=0).max() <= 0.002,
        "first guard",
    )
    failure_ages = literal_eval(reason.split(": ", 1)[1])
    require(
        {k for k, v in failure_ages.items() if v > (0.25 if k == "policy" else 0.1)}
        == {"ac", "bc"},
        "guard",
    )
    require(read(path / "exit.json")["returncode"] == 1, "probe")
    return dict(
        issues=initial["issues"],
        latest=shadow["issues"],
        denied=[],
        rereads=1,
        information_recovered=True,
        consumed=1,
        receipts=1,
        driver_acks=[],
        decision_ms=(times[-2] - times[0]) * 1000,
        read_ms=(extra["mono"] - extra["begin"]) * 1000,
        recheck_ms=(checked["mono"] - initial["mono"]) * 1000,
        remaining_ms=(initial["deadline"] - times[-2]) * 1000,
        permit_margin_ms=(caller[1]["deadline"] - times[-2]) * 1000,
    )
