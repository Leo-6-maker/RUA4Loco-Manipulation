"""Read-only cross-check of the interrupted P05/01. No project, agent, simulator or SDK imports."""

import argparse
import csv
import hashlib
import json
import math
import sqlite3
import struct
from collections import Counter
from pathlib import Path

if not __debug__:
    raise ValueError("plain Python required")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    root = parser.parse_args().raw.resolve()

    def sha(raw):
        return hashlib.sha256(raw).hexdigest()

    def load(path):
        return json.loads(path.read_bytes())

    checked = load(root / "checked-022.json")
    folder = root / checked["run_id"]
    assert folder.name == "5c5605a5bea1e2eb8011aa1e"

    def check_map(directory, digests):
        for n, h in digests.items():
            p = directory / n
            assert p.parent == directory and p.resolve() == p and sha(p.read_bytes()) == h, n
        return len(digests)

    def seals():
        batch = load(root / "batch-seal.json")
        assert sha((root / "checked-022.json").read_bytes()) == batch["checked-022.json"]
        return check_map(folder, checked["files"]), check_map(folder, load(folder / "hashes.json"))

    def raw(name, fmt):
        return list(struct.iter_unpack(fmt, (folder / name).read_bytes()))

    def rows(name):
        with (folder / name).open() as f:
            return list(csv.DictReader(f))

    def obj(name):
        return load(folder / (name + ".json"))

    n = seals()
    state = raw("states.bin", "<64d")
    ticks = raw("ticks.bin", "<24d")
    feed = raw("feed.bin", "<52dQ")
    policy = raw("policy.bin", "<12d")
    dec = rows("decisions.csv")
    events = rows("events.csv")
    markers = rows("markers.csv")
    rec = obj("record")
    gate = obj("gate_evidence")
    online = rec["online"]
    xr = rec["xr"]
    config = obj("inputs")["cell"]
    db = sqlite3.connect((folder / "receipts.sqlite").as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [
            ("journal",)
        ]
        db.row_factory = sqlite3.Row
        ledger = list(map(dict, db.execute("SELECT * FROM journal ORDER BY rowid")))
    finally:
        db.close()
    assert ledger == rec["ledger"]
    assert len(ledger) == len(xr["requests"]) == len(gate["checks"]) == len(rec["sent"]) == 110
    assert not any([rec["withdrawn"], rec["revocation"], gate["fences"], xr["transitions"]])
    assert xr["owners"] == [gate["initial_owner"]] and xr["child_rc"] == 0
    assert gate["scheduler"] == config["scheduler"] == "R1" and gate["async_rt"]
    assert rec["binding"]["xr_session"] == xr["session"]
    assert gate["session_id"] == rec["binding"]["session_id"] == obj("binding")["session_id"]
    assert (
        config["run_id"]
        == gate["task_id"]
        == rec["binding"]["task_id"]
        == online["task_id"]
        == folder.name
    )
    origin = config["origin_step"]
    assert origin == 5845
    assert len(state) == 24728 and len(ticks) == 9892
    assert all(
        i == s[0] and abs(s[1] - 0.002 * i) < 1e-8 and all(map(math.isfinite, s))
        for i, s in enumerate(state)
    )
    assert all(
        i == t[1] and i * 5 // 2 == t[0] and all(map(math.isfinite, t)) for i, t in enumerate(ticks)
    )
    assert len(feed) == len(rec["vision"]) == len(gate["visibility_ns"]) == 3778
    for i, (f, v, vis) in enumerate(zip(feed, rec["vision"], gate["visibility_ns"], strict=True)):
        assert (
            f[0] == v["tick"]
            and f[3] == v["packet_ns"] <= f[52] == v["arrival_ns"] <= v["visible_ns"] == vis
        )
        assert v["protected"] == bool(f[29])
        if i < len(feed) - 1:
            assert f[0] == i and not f[29] and f[1] == state[origin + 5 * i][1]
        else:
            assert f[0] == feed[i - 1][0] == 3776 and f[29] == 1 and f[6] == 1110
    last = events[-1]
    stop = int(last["mono_ns"])
    assert last["event"] == "safety_stop:table_collision" and last["id"] == "0"
    assert int(last["step"]) == len(state) == int(markers[-2]["step"])
    assert markers[-2]["event"] == "SAFETY_STOP:table_collision" and markers[-1]["step"] == "END"
    assert float(last["sim_time"]) == len(state) * 0.002
    assert int(last["tick"]) == feed[-1][0] and stop <= feed[-1][3]
    assert int(last["epoch"]) == feed[-1][5] and abs(feed[-1][1] - 0.002 * len(state)) < 1e-8
    assert gate["terminal_ns"] is gate["terminal_cause"] is None
    assert len(gate["observed"]) == len(dec) + 1 == 3609
    assert gate["observed"][-1][:2] == [3776, feed[-1][52]]
    assert gate["observed"][-1][2] >= gate["visibility_ns"][-1]
    assert online == dict(
        task_id=folder.name,
        status="safety",
        reason="plant_stop",
        claim_tick=None,
        effect_verified=None,
    )
    assert rec["policy"]["final_phase"] == "RETRACT" and not rec["policy"]["claimed_success"]
    assert rec["policy"]["done_tick"] == -1
    assert obj("termination")["exit_code"] == 2
    assert obj("grade")["errors"] == ["ValueError: unbound termination"]
    assert all(
        not (folder / k).exists()
        for k in (
            "assessment.json",
            "causal.json",
            "terminal.intent",
            "settlement.json",
            "published.json",
            "caller.json",
            "recovered.json",
        )
    )
    active = []
    for d, p, log, seen in zip(dec, policy, rec["proposals"], gate["observed"][:-1], strict=True):
        i = int(d["tick"])
        assert i == log["tick"] == seen[0] and seen[1] == int(d["arrival_ns"]) == feed[i][52]
        assert seen[2] <= int(d["decision_ns"]) < stop
        assert d["phase"] == log["phase"] and list(p) == log["packet"] and p[8] == 0
        if p[0]:
            active.append((d, p))
        else:
            assert not any(p)

    ops = {1: "submit", 2: "cancel", 3: "grip", 4: "release", 5: "walk"}
    epoch = 1
    err = 0
    for j, ((d, p), x, y, event) in enumerate(
        zip(active, ledger, xr["requests"], events[:-1], strict=True), 1001
    ):
        g = gate["checks"][str(j)]
        z = rec["sent"][str(j)]
        assert j == x["request"] == p[1] == y["cid"] == int(event["id"]) == g["cid"]
        assert y["request_id"] == f"r35b-{xr['session']}-{j}"
        assert x["session"] == gate["session_id"] == g["session_id"] and g["task_id"] == folder.name
        assert x["epoch"] == g["epoch"] == p[2] == y["epoch"] == epoch == g["current_epoch"]
        assert (
            x["owner"]
            == y["owner"]
            == gate["initial_owner"]
            == g["owner"]
            == g["active_owner"]
            == g["host_owner"]
        )
        assert g["locked"] and g["authorized"] and g["fence_ns"] is None and not g["protection"]
        assert g["reason"] == g["r1"] == "allow" and x["state"] == g["state"] == "sent"
        assert ops[p[0]] == x["op"] == event["event"]
        assert y["tool"] == ("move" if p[0] == 1 else ops[p[0]])
        assert (
            y["attempted"] and y["sent"] and y["correlated"] and y["completion"] == "commands_sent"
        )
        assert y["terminal"] == y["states"][-1] == "succeeded" and not y["err_code"]
        assert sha(struct.pack("<12d", *p)) == g["packet_sha256"] == y["payload_sha256"]
        assert sha(json.dumps(p).encode()) == x["digest"]
        assert (
            x["tick"]
            == int(d["tick"])
            == g["proposal_tick"]
            <= g["latest_tick"]
            == z["latest_tick"]
            <= int(event["tick"])
        )
        assert (
            g["current_epoch"] == feed[g["latest_tick"]][5]
            and g["visible_ns"] == gate["visibility_ns"][g["latest_tick"]]
        )
        assert (
            int(d["decision_ns"])
            <= x["pending_ns"]
            <= y["start_ns"]
            <= y["dispatch_ns"]
            <= g["gate_ns"]
            <= z["send_ns"]
            <= z["end_ns"]
            <= y["send_end_ns"]
            <= y["end_ns"]
            <= x["terminal_ns"]
            < stop
        )
        assert z["send_ns"] <= int(event["mono_ns"]) < stop
        assert origin + 5 * int(event["tick"]) == int(event["step"])
        epoch += p[0] in (2, 4)
        assert epoch == int(event["epoch"])
        for idx, key in (
            [(3, "dx"), (4, "dy"), (5, "dz"), (6, "dur")]
            if p[0] in (1, 5)
            else [(7, "grip")]
            if p[0] == 3
            else []
        ):
            a, b = p[idx], float(event[key])
            err = max(err, abs(a - b))
            assert math.isclose(a, b, abs_tol=1e-11, rel_tol=1e-11)
    print("checked hashes", n)
    print("event vs proposal max error", err)
    print("XR, journal, send, receive", len(ledger), Counter(e["event"] for e in events))
    print("last", g["proposal_tick"], g["latest_tick"], event["tick"], event["step"])
    print(
        "last normal timestamp",
        feed[-2][3],
        "last decision_ns",
        d["decision_ns"],
        dec[-1]["decision_ns"],
    )
    print(
        "stop",
        stop,
        "packet arrival visibility observed",
        int(feed[-1][3]),
        feed[-1][52],
        gate["visibility_ns"][-1],
        gate["observed"][-1][2],
    )
    print(
        "stop - final send_end, receiver, XR return, journal stamp, final decision (ms)",
        [
            (stop - t) / 1e6
            for t in (
                z["end_ns"],
                int(event["mono_ns"]),
                y["end_ns"],
                x["terminal_ns"],
                int(dec[-1]["decision_ns"]),
            )
        ],
    )
    print(
        "normal frames, observed, selected, idle",
        len(feed) - 1,
        len(gate["observed"]),
        len(dec),
        len(dec) - len(active),
    )
    print("terminal result", online)
    print("sealed errors", obj("grade")["errors"])

    def f32(x):
        return struct.unpack("<f", struct.pack("<f", x))[0]

    pd = []
    drives = Counter()
    idx = {int(t[0]): index for index, t in enumerate(ticks)}
    marks = {(m["event"], int(m["step"])) for m in markers if m["step"] != "END"}
    for i, event in enumerate(events[:-1]):
        k = int(event["step"])
        assert all(int(e["step"]) != k for e in events[i + 1 :])
        s = state[k]
        j = idx[k]
        t = ticks[j]
        op = event["event"]
        if op in ("cancel", "submit"):
            expected = 1 if op == "cancel" else 51
            marker = "cancel" if op == "cancel" else "intent"
            assert (
                (marker, k) in marks
                and t[6] == expected
                and t[7] == t[5] == s[1]
                and abs(t[8] - s[1] - float(event["dur"])) < 1e-8
            )
            for col, (kp, kd, m) in enumerate(
                ((40, 3, 27), (70, 15, 27), (70, 15, 27), (25, 2, 7), (25, 2, 7), (25, 2, 7))
            ):
                ideal = kp * (f32(t[12 + col]) - s[27 + col]) + kd * (
                    f32(t[18 + col]) - s[33 + col]
                )
                pd.append(abs(s[39 + col] - min(m, max(-m, ideal))))
            drives["arm evidence"] += 1
        if op == "walk":
            assert ("walk_start", k) in marks
            limit = next(
                (
                    int(e["step"])
                    for e in events[i + 1 :]
                    if e["event"] in ("walk", "cancel", "release")
                ),
                len(state),
            )
            assert any(
                ticks[n][4] > ticks[n - 1][4] and int(state[int(ticks[n][0])][7]) & 8
                for n in range(j + 1, min(j + 6, len(ticks)))
                if ticks[n][0] <= limit and ticks[n][0] * 0.002 < s[1] + float(event["dur"]) - 1e-6
            )
            drives["walk opportunity"] += 1
    assert max(pd) < 1e-8
    print("arm PD residual, evidence", max(pd), drives)
    jaws = {int(e["step"]): float(e["grip"]) for e in events if e["event"] == "grip"}
    target = cmd = 0.044
    jaw = []
    for k in range(origin, len(state)):
        target = jaws.get(k, target)
        cmd += max(-0.00028, min(0.00028, target - cmd))
        for c in (45, 46):
            q = state[k - 1][c]
            eff = 800 * (cmd - q) - 15 * (q - state[k - 2][c]) / 0.002
            jaw.append(abs(min(8, max(-8, eff)) - state[k][c + 2]))
    assert max(jaw) < 1e-8
    print("jaw PD consistency", len(jaws), max(jaw))
    forces = [k for k, s in enumerate(state) if int(s[7]) & 7]
    assert forces == list(range(17245, 17309))
    print("external wrench as configured only", forces[0], forces[-1] + 1)
    assert not any(s[6] for s in state)
    assert all(s[61] == 4 and s[59] == 0 for s in state[24542:])
    print(
        "last recorded xy err, speed, tcp",
        math.hypot(state[-1][49] - 0.425, state[-1][50] - 0.9) * 1000,
        math.hypot(*state[-1][56:59]) * 1000,
        state[-1][15:18],
    )
    print(
        "final 100 acquired only",
        sum(
            math.hypot(s[49] - 0.425, s[50] - 0.9) <= 0.015 and math.hypot(*s[56:59]) < 0.015
            for s in state[-100:]
        ),
    )
    assert seals() == n
    # Additional post-stop diagnostics. Never replace the task deadline by the truncated end.
    assert int(event["id"]) == 1110 and g["current_epoch"] == epoch == 2
    k = int(event["step"])
    assert len(ticks) - j == 32 and k == 24650
    assert all(r[6] == 1110 for r in feed[3762:]) and feed[3761][6] != 1110
    ref = [tuple(map(float, r.values())) for r in rows("targets.csv")]
    assert ref[-52][1:] == ref[-51][1:]
    assert tuple(ref[-1][1:4]) == ticks[j][9:12]
    assert all(t[9:12] == ticks[j][9:12] and t[6] == 51 for t in ticks[j:])
    replay_err = []
    for i, x in enumerate(ref[-51:]):
        u = i / 50
        poly = u**3 * (10 - 15 * u + 6 * u * u)
        replay_err.append(abs(x[0] - state[k][1] - u * float(event["dur"])))
        for a, b, d in zip(ref[-51][1:4], x[1:4], ("dx", "dy", "dz"), strict=True):
            replay_err.append(abs(a + poly * float(event[d]) - b))
    assert max(replay_err) < 1e-10
    print("last move spline point count, max replay residual", 51, max(replay_err))
    print(
        "absolute task z start/target vs measured start/last in m",
        ref[-51][3],
        ref[-1][3],
        state[k][17],
        state[-1][17],
    )
    print("last active id first seen at task tick", int(feed[3762][0]))
    print(
        "normal feedback max emitter gap ms",
        max((b[3] - a[3]) / 1e6 for a, b in zip(feed[:-1], feed[1:], strict=True)),
    )
    print("max write age ms", max(item["latest_wall_age_ms"] for item in gate["checks"].values()))
    assert obj("grade")["physical"] == obj("physical") and obj("physical")["at42"] is False
    print("assignment", config["block_id"], config["arm"], "script_sha256", config["script_sha256"])
    assert seals() == n


if __name__ == "__main__":
    main()
