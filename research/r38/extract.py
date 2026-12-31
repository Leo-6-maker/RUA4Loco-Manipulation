"""Publish small replayable evidence. Old or live flight directories are never written."""

import sys
from collections import Counter
from pathlib import Path

from research.r37 import seal
from research.r37.records import canonical, check, create, csvfile, data, digest, save, sha

from .design import matrix, spent, target
from .open_readout import confirm
from .readout import change, difference, one


def result(x, y):
    if x is None or y is None:
        return "unknown"
    if x == y:
        return "both_yes" if x else "both_no"
    return "win" if x else "loss"


def pair(a, b):
    r, s = a["row"], b["row"]
    confirm(a, b)
    deltas, first = difference(a, b)
    check(
        all(
            r[k] == s[k]
            for k in (
                "block_id",
                "template",
                "vision_seed",
                "phase",
                "shift",
                "delay_ms",
                "script_sha256",
            )
        ),
        "unmatched tasks",
    )
    head = dict(
        group=r["stage"],
        block_id=r["block_id"],
        template=r["template"],
        delay_ms=r["delay_ms"],
        candidate=r["arm"],
        reference=s["arm"],
        candidate_order=r["order"],
        reference_order=s["order"],
    )
    line = dict(
        head,
        c_at42=r["at42"],
        r_at42=s["at42"],
        physical=result(r["at42"], s["at42"]),
        candidate_exit=r["delivered_exit42"],
        ref_exit=s["delivered_exit42"],
        candidate_claim=r["credible_claim"],
        ref_claim=s["credible_claim"],
        candidate_accept=r["full_acceptance"],
        ref_accept=s["full_acceptance"],
        visible_fork=r["visible_fork"],
        sustained=r["sustained"],
        fork_tick=r["fork_tick"],
        disposition=r["disposition"],
        effect_tick=r["effect_tick"],
        real_effect_ms=r["real_effect_ms"],
        verified_gain=r["at42"] is True and s["at42"] is None,
        cost_delta_s=r["logical_s"] - s["logical_s"] if r["finished"] and s["finished"] else None,
        path_delta_m=r["path_m"] - s["path_m"] if r["finished"] and s["finished"] else None,
        **deltas,
    )
    return line, dict(head, first=first, fork=a.get("fork"))


def compact(case):
    r = case["row"]
    record = case["record"]
    turns = []
    for u in record["shadow"]:
        turns.append(
            {k: v for k, v in u.items() if k not in ("actual_packet", "base_packet")}
            | dict(
                control=u["base_packet"],
                applied=u["actual_packet"] if u["actual"] != u["base"] else "same",
            )
        )
    return dict(
        run_id=r["run_id"],
        repeat=record["repeat"],
        prefix=turns,
        phases=record["policy"]["trace"],
        decisions=record["policy"]["decisions"],
        **(
            dict(
                opening=[x["opening"] for x in record["choices"] if "opening" in x],
                waits_open=[
                    x["tick"]
                    for x in record["proposals"]
                    if (x["proposal"] or {}).get("reason") == "R38_WAIT_OPEN"
                ],
            )
            if r["arm"] == "OPEN"
            else {}
        ),
        windows=[list(x) for x in case["window_intervals"]],
    )


def main(stage, dest):
    from research.r36_j1_results.measure import intervals

    root = target(stage)
    entries = seal.verify_batch(stage, require_full=False)
    cells = matrix(stage)
    ticket = data(spent(stage))
    pre = data(root / "preflight.json")
    check(
        sha(root / "preflight.json") == ticket["preflight"]
        and digest(cells) == ticket["matrix"]
        and pre["E"] == ticket["E"],
        "assignment",
    )
    dest = Path(dest)
    dest.mkdir(exist_ok=False)
    rows = []
    decisions = []
    packets = []
    attempts = []
    waves = []
    cmds = []
    result_pairs = []
    chains = []
    files = []
    pending = {}
    for c, e in zip(cells, entries, strict=False):
        if e["proceed"]:
            case = one(stage, c["order"])
            change(case)
            case["window_intervals"] = intervals(case["windows"])
        else:
            from .incident import partial

            case = partial(c, e)
        key = {k: c[k] for k in ("stage", "order", "arm", "block_id", "run_id")}
        for name in (
            "inputs.json",
            "record.json",
            "feed.bin",
            "states.bin",
            "ticks.bin",
            "targets.csv",
            "markers.csv",
            "decisions.csv",
            "policy.bin",
            "events.csv",
            "physical.json",
            "independent.json",
            "causal.json",
            "disturbances.txt",
            "gate_evidence.json",
            "grade.json",
            "settlement.json",
            "caller.json",
            "alarm-contacts.csv",
            *(
                ()
                if e["proceed"]
                else (
                    "termination.json",
                    "joining.json",
                    "dispatch.json",
                    "start.json",
                    "hashes.json",
                )
            ),
        ):
            if name in e["files"]:
                files.append(dict(key, name=name, sha256=e["files"][name]))
        rows.append(case["row"])
        decisions.append(compact(case))
        packets.append(dict(key, packet=case["packet"]))
        for which, item in ((attempts, "attempts"), (waves, "waves"), (cmds, "cmds")):
            which.extend(dict(key, **v) for v in case[item])
        pending[c["arm"]] = case
        last = c["position"] == (4 if stage == "38X" else 2)
        if last:
            contrasts = (
                [("C3", "C2"), ("A2", "C2"), ("A3", "C3"), ("A3", "A2")]
                if stage == "38X"
                else [(next(k for k in pending if k != "C2"), "C2")]
            )
            for cand, ctrl in contrasts:
                line, details = pair(pending[cand], pending[ctrl])
                result_pairs.append(line)
                chains.append(details)
            pending = {}
        print(
            c["order"],
            c["block_id"],
            c["arm"],
            case["row"]["at42"],
            case["row"]["disposition"],
            flush=True,
        )
    for kind, items in (
        ("ledger", rows),
        ("pairs", result_pairs),
        ("attempts", attempts),
        ("waves", waves),
        ("commands", cmds),
        ("index", files),
    ):
        if items:
            csvfile(dest / (kind + ".csv"), items)
    for kind, items in (("physical", packets), ("decisions", decisions), ("chains", chains)):
        create(dest / (kind + ".jsonl"), b"".join(canonical(x) + b"\n" for x in items))
    group = dict(
        stage=stage,
        ticket=ticket,
        seal=sha(root / "batch-seal.json"),
        receipt=sha(spent(stage)),
        assigned=len(cells),
        collected=len(rows),
        complete=data(root / "batch-seal.json")["complete"],
        dispositions=dict(Counter(x["disposition"] for x in rows)),
        outcomes=dict(Counter(x["physical"] for x in result_pairs)),
        actual_changes=sum(x["sustained"] for x in rows),
        index=seal.files(dest),
    )
    save(dest / "stage.json", group)
    print(group["outcomes"], group["dispositions"])


if __name__ == "__main__":
    main(*sys.argv[1:])
