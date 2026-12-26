"""Independent R36 J1 offline recount. No remote access, actuators or runtime imports.

Example: python -I -B independent_recount.py /path/to/raw --repo /path/to/repo
Inputs are read in three stages: all physical streams, all settlement artifacts,
then the recorded official verdicts. The only output is anonymous JSON on stdout.
"""

import argparse
import ast
import csv
import hashlib
import json
import math
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

import numpy as np

E = "641cb64f34b5495aa064413d1d08fbabdb8294a4"
Q = "686c2040e73bca95d0be435ac08a90ee9d55b1c9"
M = "34134040553ef248398bae335af6165c7078a038"
ARMS = {
    "S": ("B1", "R0"),
    "00": ("H1", "R0"),
    "10": ("H2", "R0"),
    "01": ("H1", "R1"),
    "11": ("H2", "R1"),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(p):
    assert p.is_file() and not p.is_symlink()
    return sha(p.read_bytes())


def get(p):
    return json.loads(p.read_bytes())


def table(p):
    return list(csv.DictReader(p.read_text().splitlines()))


def plans(repo, root):
    def show(sha, path):
        return subprocess.check_output(
            ["git", "--no-replace-objects", "-C", str(repo), "show", sha + ":" + path]
        )

    pilot = show(M, "reports/audit_r36/PILOT32.csv")
    assert (
        pilot
        == show(E, "reports/r36b/inputs/PILOT32.csv")
        == show(Q, "reports/r36b/inputs/PILOT32.csv")
    )
    blocks = list(csv.DictReader(pilot.decode().splitlines()))
    original = show(E, "research/r34/dev_calibrate34.py")
    matrix = json.loads(show(E, "reports/r36b/inputs/T1_S2_MATRIX.json"))
    [node] = [
        x
        for x in ast.parse(original).body
        if isinstance(x, ast.AnnAssign) and getattr(x.target, "id", None) == "R34_FAMILY_SPECS"
    ]
    specs = {k[:2]: v for k, v in ast.literal_eval(node.value)}
    specs["SL"] = matrix["cells"][4]
    assert len(blocks) == 32
    rows = get(root / "assigned.json")
    assert len(rows) == 160
    for order, d in enumerate(rows, 1):
        i, j = divmod(order - 1, 5)
        b = blocks[i]
        a = b[f"arm_{j + 1}"]
        spec = specs[b["template"]]
        task = spec["public_task"]
        cycle = 2300 + int(b["shift"])
        assert {b[f"arm_{v}"] for v in range(1, 6)} == set(ARMS)
        assert d["run_id"] == sha(f"{sha(pilot)}/{order}".encode())[:24]
        assert d["arm"] == a and d["order"] == order and d["position"] == j + 1
        assert (d["policy"], d["scheduler"]) == ARMS[a] and d["origin_step"] == cycle * 5 // 2
        for k in (
            "vision_seed",
            "phase",
            "shift",
            "xr_added_ms",
            "block_id",
            "stratum",
            "template",
            "physical_authorized",
        ):
            assert str(d[k]) == b[k]
        assert (
            d["delay_ms"] == int(b["xr_added_ms"])
            and d["relative_rl_phase"] == (d["phase"] - cycle) % 4
        )
        assert d["async_rt"] is True and d["init_grip"] == 0.044 and d["duration_ticks"] == 4200
        assert (
            d["layout"] == "parallel"
            and d["transport"] == "xr"
            and d["skills"] == "G1"
            and d["obs_mode"] == "deployable"
            and d["max_recoveries"] == 3
        )
        assert d["disturbances"] == spec["disturbances"]
        assert sha(("\n".join(d["disturbances"]) + "\n").encode()) == d["script_sha256"]
        d["goals"] = [[0, task["slot_b_xy"]]]
        if "slot_shift_tick" in task:
            d["goals"].append([task["slot_shift_tick"], task["slot_shift_xy"]])
    assert len({d["run_id"] for d in rows}) == 160
    assert {x.name for x in root.iterdir() if x.is_dir()} <= {d["run_id"] for d in rows}
    return sha(pilot), rows


def first(x, start=0, end=None):
    hits = np.flatnonzero(x[start:end])
    return start + int(hits[0]) if len(hits) else None


def physical(folder, origin, goals):
    """No arm, block or strategy fields here. Deadline and claims use exclusive right edges."""
    marks = table(folder / "markers.csv")
    assert [int(x["step"]) for x in marks if x["event"] == "origin"] == [origin]
    closed = marks[-1]["step"] == "END" and marks[-1]["event"] == "simulation_end"
    stops = [
        (int(x["step"]), x["event"].split(":")[1])
        for x in marks
        if x["event"].startswith("SAFETY_STOP")
    ]
    ev = table(folder / "events.csv")
    assert stops == [
        (int(x["step"]), x["event"].split(":")[1])
        for x in ev
        if x["event"].startswith("safety_stop:")
    ]
    s = np.fromfile(folder / "states.bin", "<f8").reshape(-1, 64)
    assert s.nbytes == (folder / "states.bin").stat().st_size and np.isfinite(s).all()
    assert (
        np.array_equal(s[:, 0], np.arange(len(s)))
        and np.max(np.abs(s[:, 1] - s[:, 0] / 500)) < 1e-8
    )
    for col, limit in [(4, 15), (7, 15), (59, 3), (61, 7)]:
        assert np.isin(s[:, col], range(limit + 1)).all()
    assert np.all(s[:, 5:7] >= 0) and np.all(s[:, 5:7] % 1 == 0) and np.all(s[:, 62:64] >= 0)
    end = min(len(s), origin + 21000)
    full = end == origin + 21000
    complete = full and closed
    pad = s[:, 59].astype(int)
    sup = s[:, 61].astype(int)
    force = s[:, 7].astype(int)
    floor = first((sup & 2) > 0, origin)
    collision = first(s[:, 5] + s[:, 6] > 0, origin)
    failure = first(
        ((s[:, 4] != 15) & (force < 8))
        | (s[:, 5] + s[:, 6] > 0)
        | (s[:, 10] <= 0.16)
        | (s[:, 10] >= 0.5)
        | (s[:, 62] > 28)
        | (s[:, 63] > 100)
        | ((sup & 2) > 0),
        origin,
    )
    for k, cause in stops:
        failure = min(failure, k) if failure is not None else k
        if cause in ("table_collision", "self_collision"):
            collision = min(collision, k) if collision is not None else k
    safe = False if failure is not None else (True if complete else None)
    target = np.full((end, 2), np.nan)
    goal_tick = 0
    for tick, g in goals:
        if origin + 5 * tick < end:
            target[origin + 5 * tick :] = g
            goal_tick = tick
    err = np.linalg.norm(s[:end, 49:51] - target, axis=1)
    speed = np.linalg.norm(s[:end, 56:59], axis=1)
    ok = ((sup[:end] & 4) > 0) & (pad[:end] == 0) & (err <= 0.015) & (speed < 0.015)
    detached = np.zeros(end, dtype=bool)
    lift = (sup == 0) & (pad == 3) & (s[:, 51] >= 0.580)
    grabs = []
    for e in ev:
        if e["event"] not in ("grip", "submit", "walk"):
            continue
        k = int(e["step"])
        assert k == origin + int(e["tick"]) * 5 and abs(float(e["sim_time"]) - k * 0.002) < 1e-8
        if e["event"] != "grip" or k >= end:
            continue
        value = float(e["grip"])
        if value < 0.020 and (not grabs or grabs[-1][1] is not None):
            grabs.append([k, None])
        elif value >= 0.035 and grabs and grabs[-1][1] is None:
            grabs[-1][1] = k
    attempts = []
    for i, (k, opened) in enumerate(grabs):
        limit = grabs[i + 1][0] if i + 1 < len(grabs) else end
        span = opened or limit
        up = np.flatnonzero(lift[k:span]) + k
        off = first(pad == 0, opened + 1, limit) if opened and pad[opened] > 0 else None
        retouch = first(pad != 0, off + 1, limit) if off else None
        valid = bool(len(up) > 0 and off is not None and np.all(pad[up[-1] : opened] > 0))
        if valid:
            detached[off:limit] = True
        attempts.append(
            dict(
                close_step=k,
                open_step=opened,
                dual_step=first(pad == 3, k, span),
                lift_step=int(up[0]) if len(up) else None,
                lift_ms=2 * len(up),
                support_at_close=int(sup[k]),
                valid_release=valid,
                detach_step=off,
                retouch_step=retouch,
            )
        )

    cumulative = np.r_[0, np.cumsum(ok & detached)]
    admissible = np.r_[np.zeros(100, dtype=bool), cumulative[100:] - cumulative[:-100] == 100]
    for tick, _ in goals[1:]:
        j = origin + tick * 5
        admissible[j : j + 100] = False
    placement = bool(admissible[end]) if full else None
    at42 = placement if safe else safe
    windows = np.flatnonzero(np.diff(np.r_[False, admissible, False])).reshape(-1, 2).tolist()
    carried = first(lift & (s[:, 50] > 0.45) & ((force & 8) != 0), origin, end)
    raw = dict(
        origin_step=origin,
        end_step=end,
        observed_steps=end - origin,
        full_window=full,
        clean_end=closed,
        goal_tick=goal_tick,
        goal_xy=target[-1].tolist(),
        safe=safe,
        at42=at42,
        physical_window_42=placement,
        first_window_end=first(admissible),
        windows=windows,
        attempts=attempts,
        final_chain=bool(attempts and attempts[-1]["valid_release"]),
        recoveries=max(len(grabs) - 1, 0),
        dual_lift_step=first(lift, origin, end),
        carry_step=carried,
        collision_step=collision,
        violation_step=failure,
        floor_step=floor,
        safety_stop=bool(stops) if complete or stops else None,
        collision=bool(collision) if collision or complete else None,
        floor_drop=bool(floor) if floor or complete else None,
        stops=[list(z) for z in stops],
        static_tail=bool(ok[-100:].all()) if full else None,
        max_xy_mm=float(1000 * err[-100:].max()) if full else None,
        max_speed_mm_s=float(1000 * speed[-100:].max()) if full else None,
        task_path_m=float(np.linalg.norm(np.diff(s[origin:end, 8:10], axis=0), axis=1).sum()),
        state_rows=len(s),
        nonzero_table_count=int(np.count_nonzero(s[origin:, 6])),
        raw_sha256={n: digest(folder / n) for n in ("markers.csv", "events.csv", "states.bin")},
    )
    if stops:
        k = stops[0][0]
        raw["stop_context"] = dict(
            step=k,
            relative_ms=2 * (k - origin),
            last_state_step=int(s[-1, 0]),
            last_object_xyz=s[-1, 49:52].tolist(),
            last_support=int(sup[-1]),
            last_pad=int(pad[-1]),
            last_error_mm=float(err[-1] * 1000),
            last_speed_mm_s=float(speed[-1] * 1000),
            last_tcp_xyz=s[-1, 15:18].tolist(),
            last_command_step=int(ev[-2]["step"]),
            last_command_dxyz=[float(ev[-2][q]) for q in ("dx", "dy", "dz")],
        )
    return raw


def gather(root, plan):
    scores = {}
    for d in plan:
        folder = root / d["run_id"]
        if folder.is_dir():
            assert digest(folder / "disturbances.txt") == d["script_sha256"]
            scores[d["run_id"]] = physical(folder, d["origin_step"], d["goals"])
    return scores


def canonical(x):
    return sha(json.dumps(x, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def actuation(folder, d, p):
    """Independent numerical check of these recorded G1 submits, cancels, grip and walk events."""
    states = np.fromfile(folder / "states.bin", "<f8").reshape(-1, 64)
    ticks = np.fromfile(folder / "ticks.bin", "<f8").reshape(-1, 24)
    stream = np.fromfile(folder / "feed.bin", "<f8").reshape(-1, 53)
    assert np.isfinite(ticks).all()
    o = d["origin_step"]
    if p["stops"]:
        assert (
            len(p["stops"]) == 1
            and stream[-1, 29] == 1
            and abs(stream[-1, 1] * 500 - p["stops"][0][0]) < 1e-5
        )
        regular = stream[:-1]
    else:
        regular = stream
    assert (regular[:, 29] == 0).all() and np.array_equal(regular[:, 0], np.arange(len(regular)))
    k = np.arange(len(regular)) * 5 + o
    assert np.array_equal(regular[:, 8:11], states[k, 15:18])
    assert np.array_equal(regular[:, 24:28], states[k - 1, 45:49])
    assert np.array_equal(regular[:, [28, 44, 47]], states[k][:, [4, 60, 62]])
    drives = np.arange(len(ticks))
    assert np.array_equal(ticks[:, 0], 5 * drives // 2) and np.array_equal(ticks[:, 1], drives)
    ii = drives[5 * drives // 2 >= o]
    kk = 5 * ii // 2
    assert np.array_equal(ticks[ii, 4] - ticks[ii - 1, 4], ii % 4 == d["phase"])
    assert np.array_equal(ticks[ii, 2], states[kk, 3]) and np.all(states[kk, 2] == 2)
    assert np.all(ticks[ii, 3] > 0)
    target = ticks[ii, 12:24].astype(np.float32).astype(float)
    gains = [40, 70, 70, 25, 25, 25]
    damp = [3, 15, 15, 2, 2, 2]
    bound = np.array([27, 27, 27, 7, 7, 7])
    effort = (target[:, :6] - states[kk, 27:33]) * gains + (
        target[:, 6:] - states[kk, 33:39]
    ) * damp
    arm_residual = float(np.abs(np.clip(effort, -bound, bound) - states[kk, 39:45]).max())
    assert arm_residual < 1e-8
    events = [e for e in table(folder / "events.csv") if not e["event"].startswith("safety_stop:")]
    marks = {
        (int(m["step"]), m["event"]) for m in table(folder / "markers.csv") if m["step"] != "END"
    }
    jaw = {int(e["step"]): float(e["grip"]) for e in events if e["event"] == "grip"}
    actual = np.empty(len(states) - o)
    cmd = target = 0.044
    for k in range(o, len(states)):
        target = jaw.get(k, target)
        goal = 0.044 if int(states[k, 7]) & 4 else target
        cmd += min(0.00028, max(-0.00028, goal - cmd))
        actual[k - o] = cmd
    before = states[o - 1 : -1, 45:47]
    fd = (before - states[o - 2 : -2, 45:47]) * 500
    fingers = np.clip(800 * (actual[:, None] - before) - 15 * fd, -8, 8)
    jaw_residual = float(np.abs(fingers - states[o:, 47:49]).max())
    assert jaw_residual < 1e-8
    observations = []
    for i, e in enumerate(events):
        k = int(e["step"])
        cid = int(e["id"])
        event = e["event"]
        assert k == o + int(e["tick"]) * 5
        j = (2 * k + 4) // 5
        assert int(ticks[j, 0]) == k
        dt = float(e["dur"])
        effect = None
        if event in ("submit", "cancel"):
            assert (k, "intent" if event == "submit" else "cancel") in marks
            assert ticks[j, 6] == (51 if event == "submit" else 1)
            assert (
                ticks[j, 5] == ticks[j, 7] == states[k, 1]
                and abs(ticks[j, 8] - states[k, 1] - dt) < 1e-8
            )
            effect = k
        elif event == "grip":
            if not int(states[k, 7]) & 4:
                effect = k
        elif event == "walk":
            assert (k, "walk_start") in marks
            bound_step = next(
                (
                    int(v["step"])
                    for v in events[i + 1 :]
                    if v["event"] in ("walk", "cancel", "release")
                ),
                len(states),
            )
            actor = j + 1 + (d["phase"] - j - 1) % 4
            step = actor * 5 // 2
            if (
                step <= bound_step
                and step < len(states)
                and step < k + 500 * (dt - 1e-6)
                and int(states[step, 7]) & 8
            ):
                effect = step
        else:
            assert event == "busy"
        if (
            i + 1 < len(events)
            and int(events[i + 1]["step"]) == k
            and events[i + 1]["event"] != "busy"
        ):
            effect = None
        observations.append(
            dict(
                cid=cid,
                rx_tick=int(e["tick"]),
                event=event,
                apply_step=effect,
                busy=event == "busy",
                missing_effect=event != "busy" and effect is None,
                late=max(effect or k, k) >= o + 21000 and event != "cancel",
            )
        )
    info = dict(
        arm_peak=arm_residual,
        jaw_peak=jaw_residual,
        coverage=len(regular),
        last_feed_tick=int(stream[-1, 0]),
        last_feed_s=float(stream[-1, 1]),
        last_protected=bool(stream[-1, 29]),
        drive_count=len(ii),
        walk_proxies=sum(v["event"] == "walk" for v in observations),
        grip_proxies=len(jaw),
    )
    return observations, events, stream, info


def verify_execution(folder, d, p):
    commands, events, stream, info = actuation(folder, d, p)
    uri = (folder / "receipts.sqlite").resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        rows = [dict(z) for z in db.execute("SELECT * FROM journal ORDER BY rowid")]
    r = get(folder / "record.json")
    ids = [z["request"] for z in rows]
    assert rows == r["ledger"] and len(set(ids)) == len(ids)
    assert {z["state"] for z in rows} <= {"withdrawn", "sent"}
    ticket = folder.parent / f"started-{folder.name}.json"
    td = get(ticket)
    assert td["matrix"] == digest(folder.parent / "assigned.json") and td["run_id"] == folder.name
    original = {k: v for k, v in d.items() if k != "goals"}
    frozen = get(folder / "inputs.json")
    assert frozen["cell"] == original and frozen["execution_sha"] == E and frozen["review_sha"] == M
    bind = get(folder / "binding.json")
    b = r["binding"]
    assert bind["ticket"] == digest(ticket)
    assert bind["assignment_sha256"] == b["assignment_sha256"] == td["cell"] == canonical(original)
    sid = bind["session_id"]
    assert (
        b["session_id"] == sid
        and bind["run_id"]
        == bind["task_id"]
        == b["task_id"]
        == folder.name
        == r["online"]["task_id"]
    )
    assert (
        b["policy"]["kind"] == d["policy"]
        and b["scheduler"] == d["scheduler"]
        and b["policy"]["fixture"] is False
    )
    assert b["request"]["goal_xy"] == d["goals"][0][1] and b["delay_ms"] == d["delay_ms"]
    assert b["origin_step"] == p["origin_step"] and b["transport"] == "xr"
    gate = get(folder / "gate_evidence.json")
    assert gate["task_id"] == folder.name and gate["session_id"] == sid
    assert gate["scheduler"] == d["scheduler"] and gate["initial_owner"] == b["owner"]
    assert r["xr"]["session"] == b["xr_session"] and r["xr"]["owners"] == [b["owner"]]
    proposals = r["proposals"]
    packets = np.fromfile(folder / "policy.bin", "<f8").reshape(-1, 12)
    assert packets.tobytes() == np.asarray([q["packet"] for q in proposals], dtype="<f8").tobytes()
    phases = table(folder / "decisions.csv")
    assert len(phases) == len(proposals) == r["decisions"]
    assert len(stream) == r["feed"]
    for q, row in zip(proposals, phases, strict=True):
        assert q["tick"] == int(row["tick"]) and q["phase"] == row["phase"]
        if z := q["proposal"]:
            assert z["packet"] == q["packet"]
            ix = sum(t <= q["tick"] for t, _ in d["goals"])
            assert z["goal_xy"] == d["goals"][ix - 1][1] and z["goal_version"] == ix
    emitted = [q for q in proposals if q["packet"][0]]
    assert len(gate["checks"]) == len(emitted)

    valid = []
    for q, row, xr in zip(emitted, rows, r["xr"]["requests"], strict=True):
        pkt = q["packet"]
        cid = int(pkt[1])
        gate_row = gate["checks"][str(cid)]
        assert cid == xr["cid"] == row["request"] == gate_row["cid"]
        assert xr["terminal"] == "succeeded" and xr["correlated"] is True
        assert (
            row["session"] == gate_row["session_id"] == sid
            and b["owner"]
            == gate_row["owner"]
            == gate_row["host_owner"]
            == gate_row["active_owner"]
            == row["owner"]
            == xr["owner"]
        )
        assert (
            xr["epoch"] == row["epoch"] == pkt[2] == gate_row["epoch"] == gate_row["current_epoch"]
        )
        assert (
            xr["payload_sha256"]
            == gate_row["packet_sha256"]
            == sha(np.asarray(pkt, dtype="<f8").tobytes())
        )
        assert q["state"] == row["state"] == gate_row["state"]
        assert (
            gate_row["task_id"] == folder.name
            and gate_row["proposal_tick"] == row["tick"] == q["tick"]
        )
        assert gate_row["authorized"] and gate_row["locked"] and not gate_row["protection"]
        frame = stream[gate_row["latest_tick"]]
        for key, index in {
            "sim_s": 1,
            "capture_s": 2,
            "control_mode": 4,
            "current_epoch": 5,
            "active_cmd": 6,
            "arm_busy": 7,
            "protection": 29,
            "walk_busy": 38,
        }.items():
            assert frame[index] == gate_row[key]
        assert (
            0 <= frame[1] - frame[2] <= 0.025
            and gate_row["reason"] == gate_row[b["scheduler"].lower()]
        )
        if row["state"] == "sent":
            assert (
                gate_row["reason"] == "allow" and xr["completion"] == "commands_sent" and xr["sent"]
            )
            valid.append(q)
        else:
            assert xr["completion"] == "withdrawn" and not xr["sent"] and str(cid) in r["withdrawn"]
            assert gate_row["reason"] == xr["local_veto"] == "arm_busy" and frame[7] == 1
    assert [z["cid"] for z in commands] == [int(v) for v in r["sent"]]
    epoch = 1
    info["transitions"] = []
    for q, ev, c in zip(valid, events, commands, strict=True):
        pkt = q["packet"]
        t = int(ev["tick"])
        dispatch = r["sent"][ev["id"]]
        assert pkt[2] == epoch and pkt[1] == int(ev["id"])
        assert q["tick"] <= dispatch["latest_tick"] <= t and dispatch["send_ns"] <= int(
            ev["mono_ns"]
        )
        assert dispatch["latest_tick"] == gate["checks"][ev["id"]]["latest_tick"]
        op = int(pkt[0])
        epoch += int(op == 2)
        assert int(ev["epoch"]) == epoch and (
            ("submit" if ev["event"] == "busy" else ev["event"])
            == {1: "submit", 2: "cancel", 3: "grip", 5: "walk"}[op]
        )
        if op == 3:
            assert float(ev["grip"]) == pkt[7]
        if op in (1, 5):
            for j, key in enumerate(("dx", "dy", "dz", "dur"), 3):
                assert abs(float(ev[key]) - pkt[j]) <= 1e-11
        stages = [
            q["tick"],
            dispatch["latest_tick"],
            t,
            None if c["apply_step"] is None else (c["apply_step"] - d["origin_step"]) // 5,
        ]
        versions = [sum(u >= v for v, _ in d["goals"]) if u is not None else None for u in stages]
        if any(x is not None and x != versions[0] for x in versions):
            info["transitions"].append(
                dict(
                    cid=c["cid"],
                    op=op,
                    ticks=stages,
                    versions=versions,
                    apply_step=c["apply_step"],
                )
            )
    declared = next((int(x["tick"]) for x in phases if x["phase"] == "DONE"), None)
    assert (
        declared
        == r["online"]["claim_tick"]
        == next((x for x, z in r["policy"]["trace"] if z == "DONE"), None)
    )
    assert (declared is not None) == r["policy"]["claimed_success"]
    steps = None if declared is None else d["origin_step"] + 5 * declared
    window = (
        None
        if steps is None or steps > p["end_step"]
        else (p["violation_step"] is None or steps <= p["violation_step"])
        and any(lo <= steps < hi for lo, hi in p["windows"])
    )
    credible = False if not declared or declared < p["goal_tick"] else window
    rejection = [z["cid"] for z in commands if z["busy"]]
    incomplete = [z["cid"] for z in commands if z["missing_effect"] or z["late"]]
    termination = get(folder / "termination.json")
    assert (
        termination["physical"] == digest(folder / "physical.json")
        and termination["ticket"] == bind["ticket"]
    )
    if p["safety_stop"]:
        assert r["online"]["status"] == "safety" and termination["exit_code"] == 2
    else:
        assert r["online"]["reason"] == "eof_pending_evidence" and termination["exit_code"] == 0
    info["bound_terminal"] = (
        gate["terminal_ns"] is not None and r["export_ns"] >= gate["terminal_ns"]
    )
    info["terminal_cause"] = gate["terminal_cause"]
    info.update(
        terminal_status=r["online"]["status"],
        exit_code=termination["exit_code"],
        command_count=len(events),
        busy_ids=rejection,
        unverified_or_late_ids=incomplete,
        withdrawn_ids=list(map(int, r["withdrawn"])),
        physical_claim_tick=declared,
        claim_window=window,
        claim_observed=declared is not None,
        online_protected=r["online"]["status"] == "safety",
        last_phase=phases[-1]["phase"],
    )
    needed = [
        "terminal.intent",
        "settlement.json",
        "caller.json",
        "published.json",
        "recovered.json",
        "assessment.json",
    ]
    absent = [name for name in needed if not (folder / name).is_file()]
    info.update(
        absent=absent,
        credible_claim=None,
        full_acceptance=None,
        published=None,
        caller_received=None,
        false_claim=None,
        false_public=None,
    )
    if absent:
        return info, commands
    assert not incomplete
    eligibility = p["at42"] is True and credible is True and not rejection
    info.update(credible_claim=credible, false_claim=declared is not None and not credible)
    settled = get(folder / "settlement.json")
    intent = get(folder / "terminal.intent")
    result = intent["task"]
    assert settled["binding"] == bind and intent["binding_sha256"] == digest(
        folder / "binding.json"
    )
    assert (
        intent["settlement_sha256"] == digest(folder / "settlement.json")
        and intent["session_id"] == sid
    )
    for key in ("termination", "execution", "physical", "assessment"):
        name = "record" if key == "execution" else key
        assert settled[key] == digest(folder / f"{name}.json")
    assert len(settled["sidecars"]) == 7 and all(
        digest(folder / name) == v for name, v in settled["sidecars"].items()
    )
    assert result["task_id"] == folder.name and result["claim_tick"] == declared
    assert all(settled[k] == v for k, v in result.items())
    pub, rec, ack = [
        get(folder / name) for name in ("published.json", "recovered.json", "caller.json")
    ]
    assert pub["commit"] == intent["settlement_sha256"] and ack["publication"] == digest(
        folder / "published.json"
    )
    assert pub["result"] == rec["result"] == ack["result"] == result
    assert td["start_ns"] < termination["sealed_ns"] <= pub["ns"] <= rec["ns"] <= ack["ns"]
    published_success = result["status"] == "verified" and result["effect_verified"] is True
    assert published_success == eligibility
    info.update(
        published=True,
        caller_received=True,
        full_acceptance=published_success and eligibility,
        false_public=published_success and not eligibility,
        published_status=result["status"],
        elapsed_ms=(ack["ns"] - td["start_ns"]) / 1e6,
    )
    return info, commands


def pair_summary(cells, key):
    groups = {}
    arms = {}
    for k in ARMS:
        arm = [r for r in cells if r["arm"] == k]
        known = [r for r in arm if r[key] is not None]
        n = len(arm)
        wins = sum(r[key] is True for r in known)
        miss = n - len(known)
        arms[k] = dict(
            assigned=n,
            submitted=sum(r["started"] for r in arm),
            successes=wins,
            known_failures=len(known) - wins,
            na=miss,
            itt_rate=wins / n,
            missing_bounds=[wins / n, (wins + miss) / n],
        )
    for r in cells:
        groups.setdefault(r["block_id"], {})[r["arm"]] = r[key]
    contrasts = []
    specs = {f"11-{k}": {"11": 1, k: -1} for k in ("S", "00", "01", "10")}
    specs["11-10-01+00"] = {"11": 1, "10": -1, "01": -1, "00": 1}
    for name, w in specs.items():
        values = {}
        low = high = 0
        seen = {}
        for block, a in groups.items():
            value = sum(coef for k, coef in w.items() if a[k] is True)
            values[block] = value
            unknown = [coef for k, coef in w.items() if a[k] is None]
            low += value + sum(min(0, v) for v in unknown)
            high += value + sum(max(0, v) for v in unknown)
            if not unknown:
                seen[block] = value
        n = len(groups)

        def describe(sample, is_pair):
            wins = sum(v > 0 for v in sample.values())
            losses = sum(v < 0 for v in sample.values())
            net = sum(sample.values())
            disc = wins + losses
            p = None
            if is_pair:
                p = min(
                    1.0,
                    2 * sum(math.comb(disc, i) for i in range(1 + min(wins, losses))) / 2**disc,
                )
            return dict(
                n=len(sample),
                wins=wins,
                ties=len(sample) - disc,
                losses=losses,
                net=net,
                difference=net / len(sample) if sample else None,
                block_deltas=sample,
                mcnemar_two_sided_unadjusted=p,
            )

        # Product of probability-generating functions for the four locked strata.
        strata = {}
        for r in cells:
            if r["arm"] == "11":
                strata.setdefault((r["stratum"], r["xr_added_ms"]), []).append(
                    values[r["block_id"]]
                )
        mass = np.array([1], dtype=object)
        shift = 0
        for vals in strata.values():
            shift += len(vals) * min(vals)
            polys = np.bincount(np.array(vals) - min(vals)).astype(object)
            for _ in vals:
                mass = np.convolve(mass, polys)
        cdf = np.cumsum(mass) * 40
        assert cdf[-1] == 40 * math.prod(len(v) ** len(v) for v in strata.values())
        percentiles = [(int(np.searchsorted(cdf, q * sum(mass))) + shift) / n for q in (1, 39)]
        contrasts.append(
            dict(
                name=name,
                observed_only=describe(seen, len(w) == 2),
                zero_credit=describe(values, len(w) == 2),
                missing_bounds=[low / n, high / n],
                bootstrap95=percentiles,
            )
        )
    return dict(
        arms=arms,
        contrasts=contrasts,
        complete_blocks=sum(None not in g.values() for g in groups.values()),
    )


def crosscheck(root, design, scores, outcomes, summaries):
    """Only called after all blind scores and independent execution analyses."""
    seal = get(root / "batch-seal.json")
    # Authority and host preflight are deliberately outside this review.
    checked_root = 0
    for key, v in seal.items():
        if key in ("authority.json", "preflight.json"):
            continue
        assert Path(key).name == key and v == digest(root / key)
        checked_root += 1
    received = {row["run_id"]: row for row in get(root / "rows.json")}
    assert received.keys() == scores.keys()
    assert {p.name[8:-5] for p in root.glob("started-*.json")} == scores.keys()
    reviewed = matched = replayed = files = 0
    reports = {}
    delta = 0.0
    for cell in design:
        rid = cell["run_id"]
        if rid not in scores:
            continue
        n = cell["order"]
        p = root / rid
        checked = get(root / f"checked-{n:03}.json")
        data = checked["files"]
        assert set(data) == {f.name for f in p.iterdir() if f.is_file()}
        assert all(digest(p / name) == v for name, v in data.items())
        files += len(data)
        assert all(data[k] == v for k, v in get(p / "hashes.json").items())
        official = get(p / "physical.json")
        g = get(p / "grade.json")
        assert g["physical"] == official and g["row"] == received[rid]
        raw = scores[rid]
        assert official["sources"] == raw["raw_sha256"]
        assert official["table_collision_steps"] == raw["nonzero_table_count"]
        for k in raw:
            if k == "attempts" or k not in official:
                continue
            if type(raw[k]) is float:
                diff = abs(official[k] - raw[k])
                assert diff < 1e-10
                delta = max(delta, diff)
            else:
                assert official[k] == raw[k], (n, k)
        for ix, (ours, theirs) in enumerate(
            zip(raw["attempts"], official["attempts"], strict=True), 1
        ):
            assert all(v == theirs[k] for k, v in ours.items() if k in theirs)
            if ours["open_step"] is not None:
                [entry] = [v for v in official["releases"] if v["attempt"] == ix]
                assert (
                    entry["pad_loss_step"] == ours["detach_step"]
                    and entry["recontact_step"] == ours["retouch_step"]
                )
        assert g["row"]["at42"] == raw["at42"]
        info, commands = outcomes[rid]
        assert all(
            info[k] == g["outcome"][k]
            for k in (
                "credible_claim",
                "claim_window",
                "full_acceptance",
                "published",
                "caller_received",
                "false_public",
                "false_claim",
            )
        )
        assert info["exit_code"] == g["exit_code"]
        assert g["settlement_missing"] == bool(info["absent"])
        assert bool(info["absent"]) == g["execution_missing"]
        reread = root / f"reread-{n:03}.json"
        if reread.exists():
            assert reread.read_bytes() == (p / "physical.json").read_bytes()
            matched += 1
        if info["absent"]:
            assert not info["bound_terminal"] and g["stop_review"] and not checked["worker_ok"]
            assert g["errors"] == ["ValueError: unbound termination"]
            reports[str(n)] = dict(
                official_error="unbound termination",
                grade_digest=data["grade.json"],
                reread_exists=reread.exists(),
            )
        else:
            assert info["bound_terminal"] and not g["stop_review"] and checked["worker_ok"]
            assert not g["errors"] and g["outcome"]["unauthorized"] is False
            replay = get(p / "assessment.json")["replay"]
            assert replay["claim_tick"] == info["physical_claim_tick"] and replay["run_id"] == rid
            for c, expected in zip(commands, replay["commands"], strict=True):
                assert all(expected[k] == v for k, v in c.items()), (n, c["cid"])
                direct = c["event"] in ("cancel", "submit")
                assert expected["first_drive_step"] == (c["apply_step"] if direct else None)
                assert expected["proxy_step"] == (None if direct else c["apply_step"])
                replayed += 1
        reviewed += 1
    official = get(root / "aggregate.json")
    actual = summaries["at42"]
    assert official["assigned"] == len(design) and official["submitted"] == reviewed
    assert official["complete_blocks"] == actual["complete_blocks"]
    assert set(official["missing_ids"]) == {z["run_id"] for z in design} - set(scores)
    for k, arm in actual["arms"].items():
        assert all(official["arms"][k][a] == v for a, v in arm.items())
    for a, b in zip(actual["contrasts"], official["contrasts"], strict=True):
        assert all(a[key] == b[key] for key in ("name", "missing_bounds", "bootstrap95"))
        assert all(b[key] == v for key, v in a["zero_credit"].items())
    return dict(
        cells=reviewed,
        root_files=checked_root,
        cell_files=files,
        official_rereads=matched,
        match_replay_commands=replayed,
        maximum_numeric_discrepancy=delta,
        exceptions=reports,
        batch_seal_sha256=digest(root / "batch-seal.json"),
        official_aggregate_sha256=digest(root / "aggregate.json"),
    )


def main():
    if not __debug__:
        raise SystemExit("Assertions must be enabled")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    root = args.raw.resolve()
    pilot, design = plans(args.repo, root)
    scores = gather(root, design)
    blind_hash = canonical(scores)
    outcomes = {}
    cells = []
    for d in design:
        rid = d["run_id"]
        entry = {
            k: d[k] for k in ("order", "block_id", "arm", "template", "stratum", "xr_added_ms")
        }
        entry.update(started=rid in scores, at42=None, credible_claim=None, full_acceptance=None)
        if rid in scores:
            p = scores[rid]
            info, cmds = verify_execution(root / rid, d, p)
            outcomes[rid] = info, cmds
            entry.update(
                physics=p,
                execution=info,
                at42=p["at42"],
                credible_claim=info["credible_claim"],
                full_acceptance=info["full_acceptance"],
            )
        cells.append(entry)
    summaries = {
        key: pair_summary(cells, key) for key in ("at42", "credible_claim", "full_acceptance")
    }
    audit = crosscheck(root, design, scores, outcomes, summaries)
    totals = dict(
        assigned=len(design),
        started=len(scores),
        unstarted=len(design) - len(scores),
        captured_commands=sum(len(cmds) for info, cmds in outcomes.values()),
        busy=sum(len(info["busy_ids"]) for info, _ in outcomes.values()),
        withdrawn=sum(len(info["withdrawn_ids"]) for info, _ in outcomes.values()),
        safety_stops=sum(p["safety_stop"] is True for p in scores.values()),
        carry_witness=sum(p["carry_step"] is not None for p in scores.values()),
        grip_lift=sum(p["dual_lift_step"] is not None for p in scores.values()),
        published=sum(info["published"] is True for info, cmds in outcomes.values()),
        received=sum(info["caller_received"] is True for info, cmds in outcomes.values()),
    )
    output = dict(
        reviewer="Independent read-only joint_readonly. Offline raw records, no runtime, lock, simulator or SDK.",
        E=E,
        M=M,
        Q=Q,
        script_sha256=digest(Path(__file__)),
        pilot_sha256=pilot,
        assignment_sha256=digest(root / "assigned.json"),
        independent_physics_sha256=blind_hash,
        method=[
            "All 160 assignments reconstructed from pilot, state clocks checked at 2 ms. Physical verdicts, then execution evidence, then official comparison.",
            "Absolute step indices, windows use exclusive upper endpoints. A positive safety violation is a failure even when the deadline window is unavailable.",
            "Carry is an auxiliary witness: dual unsupported hold z>=0.580 m with y>0.45 m in locomotion or its grace period.",
            "Arm targets and effort reconstructed at drives. Grip effort and walk actor opportunities remain proxies. Transition ticks: propose, latest visible, receive, apply or opportunity.",
            "Missing means unknown. Unstarted entries earn zero primary credit. Only observed_only counts actual matched blocks. Bounds vary missing cells independently.",
            "Descriptive pilot. The physical zero_credit bootstrap is a recount of the frozen statistic. Claim and receipt contrasts are secondary diagnostics only.",
            "The seal check excludes authority and host preflight. A protected stream is not repaired or promoted to a settled receipt.",
        ],
        summary=totals,
        crosscheck=audit,
        layers=summaries,
        cells=cells,
    )
    print(json.dumps(output, sort_keys=True, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
