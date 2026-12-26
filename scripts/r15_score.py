"""Match source identities to native samples after shutdown, independently of the policy."""

from r7_common import lines, read, require
from r14_score import qualify, runpath
from review_sys0 import hand


def audit(slot):
    path = runpath(slot)
    grant = read(slot / "admission.json")
    h = hand(path)
    ev = lines(path / "ros.jsonl")
    calls = lines(path / "receiver.jsonl")
    entries = [r for r in calls if r["kind"] == "call" and r["method"] == "exercise"]
    cmd = [e for e in calls if e["kind"] == "call" and e["method"] == "action"]
    packets = [v["seq"] for t, k, v in ev if k == "hand_sent"]
    ack = [int(r[4]) for r in h if r[3] == 1]
    require(
        len(entries) <= 1
        and packets == ack == [e["seq"] for e in cmd] == ([1, 2, 3] if entries else []),
        "receipts",
    )
    require(all(e["stage"] == "fingers" and e["mode"] == "WBC" for e in entries + cmd), "mode")
    log = lines(path / "caller.jsonl")
    decision = next(r for r in log if r["kind"] in ["DENY", "SUBMIT_INTENT"])
    stamp = decision["mono_ns"] * 1e-9
    uses = sum(r["kind"] == "CONSUME" for r in log)
    require(uses == len(entries) == int(decision["kind"] == "SUBMIT_INTENT"), "intent count")
    require([v for t, k, v in ev if k == "mode" and t < stamp][-1] == "WBC", "decision mode")
    obs = lines(path / "refresh.jsonl")
    initial, shadow = obs[:2]
    require(initial["event"] == "INITIAL" and shadow["event"] == "SHADOW", "coverage")
    begin = next(t for t, k, v in ev if k == "phase" and v == "B_hold")
    scope = (
        lines(path / "startup.jsonl")[0]["source"]
        + ":"
        + read(path / "manifest.json")["sys0"]["model"]
        + ":B_hold:1"
    )
    require(scope.startswith(grant["run_id"] + ":"), "scope")
    for e in obs:
        x = e["observation"]
        if x is None:
            continue
        seq = x["sequence"]
        row = h[seq - 1]
        require(
            1 <= seq <= len(h)
            and scope == x["scope"]
            and x["source"] == row[0]
            and x["simulation"] == row[1]
            and begin <= row[0] <= e["mono"]
            and e["deadline"] == initial["deadline"],
            "raw identity",
        )
        require(
            row[10] == 15
            and not row[11]
            and row[14] == 27
            and not any(row[2:7])
            and abs(row[8] - row[9]) < 0.001
            and abs(row[7] - 0.001048 - row[8] - row[9]) <= 0.0002,
            "raw validity",
        )
        if e["event"] in ("REFRESH", "INITIAL", "SHADOW"):
            require(("STALE" in e["issues"]) == (e["mono"] - row[0] > 0.100), "staleness")
    first = initial["observation"]
    head = shadow["head"]
    require(
        head == shadow["observation"]["sequence"] and shadow["boundary"] <= initial["mono"],
        "boundary",
    )
    if first:
        cutoff = shadow["boundary"] - (0.150 if grant["case"]["challenge"] else 0)
        require(
            first["sequence"] == int(h[:head, 0].searchsorted(cutoff, side="right"))
            and initial["deadline"] <= first["source"] + 0.500000001,
            "source selection",
        )
    reads = [e for e in obs if e["event"] == "READ"]
    updated = [e for e in obs if e["event"] == "REFRESH"]
    require(
        len(updated) == len(reads) <= grant["case"]["extra"]
        and (
            not reads
            or initial["issues"] == ["STALE"]
            and reads[0]["observation"] == updated[0]["observation"]
            and reads[0]["head"] == reads[0]["observation"]["sequence"]
        ),
        "read budget",
    )
    final = updated[0] if reads else initial
    selected = final["observation"]
    if reads and not final["issues"]:
        require(
            all(selected[k] > first[k] for k in ("sequence", "source", "simulation")), "advancement"
        )
    permits = [e for e in obs if e["event"] == "PERMIT"]
    if uses:
        (permit,) = permits
        t = entries[0]["mono_ns"] * 1e-9
        require(
            not final["issues"]
            and selected == permit["observation"]
            and permit["mono"] <= stamp <= t < permit["expires"] <= initial["deadline"]
            and 0 <= t - selected["source"] <= 0.100
            and permit["expires"] <= log[1]["deadline"],
            "unauthorized",
        )
    else:
        require(decision.get("reasons") and not permits, "unexplained denial")
    return dict(
        issues=initial["issues"],
        latest=shadow["issues"],
        denied=decision.get("reasons", []),
        rereads=len(reads),
        information_recovered=bool(reads and not final["issues"]),
        consumed=uses,
        receipts=len(entries),
        driver_acks=ack,
        decision_ms=(stamp - log[0]["mono_ns"] * 1e-9) * 1000,
        read_ms=(reads[0]["mono"] - reads[0]["begin"]) * 1000 if reads else 0,
        recheck_ms=(final["mono"] - initial["mono"]) * 1000,
        remaining_ms=(initial["deadline"] - stamp) * 1000,
        permit_margin_ms=(log[1]["deadline"] - stamp) * 1000,
    )


def score(slot):
    result = qualify(slot, observation_anchor=slot.parent / "D-A")
    result["audit"] = audit(slot)
    require(result["audit"]["receipts"] == result["actual_macro"], "coverage")
    return result
