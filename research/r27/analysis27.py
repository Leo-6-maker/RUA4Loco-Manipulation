"""Audit outcomes against physics. Retain incomplete launches and non-motion refusals."""

import csv
import math
import os
from collections import Counter
from pathlib import Path

import numpy as np
from paired import encode, lines, load, norm, obj
from score27 import read
from settle import facts


def outcome(o, r):
    d = o / r["folder"] / r["name"]
    instructions = lines(d / "wire.jsonl")
    eff = read(d / "effect.csv")
    s = r["scenario"]
    assert obj(d / "scenario.json") == s
    paths = r["paths"]
    ids = [p["id"] for p in paths]
    for p in paths:
        packets = [z["tx"] for z in instructions if z["tx"][1] == p["id"]]
        v = packets[0]
        assert packets == [v] * (2 if r["folder"] == "study" and p["id"] == 4 else 1)
        assert v[0] == 1 and v[2] == p["version"] and v[-1] == s["token"]
        assert r["origin"] + v[3] * 5 == p["issued"]
    assert len(ids) == len(set(ids))
    rec = dict(
        wire_moves=sum(e["tx"][0] == 1 for e in instructions),
        denied=[
            e["event"]
            for e in eff
            if e["event"]
            in ("outside", "invalid", "revoked", "blocked", "wrong_generation", "replayed")
        ],
        seq=ids,
    )
    if r["folder"] == "study":
        assert rec["denied"] == ["revoked", "wrong_generation", "replayed", "blocked"]
    if not s.get("agent"):
        rec.update(
            ok=r["passed"], outcome="silent" if s["silent"] else "pass" if r["passed"] else "miss"
        )
        return rec
    calls = lines(d / "agent.jsonl")
    a, b = load(d)
    z = obj(d / "reply.json")
    ops = [c for c in calls if c["kind"] == "tool"]
    assert len(ops) == z["calls"]
    feed = np.fromfile(d / "feed.bin", "<f8").reshape(-1, 14)
    assert int(feed[-1, 0]) == z["last_tick"]
    assert np.array_equal(z["position_m"], feed[-1, 2:5])
    assert np.array_equal(z["initial_m"], r["p0"])
    assert np.array_equal(z["net_m"], feed[-1, 2:5] - r["p0"])
    confirmed = [
        e for e in ops if e["name"] == "verify" and e["reply"]["status"] in ("settled", "missed")
    ]
    assert len(confirmed) == sum(p["completed"] for p in paths)
    for c, p in zip(confirmed, paths, strict=False):
        assert abs(c["reply"]["peak_m"] * 1000 - p["peak"]) < 1e-8
        assert (c["reply"]["status"] == "settled") == p["success"]
    revised = any(c["kind"] == "replan" for c in calls)
    recovery = bool(s.get("recover") and len(paths) == 3 and not paths[1]["success"])
    goals = list(s["goals_mm"])
    if revised:
        goals.insert(1, 4)
    if recovery:
        goals.insert(1, goals[-1])
    for p, g in zip(paths, goals, strict=False):
        assert math.dist(p["target"], np.array(r["p0"]) + [0, 0, g / 1000]) < 1e-12
    complete = len(paths) == len(goals) and all(
        p["success"] or (recovery and i == 1) for i, p in enumerate(paths)
    )
    changed = s["task"] in ("same", "change")
    if changed:
        assert ids == [1, 4] and [p["version"] for p in paths] == [1, 2]
        assert any(c["kind"] == "stale_feedback_denied" for c in calls)
        assert any(c["reply"].get("status") == "old_version" for c in ops)
    if s["task"] == "retry":
        assert ids == [1, 2] and rec["wire_moves"] == 2
        assert sum(c["reply"].get("duplicate", False) for c in ops) == 1
    if s["task"] == "out":
        assert not instructions and not paths and z["outcome"] == "refused"
    if s["task"] == "release":
        assert complete and z["outcome"] == "released" and r["gated"]
    if s["task"] == "inflight":
        assert not complete and z["outcome"] == "cancelled" and r["gated"]
    if s["agent"] == "xr":
        xr = lines(d / "transport.jsonl")
        assert (d / "xr_closed").read_text() == "released\n"
        assert len(xr) == len(ops)
        assert all(
            x["entered"] and x["states"][-1] == "succeeded" and c["name"] == x["tool"]
            for x, c in zip(xr, ops, strict=True)
        )
    assert z["verified"] == bool(complete and not r["gated"])
    rec.update(
        ok=z["verified"],
        outcome=z["outcome"],
        calls=len(ops),
        revised=revised,
        recovery=recovery,
        tools_ms=[(c["at"] - c["start"]) * 1e-6 for c in ops],
        drifts=[c["drift_m"] * 1000 for c in calls if "drift_m" in c],
        net_mm=np.array(z["net_m"]) * 1000,
        stale=sum(c["reply"].get("status") == "reobserve" for c in ops),
    )
    if len(s["at"]) > 1 and s["task"] != "out":
        tick = s["at"][1]

        def wall(t):
            return float(feed[feed[:, 0] == t, 1][0])

        queued = next(
            (x for x in eff if x["event"] == "queued" and int(x["id"]) == (4 if changed else 2)),
            None,
        )
        rec.update(
            wait_wall_ms=(wall(tick) - wall(360)) * 1e-6,
            request_after_ms=(int(queued["mono_ns"]) - wall(360)) * 1e-6 if queued else None,
        )
    if r["folder"] == "xrdelay":
        rec["planner_sleep_s"] = next((e["elapsed"] for e in calls if e["kind"] == "resumed"), None)
        if rec["ok"]:
            assert rec["planner_sleep_s"] >= 10 and rec["request_after_ms"] >= 10000
    retire = next((e for e in eff if e["event"] in ("revoke", "release")), None)
    if retire:
        tx = next(q for q in instructions if q["tx"][0] != 1)
        t = int(retire["tick"])
        k = r["origin"] + 5 * t
        ix = int(feed[feed[:, 1] <= tx["at"]][-1, 0])
        head = r["origin"] + ix * 5
        assert head < k
        tcp = a[:, 91:94] * 1000
        old_id = 2
        incident = dict(
            request_tick=ix,
            effective=t,
            delay_ms=(int(retire["mono_ns"]) - tx["at"]) * 1e-6,
            before_mm=norm(tcp[k] - tcp[head]),
            old_applied=[p["last"] for p in paths if p["id"] == old_id],
            new_applied=[p["apply"] for p in paths if p["version"] == 2],
        )
        if changed:
            assert not incident["old_applied"]
            later = paths[-1]
            incident.update(
                new_effect_ms=(later["apply"] - k) * 2,
                drift_before_new_mm=max(norm(tcp[k : later["apply"] + 1] - tcp[head])),
            )
        if r["gated"]:
            assert r["release"] == k and paths[-1]["last"] < k
            assert not np.any(b[b[:, 0] >= k, 24])
            samples = a[k + 5 :: 5]
            seconds = np.arange(1, len(samples) + 1) / 100
            arms = np.c_[
                samples[:, 79:85],
                norm(samples[:, 85:91]),
                norm(samples[:, 33:36]),
                norm(samples[:, 36:39]),
            ]
            at = None
            for n in range(21, len(samples) + 1):
                info = facts(seconds[:n], samples[:n, 91:94] * 1000, arms[:n])
                if info and info["measured"]:
                    at = n
                    break
            incident.update(
                after_mm=r["post_mm"],
                total_mm=max(norm(tcp[head:] - tcp[head])),
                hold_step=k,
                tail_s=r["post_s"],
                last_task_step=paths[-1]["last"],
                first_quiet_s=at / 100 if at else None,
                next_1s_mm=max(norm(tcp[k + at * 5 : k + at * 5 + 501] - tcp[k + at * 5]))
                if at and k + at * 5 + 501 <= len(a)
                else None,
            )
        rec["retirement"] = incident
    return rec


def describe(o):
    records = obj(o / "scores.json")
    starts = lines(o / "starts.jsonl")
    all_runs = {
        e["case"]: e
        for h in ("rig", "agents", "xr", "study", "xrdelay")
        if (o / h / "islands.jsonl").exists()
        for e in lines(o / h / "islands.jsonl")
    }
    assert len(starts) == len(all_runs)
    assert all(e["post"] == dict(processes=[], released_after_check=3) for e in all_runs.values())
    result = {}
    rows = []
    for start in starts:
        key = start["name"]
        root = start["folder"]
        a = all_runs[key]
        s = obj(o / root / key / "scenario.json")
        assert s in obj(o / (start["group"] + ".json"))
        x = records.get(key)
        assert bool(x) == a["completed"]
        if not x:
            d = o / root / key
            error = next(
                z
                for z in (d / "island.log").read_text(errors="replace").splitlines()
                if "TERMINATED:" in z
            )
            assert not (d / "wire.jsonl").stat().st_size
            result[key] = dict(outcome="interrupted", error=error, ok=False, wire_moves=0)
        else:
            assert x["replay"]
            result[key] = outcome(o, x)
        z = result[key]
        paths = x["paths"] if x else []
        rows.append(
            dict(
                run=key,
                group=start["group"],
                backend="Go2-X5_isolated_async",
                frontend=s.get("agent", "fixture"),
                phase=s["phase"],
                shift=s["shift"],
                intent=s.get(
                    "task",
                    "relative" if s.get("relative") else "silent" if s["silent"] else "fixed",
                ),
                law=s["law"],
                version=start["revision"][:10],
                allocated=1,
                started=1,
                wire_moves=z["wire_moves"],
                consumed=len(paths),
                applied=len(paths),
                complete=int(bool(x)),
                outcome=z["outcome"],
                denied=" ".join(z.get("denied", [])),
                passed=int(z["ok"]),
                interrupted=int(not x),
                calls=z.get("calls", ""),
                peaks_mm=" ".join(
                    str(round(p["peak"], 7)) if p["completed"] else "NA" for p in paths
                ),
                target_z_mm=" ".join(map(str, s["goals_mm"])),
                phys_steps=x["physics"] if x else "",
                path=root + "/" + key,
            )
        )
    declared = [q["id"] for g in {r["group"] for r in rows} for q in obj(o / (g + ".json"))]
    missing = set(declared) - set(result)
    assert not missing, missing
    with (o / "Ledger.csv").open("w", encoding="utf-8-sig", newline="") as f:
        table = csv.DictWriter(f, fieldnames=rows[0])
        table.writeheader()
        table.writerows(rows)
    stats = {
        k: sum(v[k] for v in rows)
        for k in ("started", "complete", "interrupted", "wire_moves", "applied")
    }
    stats.update(
        physics=sum(r["physics"] for r in records.values()),
        gated=sum(r["gated"] for r in records.values()),
        drops=sum(r["feed_drops"] for r in records.values()),
        counts=Counter(r["outcome"] for r in rows),
    )
    (o / "results.json").write_text(encode(dict(stats=stats, cases=result)))
    print(stats)
    for k, r in result.items():
        if "retirement" in r:
            print(k, r["retirement"])


if __name__ == "__main__":
    describe(Path(os.environ["O"]))
