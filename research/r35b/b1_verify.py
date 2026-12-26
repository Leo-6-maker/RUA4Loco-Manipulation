"""Recheck the frozen R35-B G2 matrix and B1 historical projections.

Run python3 -I -B research/r35b/b1_verify.py from any working directory.
No Git, package imports, physical archives, or control-side calls are needed.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import struct
import sys
from itertools import combinations, groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
G2 = "3e1ef948f1b02eaeb658642f348551ee163fccc4"
G2_LOCK = "efc9922e1dbf5ea1d1adb4194be94be256ddc4f259309ceeac25d62221b09e95"
B1_LOCK = "a78edcd9347d0728bb6c96dfbd2a8b8e592a8a622a21b6b74eabbde76e024138"
GOAL = (0.425, 0.900)
GOAL_SHA = hashlib.sha256(struct.pack("<2d", *GOAL)).hexdigest()
START = 5750
OPS = ("", "submit", "cancel", "grip", "release", "walk")
CARRY = "INIT_CHECK_A OPEN_GRIP PRE_GRASP DESCEND_GRASP CLOSE_GRIP LIFT WALK_EXEC".split()
PLACE = "CHECK_ALIGN_B PRE_PLACE DESCEND_PLACE RELEASE RETRACT VERIFY_TERMINAL".split()
RETRY = "REGRASP_B_OPEN REGRASP_B_PRE REGRASP_B_DESCEND REGRASP_B_CLOSE REGRASP_B_LIFT".split()


def require(ok, label):
    if not ok:
        raise ValueError(label)


def text(p):
    # All published inputs are UTF-8 text with LF Git blobs.
    return p.read_text(encoding="utf8")


def check_hash(p, expected):
    require(hashlib.sha256(text(p).encode()).hexdigest() == expected, f"frozen digest {p.name}")


def load(root=ROOT):
    g = root / "reports/r35b"
    b = g / "b1/history"
    check_hash(g / "manifest.json", G2_LOCK)
    check_hash(b / "manifest.json", B1_LOCK)
    manifest = json.loads(text(g / "manifest.json"))
    supplement = json.loads(text(b / "manifest.json"))
    require(
        supplement["g2"] == G2
        and supplement["g2_manifest"] == G2_LOCK
        and tuple(supplement["world_xy_m"]) == GOAL,
        "revision or goal",
    )
    p = "research/r35b/matrix.json"
    check_hash(root / p, manifest["sha256"][p])
    result = {"matrix": json.loads(text(root / p)), "manifest": manifest}
    for folder, files in ((g, manifest["summaries"]), (b, supplement["files"])):
        for file, digest in files.items():
            check_hash(folder / file, digest)
            if file.endswith(".csv"):
                result[file[:-4]] = list(csv.DictReader(io.StringIO(text(folder / file))))
    result["events"] = [json.loads(line) for line in text(g / "events.jsonl").splitlines()]
    return result


def index(rows, keys):
    parts = [(k, list(rs)) for k, rs in groupby(rows, lambda x: x["run_id"])]
    require([k for k, _ in parts] == keys, "missing, reordered or repeated run")
    return dict(parts)


def window(rows, end, prior):
    require(
        [int(x["step"]) for x in rows] == list(range(end - 100, end)), "incomplete 100-step window"
    )
    require(START <= prior < end - 100, "missing earlier lift")
    errors = []
    speeds = []
    for r in rows:
        x, y, z, vx, vy, vz = (float(r[k]) for k in ("x", "y", "z", "vx", "vy", "vz"))
        require(all(map(math.isfinite, (x, y, z, vx, vy, vz))), "nonfinite physical data")
        require(int(r["support"]) & 4 and int(r["pads"]) == 0, "B support or pad contact")
        errors.append(1000 * math.hypot(x - GOAL[0], y - GOAL[1]))
        speeds.append(1000 * math.sqrt(vx * vx + vy * vy + vz * vz))
    return max(errors), max(speeds)


def validate_windows(r, s, raw, frames, tail):
    lift, *rest = frames
    prior = int(lift["step"])
    require(
        lift["window"] == "lift"
        and lift["pads"] == "3"
        and lift["support"] == "0"
        and 0.580 <= float(lift["z"]) < math.inf
        and lift["step"] == s["first_lift_step"] == raw["first_carried"] == r["dual_lift_step"],
        "simultaneous lift",
    )
    require(
        s["post_frames"] == r["post_frames"]
        and r["safe"] == r["clean_end"] == r["control_ok"] == "1"
        and s["exit_code"] == r["exit_code"] == r["safety_stop"] == r["post_cutoff_actions"] == "0"
        and r["unsafe_step"] == s["first_unsafe_step"] == "",
        "protection or incomplete end",
    )
    require(
        s["original_claim"] == r["claimed"] and s["claim_tick"] == r["claim_tick"], "claim identity"
    )
    if r["condition"] != "delivery":
        require(
            not rest
            and not tail
            and int(r["post_frames"]) < 20900
            and r["claimed"] == "0"
            and not any(
                (s["claim_trusted"], s["full_acceptance"], r["claim_tick"], r["at42"], s["at42"])
            ),
            "short episode must remain NA",
        )
        return
    tick = int(r["claim_tick"])
    require(
        20 <= tick <= 4200 and int(s["post_frames"]) >= 21000 and r["claimed"] == "1", "claim tick"
    )
    require(
        [x["window"] for x in rest] == ["claim"] * 100 + ["tail"] * 100, "missing claim/tail frame"
    )
    for name, end, rows in (
        ("claim", START + 5 * tick, rest[:100]),
        ("deadline", START + 21000, rest[100:]),
    ):
        xy, speed = window(rows, end, prior)
        require(xy <= 15 and speed < 15, f"{name} stability")
    require(
        r["at42"] == s["at42"] == s["claim_trusted"] == "1" and raw["at42"] == "True",
        "window verdict",
    )
    for w, x in zip(tail, rest[100:], strict=True):
        require(all(w[k] == x[k] for k in ("step", "pads", "support")), "G2 tail step")
        err, vel = (
            math.dist((float(x["x"]), float(x["y"])), GOAL),
            math.hypot(*(float(x[i]) for i in ("vx", "vy", "vz"))),
        )
        require(
            abs(float(w["xy_mm"]) - 1000 * err) < 1e-9
            and abs(float(w["speed_mm_s"]) - 1000 * vel) < 1e-9,
            "G2 tail values",
        )


def transitions(r, events):
    common = CARRY
    condition = r["condition"]
    if condition == "floor":
        expected = common + ["RECOVER_WAIT_DROP", "ABORTED"]
    elif condition == "delivery":
        expected = common + PLACE + (RETRY + PLACE if r["family"] == "F2" else []) + ["DONE"]
    else:
        expected = common
    require([e["reason"] for e in events if e["event"] == "phase"] == expected, "phase sequence")
    claims = [e for e in events if e["event"] == "claim"]
    if condition == "delivery":
        require(
            len(claims) == 1
            and claims[0]["tick"] == events[-1]["tick"] == int(r["claim_tick"])
            and claims[0]["phase"] == "DONE"
            and claims[0]["reason"] == r["status"],
            "claim event",
        )
    else:
        require(not claims, "unexpected claim")
    allowed = {"command", "phase", "claim"}
    if condition == "revoke":
        allowed.update(("cancel", "settled", "old_worker"))
    require(all(e["event"] in allowed for e in events), "unexpected event")


def revoke(r, events, calls):
    (denial,) = [e for e in events if e["event"] == "old_worker"]
    (cancel,) = [e for e in events if e["event"] == "cancel"]
    (settled,) = [e for e in events if e["event"] == "settled"]
    proof = denial["denial_rpc"]
    tick = denial["tick"]
    cid = denial["request_id"]
    require(
        r["status"] == "cancelled"
        and tick == int(r["revoke_tick"]) == cancel["tick"] >= 1050
        and proof["cid"] == cid
        and proof["err_code"] == denial["reason"] == "PERMISSION_DENIED"
        and proof["sent"] is False
        and proof["attempted"] is False
        and r["denied_writes"] == "0"
        and not denial["in_flight_at_fence"],
        "denied write or missing fence proof",
    )
    require(
        denial["new_owner"] != denial["old_owner"] == proof["owner"]
        and all(
            c["request_id"] != cid
            and c["owner"] == denial["old_owner" if c["tick"] < tick else "new_owner"]
            for c in calls
        )
        and denial["prior_ids"] == [c["request_id"] for c in calls[:-2]],
        "revoked ID or owner",
    )
    end = calls[-2:]
    detail = settled["detail"]
    require(
        [c["op"] for c in end] == [2, 4]
        and [c["tick"] for c in end] == [tick, settled["tick"]]
        and end[0]["applied_step"]
        == int(r["cancel_step"])
        < int(r["settled_step"])
        <= settled["sim_step"]
        <= int(r["hold_step"])
        and r["stand_ok"] == "1"
        and detail["steps"] >= 55
        and int(r["pre_hold_settled_steps"]) >= 55
        and detail["feet"] == 15
        and not detail["busy"]
        and detail["speed"] < 0.035
        and abs(detail["yaw_rate"]) < 0.08,
        "cancel/settle/release evidence",
    )
    return cid


def command_chain(r, s, events, clocks):
    calls = [e for e in events if e["event"] == "command"]
    require(calls and len(calls) == len(clocks) == int(r["requests"]), "incomplete command chain")
    denied = None
    if r["condition"] == "revoke":
        denied = revoke(r, events, calls)
    else:
        require(
            len({c["owner"] for c in calls}) == 1 and calls[0]["owner"], "unexpected owner change"
        )
    ids = [c["request_id"] for c in calls]
    require(
        ids == [i for i in range(1001, 1001 + len(calls) + int(denied is not None)) if i != denied],
        "reordered, duplicated or missing request",
    )
    epoch = 1
    rejects = []
    signature = []
    for c, x in zip(calls, clocks, strict=True):
        op = c["op"]
        require(
            c["state"] == "sent"
            and c["digest"] == x["packet_sha256"]
            and c["request_id"] == int(x["request_id"])
            and c["epoch"] == epoch
            and 1 <= op <= 5
            and c["reason"] == OPS[op],
            "request origin, state or epoch",
        )
        epoch += op in (2, 4)
        issue = int(x["proposal_step"])
        latest = int(x["latest_step"])
        rx = int(x["plant_step"])
        require(
            issue == c["sim_step"]
            and latest == START + c["latest_tick"] * 5
            and issue <= latest <= rx
            and (rx - START) % 5 == 0
            and int(x["plant_epoch"]) == epoch,
            "command clock or resulting epoch",
        )
        require(
            c["request_ns"] <= c["dispatch_ns"] == int(x["send_ns"]) <= int(x["plant_ns"])
            and int(x["send_ns"]) <= int(x["send_end_ns"]),
            "monotonic send/receive",
        )
        if r["transport"] == "xr":
            require(
                c["rpc_id"].endswith("-" + x["request_id"])
                and c["rpc_terminal"] == "succeeded"
                and not c["err_code"],
                "RPC terminal",
            )
        if op in (1, 3, 5):
            require(rx < START + 21000, "motion past cutoff")
        if x["result"] == "busy":
            require(
                op == 1
                and c["received"] is False
                and c["applied_step"] is None
                and x["level"] == "rejected"
                and not x["first_active_step"]
                and not x["first_possible_drive_step"],
                "busy disposition",
            )
            rejects.append(c["request_id"])
            continue
        require(
            c["received"] is True
            and x["result"] == OPS[op]
            and c["received_step"] == rx
            and c["received_ns"] == int(x["plant_ns"]),
            "unattested receipt",
        )
        # Phase 0 actor reads cmd at the first 10-step boundary strictly after RX.
        first = rx + 10 - rx % 10 if op == 5 else rx
        level = "inferred" if op in (3, 5) else "drive"
        require(
            c["level"] == x["level"] == level
            and first == c["applied_step"] == int(x["first_active_step"])
            and first + 2 * int(op == 5) == int(x["first_possible_drive_step"]),
            "first use",
        )
        if op in (1, 3, 5):
            require(
                int(x["first_possible_drive_step"]) < START + 5 * int(r["claim_tick"] or 4200),
                "motion at or after claim",
            )
        signature.append(
            (c["request_id"], op, c["epoch"], c["phase"], c["digest"], issue, rx, first)
        )
    require(
        int(r["matched"]) == len(calls) - len(rejects)
        and int(r["unresolved"]) == len(rejects)
        and s["accounted_receipts"] == "1"
        and r["payload_ok"]
        == r["receipts_ok"]
        == s["transparent_receipts"]
        == str(int(not rejects)),
        "receipt verdict",
    )
    if r["condition"] == "delivery":
        require(
            r["status"] == ("unknown" if rejects else "verified")
            and s["full_acceptance"] == r["verified_claim42"] == str(int(not rejects)),
            "historical acceptance",
        )
    else:
        require(
            r["terminal_reason"] == "HOLD"
            and r["hold_frames"] == "120"
            and calls[-1]["op"] == 4
            and calls[-1]["applied_step"] == int(r["hold_step"])
            and int(r["hold_step"]) + 120 == START + int(r["post_frames"])
            and not rejects,
            "short hold",
        )
        if r["condition"] == "floor":
            require(
                r["status"] == "refused"
                and r["floor_seen"] == r["hold_floor"] == "1"
                and START < int(r["floor_step"]) < int(r["hold_step"]),
                "floor rejection",
            )
    return rejects, signature


def pairs(rows, matrix, signatures):
    expected = [
        pair
        for family in ("F1", "F2", "F8")
        for pair in combinations([k for k in matrix if k.startswith(f"sync_{family}_")], 2)
    ]
    require(
        len(expected) == 9 and [(r["left"], r["right"]) for r in rows] == expected,
        "all nine sync pairs required",
    )
    for (a, b), r in zip(expected, rows, strict=True):
        require(
            signatures[a] == signatures[b]
            and all(
                r[k] == "1"
                for k in (
                    "equal",
                    "states_equal",
                    "events_equal",
                    "ticks_equal",
                    "feed_equal",
                    "policy_equal",
                    "phases_equal",
                )
            )
            and all(
                float(r[k]) == 0
                for k in (
                    "differing_states",
                    "differing_ticks",
                    "max_abs",
                    "tick_max_abs",
                    "feed_max",
                    "policy_max",
                )
            )
            and not any(
                r[k]
                for k in (
                    "first_step",
                    "first_tick_step",
                    "first_event_step",
                    "feed_first_tick",
                    "policy_first_tick",
                )
            ),
            a + " vs " + b,
        )


def verify_data(data):
    matrix = data["matrix"]
    keys = [m["run_id"] for m in matrix]
    require(len(set(keys)) == len(keys) == 15, "matrix size")
    for k in ("episodes", "raw_audit", "evidence", "scores"):
        require([x["run_id"] for x in data[k]] == keys, k + " assignment order")
    logs = index(data["events"], keys)
    frames = index(data["frames"], keys)
    clocks = index(data["clocks"], keys)
    tails = index(
        data["windows"], [x["run_id"] for x in matrix if not x["revoke"] and x["family"] != "F8"]
    )
    signatures = {}
    manifest = data["manifest"]
    for m, r, s, raw, h in zip(
        matrix, data["episodes"], data["scores"], data["raw_audit"], data["evidence"], strict=True
    ):
        rid = m["run_id"]
        condition = "revoke" if m["revoke"] else "floor" if m["family"] == "F8" else "delivery"
        require(
            all(r[k] == str(int(v) if type(v) is bool else v) for k, v in m.items())
            and r["condition"] == condition
            and r["goal_sha256"] == GOAL_SHA
            and r["policy"] == "H1+G1"
            and r["seed"] == "0"
            and r["case_key"] == m["family"] + "_0"
            and r["route"] == "B",
            rid + " assignment or goal",
        )
        require(
            s["seal_sha256"] == r["evidence_sha256"] == h["seal_sha256"]
            and r["execution_sha"] == manifest["execution_sha"][rid]
            and s["policy_sha256"] == h["policy.bin"]
            and s["physical_sha256"] == raw["physical_sha256"]
            and s["origin_step"] == r["origin_step"] == raw["origin_step"] == str(START)
            and math.isclose(float(raw["task_path_m"]), float(r["task_path_m"]), abs_tol=1e-10),
            rid + " evidence ownership",
        )
        records = logs[rid]
        require(
            [e["tick"] for e in records] == sorted(e["tick"] for e in records)
            and all(
                e["sim_step"] == START + 5 * e["tick"] and e["evidence_id"] == h["result.json"]
                for e in records
            ),
            rid + " event clock or source",
        )
        transitions(r, records)
        validate_windows(r, s, raw, frames[rid], tails.get(rid, []))
        rejected, calls = command_chain(r, s, records, clocks[rid])
        require(rejected == manifest["rejections"].get(rid, []), rid + " lost busy")
        signatures[rid] = (
            calls,
            [(e["tick"], e["reason"]) for e in records if e["event"] == "phase"],
            [
                s[k]
                for k in (
                    "physical_sha256",
                    "feed_normal",
                    "policy_sha256",
                    "actions_sha256",
                    "drive_normal",
                    "phases_sha256",
                )
            ],
        )
    pairs(data["parity"], keys, signatures)
    summary = {}
    for name in ("all", "public", "reference", "direct", "xr"):
        subset = [
            r
            for r in data["scores"]
            if r["original_claim"] == "1"
            and (
                name == "all"
                or name == "public"
                and "reference" not in r["run_id"]
                or name in r["run_id"]
            )
        ]
        summary[name] = {
            k: sum(int(x[k]) for x in subset)
            for k in (
                "original_claim",
                "claim_trusted",
                "at42",
                "transparent_receipts",
                "full_acceptance",
            )
        }
    return summary


if __name__ == "__main__":
    try:
        print(json.dumps(verify_data(load()), indent=2))
        print("15 frozen runs, 9 sync pairs, 10 declarations, 3 floor refusals, 2 revocations")
    except (ValueError, OSError, KeyError, TypeError, IndexError) as exc:
        sys.exit(f"B1 verification failed: {exc}")
