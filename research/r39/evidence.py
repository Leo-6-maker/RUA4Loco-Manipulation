"""R39 stopped-prefix audit. Only read original files. Emit into a new directory."""

import json
import sys
from pathlib import Path

import numpy as np

from research.r36_j1_results.measure import intervals
from research.r37 import seal
from research.r37.records import check, csvfile, data, digest, save, sha
from research.r38.contrast import controls
from research.r38.readout import difference, one, release_motion

from . import design as reg
from .prefix import compare

E = "14a9bc534b64e863e897472d3edabe9c76e96e01"
G = "39G0"
OPPOSITE = {"S0": "S30", "S30": "S0"}


def check_archive():
    root = reg.target(G)
    entries = seal.verify_batch(G, require_full=False)
    permit = data(reg.spent(G))
    session = reg.STATE / "session.json"
    stop = data(reg.STATE / "STOP")
    pre = root / "preflight.json"
    log = reg.STATE / (G + "-" + E + ".log")
    events = [json.loads(x) for x in log.read_text().splitlines()]
    check(
        stop["stage"] == G
        and stop["started"] == len(entries) == 5
        and not data(root / "batch-seal.json")["complete"]
        and [r["proceed"] for r in entries] == [True] * 4 + [False]
        and all(not r["errors"] for r in entries)
        and [r["order"] for r in events if r["stage"] == "spawn"] == [1, 2, 3, 4, 5]
        and events[-1]["stage"] == "returned"
        and events[-1]["free"]
        and events[-1]["stop"]
        and permit["session"] == sha(session)
        and permit["grant"] == reg.GRANT
        and permit["preflight"] == sha(pre)
        and permit["E"] == E == data(pre)["E"]
        and permit["matrix"] == digest(reg.matrix(G))
        and permit["M"] == reg.M
        and permit["H"] == reg.H
        and sorted(p.name for p in root.iterdir() if p.is_dir())
        == sorted(x["run_id"] for x in entries)
        and all(not reg.spent(g).exists() and not reg.target(g).exists() for g in reg.STAGES[1:]),
        "stopped campaign or provenance changed",
    )
    return dict(
        ticket=permit,
        session_utc=data(session)["hard"],
        spent_sha=sha(reg.spent(G)),
        stop=stop,
        stop_sha=sha(reg.STATE / "STOP"),
        batch=sha(root / "batch-seal.json"),
        dispatches=events,
        log_sha=sha(log),
        files=len(data(root / "batch-seal.json")["files"]),
        permit_raw_sha=sha(reg.PERMIT),
        plan_sha=sha(reg.PLAN),
        table_sha=sha(reg.TABLE),
        inputs_sha=data(reg.PERMIT)["inputs"],
        frozen_testbed=data(root / entries[0]["run_id"] / "inputs.json")["actual_testbed"],
    )


def pregrasp(case):
    p = case["post"]
    r = case["record"]
    trials = [q for q in case["cmds"] if q["phase"] == "PRE_GRASP" and q["op"] == "submit"]
    cmd = next(q for q in trials if q["accepted"])
    start = cmd["drive_ms"] // 2
    end = next(
        q["drive_ms"] // 2
        for q in case["cmds"]
        if q["drive_ms"] is not None and q["drive_ms"] > cmd["drive_ms"]
    )
    displacement = np.linalg.norm(p[start:end, 15:18] - p[start, 15:18], axis=1)
    k = np.flatnonzero(displacement >= 0.001)
    trigger = [m for m in r["shadow"] if m.get("kind") == "stance"]
    x = compare(case["cell"], case["folder"], r, OPPOSITE[case["cell"]["arm"]])
    gate = data(case["folder"] / "gate_evidence.json")["checks"][str(cmd["cid"])]
    check(gate["proposal_tick"] == cmd["propose"] and gate["state"] == "sent", "pregrasp join")
    return dict(
        stance_trigger=bool(trigger),
        stance_ticks=len(trigger),
        prefix_equal=x["decisions"],
        fork_tick=(x["divergence"] or {}).get("tick"),
        initial_move_tick=trials[0]["propose"],
        pregrasp_cid=cmd["cid"],
        pregrasp_gate=cmd["check"],
        pregrasp_rx=cmd["rx_tick"],
        pregrasp_drive_ms=cmd["drive_ms"],
        pregrasp_motion_ms=None if not k.size else int(start + k[0]) * 2,
    ), x


def read():
    cases = []
    for n in range(1, 6):
        case = one(G, n, registry=reg)
        row = case["row"]
        c, r, f = case["cell"], case["record"], case["folder"]
        public = data(f / "caller.json")["result"]
        check(
            public == data(f / "published.json")["result"] and public["task_id"] == c["run_id"],
            "terminal join",
        )
        check(
            row["at42"] is not None
            and (n < 5) == row["safe"]
            and not row["false_public"]
            and not row["unauthorized"],
            "raw status",
        )
        stance, case["cross"] = pregrasp(case)
        row.update(stance)
        # The inherited shortcut is the historical short-HOLD cut, not the end of this recording.
        row["legacy_cut_s"] = row.pop("physical_end_s")
        row["physical_end_s"] = len(case["post"]) / 500
        check(len(case["post"]) == row["observed"] + row["drain_steps"], "actual duration")
        row.update(
            public_status=public["status"],
            public_reason=public["reason"],
            online_status=r["online"]["status"],
            event_ms=row["violation_step"] * 2 if row["violation"] else None,
            observed_s=row["observed"] / 500,
            main_known=True,
        )
        if n == 5:
            # The normal trace ends at 6102 ms. The authoritative alarm marks 6104.
            check(
                row["safety_stop"]
                and row["violation"]
                and not row["at42"]
                and not row["full_window"],
                "known loss",
            )
            row.update(
                wall_ms=row.pop("elapsed_ms"),
                logical_s=row["event_ms"] / 1000,
                claim_ms=None,
            )
        cases.append(case)
        print(
            n,
            row["arm"],
            row["at42"],
            row["delivered_exit42"],
            row["prefix_equal"],
            row["fork_tick"],
            flush=True,
        )
    return cases


def population(cases):
    observed = {x["cell"]["run_id"]: x["row"] for x in cases}
    allrows = []
    for stage in reg.STAGES:
        for c in reg.matrix(stage):
            normal = observed.get(c["run_id"])
            if normal:
                item = dict(normal)
            else:
                item = {k: v for k, v in c.items() if k != "disturbances"}
                item.update(
                    started=False,
                    dispatched=False,
                    finished=False,
                    status="not_started",
                    main_known=False,
                    at42=None,
                )
            item.update(
                planned=True,
                assigned=stage == G,
                global_order=len(allrows) + 1,
                reason_unstarted=None
                if normal
                else ("global_stop" if stage == G else "not_admitted_after_stop"),
            )
            allrows.append(item)
    check(len(allrows) == len({q["run_id"] for q in allrows}) == 108, "all cells")
    return allrows


def paired(cases, ledger):
    found = {x["cell"]["run_id"]: x for x in cases}
    trace = []
    groups = []
    for b in reg.blocks():
        group = [x for x in ledger if x["block_id"] == b["block_id"]]
        row = dict(
            stage=b["stage"],
            block_id=b["block_id"],
            template=b["template"],
            delay_ms=b["xr_added_ms"],
            order="/".join(x["arm"] for x in group),
            slots=len(group),
            assigned=group[0]["assigned"],
            started=sum(x["started"] for x in group),
            finished=sum(x["finished"] for x in group),
        )
        if b["stage"] != "G0":
            groups.append(dict(row, result="not_admitted"))
            continue
        a, d = (next(x for x in group if x["arm"] == arm) for arm in ("S30", "S0"))
        left, right = a["at42"], d["at42"]
        row.update(
            contrast="S30-S0",
            candidate=left,
            control=right,
            low=int(left is True) - int(right is not False),
            high=int(left is not False) - int(right is True),
        )
        if not all(x["started"] for x in group):
            row.update(result="not_started")
        else:
            candidate, r = found[a["run_id"]], found[d["run_id"]]
            delta, first = difference(candidate, r)
            timing = controls(candidate["folder"], r["folder"], a["origin_step"])
            category = (
                "unknown"
                if None in (left, right)
                else {
                    (True, True): "both_success",
                    (False, False): "both_failure",
                    (True, False): "rescue",
                    (False, True): "regression",
                }[left, right]
            )
            row.update(
                result=category,
                trigger_S30=a["stance_trigger"],
                trigger_S0=d["stance_trigger"],
                fork_S30=a["fork_tick"],
                fork_S0=d["fork_tick"],
                **delta,
                **timing,
            )
            trace.append(
                dict(block=b["block_id"], candidate="S30", control="S0", differences=first)
            )
        groups.append(row)
    return groups, trace


def export(dest):
    archive = check_archive()
    cases = read()
    ledger = population(cases)
    pairs, trace = paired(cases, ledger)
    packets, attempts, commands, sources, turns, waves = [], [], [], [], [], []
    for case in cases:
        c = case["cell"]
        r = case["record"]
        key = {k: c[k] for k in ("stage", "order", "run_id", "block_id", "arm")}
        packets.append(dict(key, packet=case["packet"]))
        for a in case["attempts"]:
            attempts.append(dict(key, **a, **release_motion(a, case["post"])))
        turns.append(
            dict(
                key,
                cross=case["cross"],
                phases=r["policy"]["trace"],
                decisions=r["policy"]["decisions"],
                physical_windows=list(intervals(case["windows"])),
            )
        )
        commands.extend(dict(key, **q) for q in case["cmds"])
        waves.extend(dict(key, **q) for q in case["waves"])
        files = data(seal.checked(reg.target(G), c))["files"]
        for k, v in sorted(files.items()):
            if "/" not in k:
                sources.append(dict(key, name=k, sha256=v))
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=False)
    for name, items in dict(
        ledger=ledger,
        paired=pairs,
        attempts=attempts,
        commands=commands,
        sources=sources,
        disturbances=waves,
    ).items():
        csvfile(dest / (name + ".csv"), items)
    for name, values in dict(
        archive=archive, prefixes=turns, first_differences=trace, intervals=packets
    ).items():
        save(dest / (name + ".json"), values)
    check(archive == check_archive(), "source changed during read")
    print("Verified sealed start/stop", archive["batch"])


if __name__ == "__main__":
    export(sys.argv[1])
