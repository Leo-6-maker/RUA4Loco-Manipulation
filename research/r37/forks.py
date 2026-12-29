"""Compare two actual tapes before their first active rule decision.

A matching tuple does not imply identical hidden plant or transaction state.
Executed branches are never imputed to an alternative.
"""

import argparse
from pathlib import Path

from research.r36_j1_results.mechanisms import image_clock

from .records import REPORT, check, csvfile, data, digest, rows, sha


def snapshots(folder, cell):
    rec = data(folder / "record.json")
    _, x = image_clock(folder, rec, cell["vision_seed"])
    result = {}
    for d in rec["choices"]:
        tick = d["tick"]
        evidence = {k: v for k, v in d.items() if k not in ("action", "step_hash")}
        # step_hash includes host-specific monotonic stamps. Verify the original
        # elsewhere, compare the visible confirmations and the measured inputs.
        history = []
        for a in d["activity"]:
            proposal = next(
                y
                for y in rec["proposals"]
                if int(y["packet"][1]) == a["cid"] and y["state"] == "sent"
            )
            history.append(
                dict(
                    **a,
                    proposal_tick=proposal["tick"],
                    proposed_z=x[proposal["tick"]][10],
                    packet=proposal["packet"],
                )
            )
        check(tick not in result, "duplicated choice")
        result[tick] = dict(
            inputs=digest(x[tick]),
            features=digest(evidence),
            history=digest(history),
            action=d["action"],
            ids=d["activity"],
            candidate=d["candidate"],
        )
    return result


def collect(path, root):
    meta = data(path / "stage.json")
    check(
        meta["complete"] and meta["batch"] == sha(root / "batch-seal.json"), "not a completed study"
    )
    files = data(root / "batch-seal.json")["files"]
    check(sha(root / "assigned.json") == files["assigned.json"], "different matrix")
    cells = data(root / "assigned.json")
    cache = {}

    def peek(n, t):
        if n not in cache:
            cell = cells[n - 1]
            p = root / cell["run_id"]
            for name in ("feed.bin", "record.json"):
                check(sha(p / name) == files[p.name + "/" + name], "different evidence")
            cache[n] = snapshots(p, cell)
        return cache[n].get(t)

    compared = []
    for d in rows(path / "first_differences.csv"):
        if d.get("first_rule_ms", "NA") == "NA":
            continue
        t = int(d["first_rule_ms"]) // 10
        a, b = [peek(int(d[k]), t) for k in ("C3", "comparator")]
        joint = a is not None and b is not None
        row = {
            k: d[k]
            for k in (
                "block_id",
                "comparison",
                "C3",
                "comparator",
                "first_state_ms",
                "first_drive_ms",
                "outcome",
            )
        }
        row.update(
            tick=t,
            both_deciding=joint,
            in_common=10 * t < 2 * int(d["common_steps"]),
            same_visible=joint and a["inputs"] == b["inputs"],
            same_features=joint and a["features"] == b["features"],
            same_history=joint and a["history"] == b["history"],
            earlier_state=d["prior_state_divergence"],
            selected_difference_ms=d["first_selected_ms"],
        )
        for n, s in (("left", a), ("right", b)):
            for k in ("inputs", "features", "history", "action", "ids", "candidate"):
                row[n + "_" + k] = s[k] if s else None
        compared.append(row)
    return compared


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=("D", "V"))
    ap.add_argument("dest", type=Path)
    ap.add_argument("--reports", default=REPORT, type=Path)
    args = ap.parse_args()
    raw = Path.home() / "rua-experiments" / ("r37-progress-20261229-v1-" + args.stage)
    pairs = collect(args.reports / args.stage, raw)
    csvfile(args.dest, pairs, columns=None if pairs else ["block_id", "comparison", "tick"])
