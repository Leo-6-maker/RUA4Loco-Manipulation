"""Read-only G3 per-assignment checks. No acceptance authority or live I/O."""

import csv
import json
import math
import struct

from .. import judge, payload
from .intake import (
    CASES,
    F7_REASON,
    F8_REASON,
    FORK,
    GOAL,
    MATRIX,
    ORIGIN,
    ROOT,
    digest,
    load,
    require,
    same,
    settings,
    sha,
)
from .parity import BINARY, HEADER, segment_hashes

CUTOFF = ORIGIN + 21000


def window(states, end):
    """Absolute end exclusive. Missing is unknown, independent of the later outcome."""
    if end is None or end - 100 < ORIGIN or end > len(states):
        return None
    prior = states[ORIGIN : end - 100]
    rows = states[end - 100 : end]
    return any(s[59] == 3 and s[61] == 0 and s[51] >= 0.580 for s in prior) and all(
        s[0] == k
        and int(s[61]) & 4
        and s[59] == 0
        and math.dist(s[49:51], GOAL) <= 0.015
        and math.hypot(*s[56:59]) < 0.015
        for k, s in enumerate(rows, end - 100)
    )


def classify(case, states, score, agent):
    """Classify from observable physical facts before joining the assignment label."""
    tick = agent["done_tick"]
    require(type(tick) is int, "missing terminal tick")
    step = ORIGIN + 5 * tick
    claimed = agent["claimed_success"] is True
    claim = window(states, step) if claimed and 0 <= tick <= 4200 else None
    at42 = window(states, CUTOFF)
    hold = score["hold_step"]
    clean = (
        score["origin_step"] == ORIGIN
        and score["safe"]
        and score["control_ok"]
        and score["clean_end"]
        and not score["safety_stop"]
        and not agent["safety_stopped"]
        and not any(s[63] > 100 for s in states[ORIGIN:])
    )
    category = "unconfirmed"
    if (
        clean
        and claimed
        and not agent["aborted"]
        and agent["final_phase"] == "DONE"
        and hold is None
        and claim is True
        and at42 is True
        and score["at42"] is True
    ):
        category = "delivery"
    if (
        clean
        and not claimed
        and agent["aborted"]
        and agent["final_phase"] == "ABORTED"
        and hold == step
        and ORIGIN <= step < CUTOFF
        and len(states) == step + 120
        and score["hold_frames"] == 120
        and at42 is None
        and all(s[2] == 3 for s in states[step:])
    ):
        refusals = [d for d in agent["decisions"] if d["point"] == "refusal"]
        require(
            len(refusals) == 1
            and refusals[0]["tick"] == tick
            and refusals[0]["choice"] == "abort_hold"
            and refusals[0]["reason"] == agent["abort_reason"],
            "unbound refusal",
        )
        d = refusals[0]
        floor = next((int(s[0]) for s in states[ORIGIN:] if int(s[61]) & 2), None)
        if (
            d["reason"] == F8_REASON
            and floor is not None
            and floor <= step
            and all(s[61] == 2 and s[59] == 0 for s in states[step:])
        ):
            category = "floor_refusal"
        if (
            d["reason"] == F7_REASON
            and tick == 3137
            and step == FORK
            and floor is None
            and d["t_rem_s"] == (4200 - tick) / 100 == 10.63
            and d["t_need"] == 10.8
            and all(s[61] == 4 and s[59] == 0 for s in states[step:])
        ):
            category = "time_refusal"
    recovery = any(
        d["point"] == "D3_recover_b"
        and d["choice"] == "attempt_regrasp_b"
        and d["tick"] == 2409
        and d["t_need"] == 10.8
        and d["t_rem_s"] == 17.91
        for d in agent["decisions"]
    )
    return dict(
        category=category,
        at42=at42,
        claim_window=claim,
        claim_tick=tick if claimed else None,
        terminal_tick=tick,
        recovery=recovery,
        clean=clean,
        hold_step=hold,
        accepted=category == CASES[case] and (case != "F2" or recovery),
    )


def deadline(proposed, written, received, applied):
    require(
        all(type(i) is int and i >= 0 for i in (proposed, written, received, applied)),
        "incomplete application timeline",
    )
    return dict(
        proposal_late=proposed >= 4200,
        write_late=written >= 4200,
        receipt_late=received >= CUTOFF,
        application_late=applied >= CUTOFF,
    )


def command_evidence(folder, data, score, route, session, states):
    feed = judge._rows(folder, "feed.bin", BINARY["feed.bin"])
    policy = judge._rows(folder, "policy.bin", BINARY["policy.bin"])
    decisions = judge._read_csv(folder, "decisions.csv", tuple(HEADER["decisions.csv"]))
    commands = []
    expected_epoch = 1
    for i, (row, p, d) in enumerate(zip(feed, policy, decisions, strict=True)):
        k = ORIGIN + 5 * i
        s = states[k]
        require(
            int(d["tick"]) == i == row[0]
            and d["phase"]
            and row[52] == int(d["arrival_ns"]) <= int(d["decision_ns"])
            and row[5] == expected_epoch
            and row[3] <= row[52]
            and row[1] == row[2] == s[1]
            and row[29] == 0
            and row[28] == s[4]
            and row[18:24] == s[27:33]
            and row[8:11] == s[15:18]
            and row[15:18] == s[8:11]
            and row[30:33] == s[49:52]
            and row[33:36] == s[56:59]
            and row[36] == s[59]
            and row[37] == s[61]
            and row[48:52] == s[52:56],
            "incomplete or non-oracle stream",
        )
        require(p[8] == 0, "unexpected credential")
        if p[0]:
            require(
                p[0] in range(1, 6)
                and p[1].is_integer()
                and p[2] == row[5]
                and row[4] == 2
                and row[1] - row[2] <= 0.025,
                "bad proposal",
            )
            if p[0] in (1, 3, 4):
                require(
                    row[28] == 15
                    and not row[38]
                    and row[45] >= 55
                    and row[43] < 0.035
                    and abs(row[41]) < 0.08,
                    "stance gate",
                )
            expected_epoch += int(p[0] in (2, 4))
            commands.append((i, p, int(d["decision_ns"])))
    require(
        len(feed) == data["feed"] == data["decisions"] == (len(states) - ORIGIN + 4) // 5,
        "incomplete timeline",
    )
    result = data["agent"]
    phase = "DONE" if result["claimed_success"] else "ABORTED"
    terminal = next((int(d["tick"]) for d in decisions if d["phase"] == phase), None)
    require(terminal == result["done_tick"], "phase / claim mismatch")
    ledger = data["ledger"]
    ids = [int(p[1]) for _, p, _ in commands]
    require(
        ids
        and ids == sorted(set(ids)) == list(map(int, data["sent"]))
        and not data["extra"]
        and not data["revocation"],
        "duplicate, unresolved or extra",
    )
    events = judge._read_csv(folder, "events.csv", judge.EVENTS)
    xr = data["xr"]
    require(bool(xr) == (route == "xr"), "wrong transport")
    if xr:
        require(len(xr["owners"]) == 1 and len(xr["requests"]) == len(ids), "XR session mismatch")
    owner = xr["owners"][0] if xr else route
    clocks = []
    for j, ((tick, p, decided), receipt, app, event) in enumerate(
        zip(commands, ledger, score["applications"], events, strict=True)
    ):
        cid = ids[j]
        sent = data["sent"][str(cid)]
        op = int(p[0])
        require(
            payload.agrees(p, event)
            and app["accepted"]
            and app["id"] == receipt["request"] == cid
            and app["event"] == receipt["op"]
            and app["epoch"] == p[2] + int(op in (2, 4))
            and receipt["epoch"] == p[2]
            and receipt["owner"] == owner
            and (route == "reference" or receipt["session"] == session)
            and receipt["tick"] == tick == sent["latest_tick"] == app["tick"]
            and decided <= sent["send_ns"] <= sent["end_ns"]
            and sent["send_ns"] <= app["mono_ns"]
            and receipt["digest"] == sha(json.dumps(list(p)).encode())
            and app["apply_step"] >= app["step"]
            and (
                route == "reference"
                or decided
                <= receipt["pending_ns"]
                <= sent["send_ns"]
                <= sent["end_ns"]
                <= receipt["terminal_ns"]
            )
            and receipt["received"] is True
            and receipt["state"] == "sent"
            and same(receipt["application"], app)
            and app["level"] in ("drive", "inferred"),
            "unbound command or receipt",
        )
        if xr:
            rpc = xr["requests"][j]
            require(
                rpc["request_id"] == f"r35b-{xr['session']}-{cid}"
                and rpc["cid"] == cid
                and rpc["owner"] == owner
                and rpc["epoch"] == p[2]
                and rpc["attempted"]
                and rpc["sent"]
                and rpc["payload_sha256"] == sha(struct.pack("<12d", *p))
                and rpc["correlated"]
                and rpc["terminal"] == "succeeded"
                and rpc["completion"] == "commands_sent"
                and rpc["states"][-1] == "succeeded"
                and not rpc["err_code"],
                "XR mismatch",
            )
        flags = deadline(tick, sent["latest_tick"], app["step"], app["apply_step"])
        clocks.append(
            dict(
                cid=cid,
                op=op,
                proposal=tick,
                write=sent["latest_tick"],
                received=app["step"],
                applied=app["apply_step"],
                level=app["level"],
                **flags,
            )
        )
    return clocks


def canonical(value):
    return sha(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode())


def receipt_hash(data):
    fields = "session request owner epoch op digest tick pending_ns terminal_ns state".split()
    ledger = [{key: row[key] for key in fields} for row in data["ledger"]]
    # The live session has integer keys. Restore numeric sort order before hashing.
    sent = {int(key): value for key, value in data["sent"].items()}
    return canonical([ledger, sent, data["revocation"], data["xr"], data["score"]["applications"]])


def synchronous_gate(binding, final, data):
    """The G3 reference comparison excludes every candidate ARM veto."""
    gates = final["admission"]
    require(
        binding["scheduler"] == "R0"
        and binding["async_rt"] is False
        and not final["withdrawals"]
        and not final["fence_evidence"]
        and not data["revocation"]
        and gates
        and gates.keys() == data["sent"].keys(),
        "outside common synchronous schedule",
    )
    for cid, event in data["sent"].items():
        g = gates[cid]
        require(
            g["owner"] == binding["owner"]
            and g["proposal_tick"] == g["latest_tick"] == event["latest_tick"]
            and g["frame_advance_ms"] == 0
            and g["sensor_age_ms"] == 0
            and g["latest_wall_age_ms"] >= 0
            and g["wait_start_ns"] <= g["wait_end_ns"] <= g["gate_ns"] <= event["send_ns"],
            "write gate clock, authority or sensor mismatch",
        )
    require(
        all(gates[str(row["request"])]["epoch"] == row["epoch"] for row in data["ledger"]),
        "write gate epoch",
    )


def public_binding(folder, data, score, cell):
    binding = load(folder / "binding.json")
    final = load(folder / "settlement.json")
    synchronous_gate(binding, final, data)
    task = data["task"]
    require(
        same(final["binding"], binding)
        and final["task_id"]
        == binding["task_id"]
        == binding["run_id"]
        == task["task_id"]
        == folder.name
        == cell["run_id"]
        and binding["origin_step"] == ORIGIN
        and binding["goal_sha256"] == score["goal_sha256"]
        and binding["session_id"]
        and all(final[k] == task[k] for k in ("status", "reason", "claim_tick")),
        "bad settlement",
    )
    request = dict(
        task_id=folder.name,
        station="B",
        object_id="target_cube",
        goal_xy=GOAL,
        deadline_s=42.0,
        max_retries=3,
    )
    require(
        binding["request_sha256"] == canonical(request)
        and binding["transport"] == cell["transport"]
        and binding["async_rt"] is False
        and binding["delay_ms"] == 0
        and binding["protocol"] == "B1.3-v1/R34"
        and binding["policy"] == "H1+G1"
        and binding["plant_sha256"]
        == "0d555f7018d9fa3fbcfabefd4835b76a63a52766384650cc385eaa91c26a7464"
        and binding["judge_sha256"] == digest(ROOT / "research/r35b/judge.py")
        and binding["policy_sha256"] == digest(ROOT / "research/r34/policies34.py")
        and binding["common_sha256"] == digest(ROOT / "research/r34/common34.py")
        and binding["owner"] == (data["xr"]["owners"][0] if data["xr"] else "direct")
        and binding["transport_id"]
        == (data["xr"]["session"] if data["xr"] else binding["session_id"])
        and (not data["xr"] or data["xr"]["child_rc"] == 0)
        and final["exit_code"] == 0
        and final["effect_verified"] == task["effect_verified"],
        "wrong request, policy, task or transport",
    )
    decisions = judge._read_csv(folder, "decisions.csv", tuple(HEADER["decisions.csv"]))
    policy = judge._rows(folder, "policy.bin", BINARY["policy.bin"])
    sources = {
        name: digest(folder / name)
        for name in ("states.bin", "ticks.bin", "events.csv", "markers.csv", "binding.json")
    }
    sources["feed"] = digest(folder / "feed.bin")
    sources["decisions"] = canonical(
        [
            (int(d["tick"]), int(d["arrival_ns"]), int(d["decision_ns"]), d["phase"], p)
            for d, p in zip(decisions, policy, strict=True)
        ]
    )
    require(
        same(final["sources"], sources) and final["receipt_digest"] == receipt_hash(data),
        "settlement evidence changed",
    )
    return binding["session_id"]


def audit(folder, cell, review, reference):
    require(not folder.is_symlink() and folder.name == cell["run_id"], "wrong run")
    route = cell["transport"]
    hashes = load(folder / "hashes.json")
    needed = {*BINARY, *HEADER, "inputs.json", "result.json", "disturbances.txt"}
    if route != "reference":
        needed.update(("binding.json", "settlement.json"))
    require(needed <= set(hashes), "missing files")
    for name, h in hashes.items():
        require(
            name and "/" not in name and "\\" not in name and digest(folder / name) == h,
            "run digest mismatch",
        )
    # Truth scoring first, before loading any labels or policy outcomes.
    score = judge.score(folder, GOAL)
    states = judge._rows(folder, "states.bin", judge.STATE)
    inputs = load(folder / "inputs.json")
    require(
        all(inputs[k] == v for k, v in cell.items())
        and inputs["sha"] == review["integration_sha"]
        and same(inputs["fixed"], settings())
        and inputs["dirty"] is False
        and inputs["review_sha256"] == canonical(review)
        and inputs["assets"]["testbed34"]
        == "0d555f7018d9fa3fbcfabefd4835b76a63a52766384650cc385eaa91c26a7464"
        and inputs["assets"]["scene_two_station.xml"]
        == digest(ROOT / "research/r34/scenes/scene_two_station.xml")
        and inputs["scheduler"] == "R0"
        and inputs["matrix_sha256"] == digest(MATRIX)
        and inputs["dist"] == digest(folder / "disturbances.txt") == cell["script_sha256"]
        and inputs["judge"] == digest(ROOT / "research/r35b/judge.py"),
        "input mismatch",
    )
    data = load(folder / "result.json")
    require(
        data["run_id"] == folder.name
        and data["started"]
        and data["exit_code"] == 0
        and not data["errors"]
        and data["receipts_ok"]
        and same(data["score"], score),
        "failed or misattributed execution",
    )
    agent = data["agent"]
    require(
        (agent["arm"], agent["skill"], agent["decision"]) == ("H1", "G1", "H"), "wrong controller"
    )
    result = classify(cell["family"], states, score, agent)
    session = folder.name if route == "reference" else public_binding(folder, data, score, cell)
    if route != "reference":
        from ..b13_evidence import verify_public

        verify_public(folder, data, score, cell)
    clocks = command_evidence(folder, data, score, route, session, states)
    late = [
        c["cid"]
        for c in clocks
        if c["op"] in (1, 3, 4, 5) and any(c[k] for k in c if k.endswith("_late"))
    ]
    if route != "reference":
        task = data["task"]
        delivered = result["category"] == "delivery"
        require(
            task["status"] == ("verified" if delivered else "refused")
            and task["claim_tick"] == result["claim_tick"]
            and (task["effect_verified"] is True) == delivered
            and (delivered or task["reason"] == agent["abort_reason"]),
            "false public claim",
        )
    if cell["family"] == "F7":
        anchors = segment_hashes(folder)
        require(anchors == reference, "unmatched A/B slices")
    else:
        with (ROOT / "reports/r35b/raw_audit.csv").open() as f:
            baseline = next(
                r for r in csv.DictReader(f) if r["run_id"] == f"sync_{cell['family']}_reference"
            )
        anchors = {"states": sha(b"".join(judge.STATE.pack(*s)[:504] for s in states[ORIGIN:]))}
        require(
            anchors["states"] == baseline["physical_sha256"], "synchronous historical divergence"
        )
    result.update(
        accepted=result["accepted"] and not late,
        session=session,
        commands=clocks,
        late=late,
        anchors=anchors,
        seal=digest(folder / "hashes.json"),
    )
    return result
