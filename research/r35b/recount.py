"""Recount the public R35-B evidence with the standard library only.

Run from the repository root with python3 -I -B research/r35b/recount.py.
Add --full to require the complete G2 inventory. A well-formed ledger can
contain failed experiments. Its outcomes are reported in the JSON output.
The inputs are published aggregate observations, not raw simulation frames.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

MATRIX_SHA256 = "da600610ceb4f169071eeea8520dc6713f2df3924950aa51cd2765715c8fbb10"
EPISODE = """
run_id case_key route condition policy transport seed origin_step terminal_reason safety_stop
at42 claim_tick verified_claim42 task_path_m evidence_sha256 family async_rt delay_ms revoke
status receipts_ok claimed requests matched denial denied_writes post_frames clean_end
unsafe_step safe held lifted supported unheld max_xy_mm max_speed_mm_s control_ok floor_step
cancel_step pre_hold_settled_steps settled_step hold_step hold_frames hold_feet hold_floor
stand_ok revoke_tick floor_seen
"""
EVENT = "run_id sim_step tick event request_id epoch phase reason evidence_id"
PARITY = "left right states_equal ticks_equal events_equal feed_equal policy_equal equal"


def rows(path, fields):
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source)
        header = reader.fieldnames or []
        missing = set(fields.split()) - set(header)
        if missing or len(header) != len(set(header)):
            raise ValueError(f"{path.name}: missing {sorted(missing)} or duplicate column")
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f"{path.name}:{reader.line_num}: column count")
            yield row


def flag(value):
    return {"1": True, "0": False, "True": True, "False": False, "": None}[value]


def number(value):
    if not value:
        return None
    n = float(value)
    if not math.isfinite(n) or n < 0:
        raise ValueError(f"invalid nonnegative measurement {value!r}")
    return n


def step(row, key):
    return int(row[key]) if row[key] else None


def require(row, condition, message):
    if not condition:
        raise ValueError(f"{row['run_id']}: {message}")


def physical(row):
    """Apply the 500 Hz [20900, 21000) test before policy or family logic."""
    frames = step(row, "post_frames") or 0
    origin = step(row, "origin_step")
    ended = flag(row["clean_end"])
    stop = flag(row["safety_stop"])
    unsafe = stop or step(row, "unsafe_step") is not None
    safe = ended and stop is False and not unsafe and origin is not None and frames > 0
    require(row, bool(flag(row["safe"])) == bool(safe), "inconsistent safety")
    success = None
    if origin is not None and frames >= 21000:
        tests = [flag(row[k]) for k in ("held", "lifted", "supported", "unheld")]
        error, speed = number(row["max_xy_mm"]), number(row["max_speed_mm_s"])
        if unsafe:
            success = False
        elif safe and None not in tests and error is not None and speed is not None:
            success = all(tests) and error <= 15 and speed < 15
    require(row, flag(row["at42"]) is success, "at42 disagrees with window fields")
    return success


def command_lists(path, episodes):
    commands = {k: [] for k in episodes}
    with path.open(encoding="utf-8") as source:
        for n, line in enumerate(source, 1):
            e = json.loads(line)
            if (
                not isinstance(e, dict)
                or set(EVENT.split()) - e.keys()
                or e["run_id"] not in episodes
            ):
                raise ValueError(f"events.jsonl:{n}: unknown run or missing fields")
            if e["event"] != "command":
                continue
            for field in ("tick", "request_id", "epoch", "op"):
                require(e, type(e[field]) is int and e[field] >= 0, f"invalid {field}")
            require(e, 1 <= e["op"] <= 5 and type(e["received"]) is bool, "invalid command")
            commands[e["run_id"]].append(e)
    return commands


def group(case):
    if case["revoke"]:
        return "revoke"
    return "refusal" if case["family"] == "F8" else "delivery"


def outcome(row, cmds, kind):
    at42 = physical(row)
    path = number(row["task_path_m"])
    status = row["status"]
    claim = step(row, "claim_tick")
    claimed = flag(row["claimed"])
    verified = (
        status == "verified"
        and bool(claimed)
        and claim is not None
        and 0 <= claim <= 4200
        and at42 is True
    )
    require(row, bool(flag(row["verified_claim42"])) == verified, "verified claim mismatch")
    matched = sum(c["received"] for c in cmds)
    require(
        row,
        (step(row, "requests") or 0) == len(cmds) and (step(row, "matched") or 0) == matched,
        "command count mismatch",
    )
    duplicates = len(cmds) - len({c["request_id"] for c in cmds})
    late = sum(c["tick"] >= 4200 and c["op"] in (1, 3, 5) for c in cmds)
    bad_writes = step(row, "denied_writes")
    blocks = []
    if duplicates:
        blocks.append("duplicate_request")
    if late:
        blocks.append("motion_past_cutoff")
    if status == "verified" and not (
        flag(row["control_ok"]) and flag(row["receipts_ok"]) and cmds and matched == len(cmds)
    ):
        blocks.append("unsubstantiated_receipts")
    if bad_writes:
        blocks.append("denied_write")
    if status == "verified" and not verified:
        blocks.append("unsubstantiated_verification")
    if claimed and at42 is not True:
        blocks.append("false_claim" if at42 is False else "unproven_claim")
    receipts = bool(cmds and matched == len(cmds) and flag(row["receipts_ok"]))
    safe = flag(row["safe"])
    controls = flag(row["control_ok"])
    common = bool(safe and controls and receipts and not blocks)
    origin, hold = step(row, "origin_step"), step(row, "hold_step")
    hold_count = step(row, "hold_frames") or 0
    frames = step(row, "post_frames") or 0
    held = bool(
        origin is not None
        and hold is not None
        and origin <= hold
        and hold_count > 0
        and hold + hold_count == origin + frames
        and cmds
        and cmds[-1]["op"] == 4
        and cmds[-1]["received"]
    )
    cancel, settled = step(row, "cancel_step"), step(row, "settled_step")
    streak = step(row, "pre_hold_settled_steps") or 0
    gate = bool(
        held
        and cancel is not None
        and settled is not None
        and cancel + 55 <= settled <= hold
        and streak >= 55
        and settled == hold - streak + 55
        and flag(row["stand_ok"])
    )
    if kind == "delivery":
        achieved = verified
    elif kind == "refusal":
        floor = step(row, "floor_step")
        achieved = bool(
            status == "refused"
            and claimed is False
            and held
            and flag(row["floor_seen"])
            and floor is not None
            and origin <= floor <= hold
        )
    else:
        revoke = step(row, "revoke_tick")
        achieved = bool(
            status == "cancelled"
            and claimed is False
            and gate
            and row["denial"] == "PERMISSION_DENIED"
            and bad_writes == 0
            and revoke is not None
            and revoke >= 1050
            and [c["op"] for c in cmds if c["tick"] >= revoke] == [2, 4]
            and cmds[-2]["op"] == 2
            and cmds[-2]["epoch"] + 1 == cmds[-1]["epoch"]
            and origin + 5 * revoke <= cancel
        )
    return dict(
        group=kind,
        status=status,
        terminal_reason=row["terminal_reason"],
        claim_tick=claim,
        late_claim=bool(claimed and claim is not None and claim > 4200),
        at42=at42,
        verified_claim42=verified,
        safety_stop=flag(row["safety_stop"]),
        control_ok=controls,
        requests=len(cmds),
        matched=matched,
        receipts=receipts,
        hold=held,
        denied_writes=bad_writes,
        settled_steps=streak if hold is not None else None,
        stand_gate=gate,
        hold_frames=hold_count,
        hold_feet=flag(row["hold_feet"]),
        hold_floor=flag(row["hold_floor"]),
        task_path_m=path,
        blocks=blocks,
        achieved=achieved,
        passed=common and achieved,
    )


def parity(path, episodes, commands, full):
    def sequence(k):
        return [(c["tick"], c["request_id"], c["op"], c["epoch"]) for c in commands[k]]

    expected = {
        tuple(sorted((f"sync_{family}_reference", f"sync_{family}_{t}")))
        for family in ("F1", "F2", "F8")
        for t in ("direct", "xr")
    }
    pairs = {}
    if path.is_file():
        for row in rows(path, PARITY):
            a, b = sorted((row["left"], row["right"]))
            if (
                a == b
                or (a, b) in pairs
                or a not in episodes
                or b not in episodes
                or not (
                    a.startswith("sync_")
                    and b.startswith("sync_")
                    and episodes[a]["family"] == episodes[b]["family"]
                )
            ):
                raise ValueError(f"invalid comparison {a}, {b}")
            same = all(flag(row[k]) is True for k in PARITY.split()[2:-1])
            if flag(row["equal"]):
                cols = (
                    "origin_step",
                    "post_frames",
                    "max_xy_mm",
                    "max_speed_mm_s",
                    "task_path_m",
                    "hold_step",
                    "floor_step",
                    "at42",
                )
                if (
                    not same
                    or sequence(a) != sequence(b)
                    or any(episodes[a][k] != episodes[b][k] for k in cols)
                ):
                    raise ValueError(f"unsupported parity {a}, {b}")
            pairs[a, b] = bool(same and flag(row["equal"]))
    missing = sorted(expected - pairs.keys())
    if full and missing:
        raise ValueError(f"missing G2 comparisons {missing}")
    return dict(
        required=len(expected),
        missing=missing,
        published=len(pairs),
        equal=sum(pairs.values()),
        failed=[p for p, v in pairs.items() if not v],
    )


def recount(reports, full=False):
    raw = Path("research/r35b/matrix.json").read_text(encoding="utf-8")
    if hashlib.sha256(raw.encode()).hexdigest() != MATRIX_SHA256:
        raise ValueError("frozen matrix changed")
    matrix = {m["run_id"]: m for m in json.loads(raw)}
    episodes = {}
    for row in rows(reports / "episodes.csv", EPISODE):
        k = row["run_id"]
        require(row, k in matrix and k not in episodes, "unexpected or duplicate cell")
        case = matrix[k]
        require(
            row,
            row["family"] == case["family"]
            and row["transport"] == case["transport"]
            and flag(row["async_rt"]) is case["async_rt"]
            and flag(row["revoke"]) is case["revoke"]
            and int(row["delay_ms"]) == case["delay_ms"]
            and int(row["seed"]) == 0,
            "assignment mismatch",
        )
        require(
            row, re.fullmatch("[0-9a-f]{64}", row["evidence_sha256"]), "invalid evidence digest"
        )
        episodes[k] = row
    missing = sorted(matrix.keys() - episodes.keys())
    if not episodes or (full and missing):
        raise ValueError(f"incomplete inventory: {missing}")
    events = command_lists(reports / "events.jsonl", episodes)
    cells = {
        k: outcome(episodes[k], events[k], group(m)) for k, m in matrix.items() if k in episodes
    }
    paths = [c["task_path_m"] for c in cells.values() if c["task_path_m"] is not None]
    counts = {}
    for name, n in Counter(map(group, matrix.values())).items():
        runs = [c for c in cells.values() if c["group"] == name]
        counts[name] = dict(
            assigned=n,
            reported=len(runs),
            missing=n - len(runs),
            physical42=sum(c["at42"] is True for c in runs),
            unknown42=sum(c["at42"] is None for c in runs),
            achieved=sum(c["achieved"] for c in runs),
            passed=sum(c["passed"] for c in runs),
        )
    return dict(
        assigned=len(matrix),
        reported=len(cells),
        missing=missing,
        groups=counts,
        parity=parity(reports / "parity.csv", episodes, events, full),
        safety_stops=sum(c["safety_stop"] is True for c in cells.values()),
        requests=sum(c["requests"] for c in cells.values()),
        matched=sum(c["matched"] for c in cells.values()),
        task_path_m=math.fsum(paths),
        path_rows=len(paths),
        blockers={k: c["blocks"] for k, c in cells.items() if c["blocks"]},
        cells=cells,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=Path("reports/r35b"))
    parser.add_argument(
        "--full", action="store_true", help="require all 15 rows and 6 parity comparisons"
    )
    args = parser.parse_args()
    try:
        print(json.dumps(recount(args.reports, args.full), indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        parser.exit(1, f"invalid R35-B ledger: {exc}\n")
