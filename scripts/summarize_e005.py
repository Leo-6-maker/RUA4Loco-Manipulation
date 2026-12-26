"""Episode-level denominators, paired contrasts, failure paths and trigger-conditioned panels."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path
from statistics import mean

from check_e005 import ROOT, lines, need, read, sha

from rua.evaluation.record import revision, run_dir, write_json


def metric(rows):
    n = len(rows)

    def count(name):
        return sum(r[name] for r in rows)

    def avg(name):
        v = [r[name] for r in rows if r[name] is not None]
        return round(mean(v), 5) if v else None

    pos = count("reported")
    return dict(
        n=n,
        physical=count("task_success"),
        reported=pos,
        false=count("false_success"),
        retries_started=count("retry_started"),
        recovered=count("recovered"),
        stops=count("safety_stop"),
        invalid_requests=count("invalid_followups"),
        accepted_invalid=count("invalid_accepted"),
        exhausted=count("budget_exhausted"),
        calls=count("calls"),
        avg_calls=avg("calls"),
        avg_s=avg("duration"),
        avg_retry_to_end_s=avg("recovery_s"),
        retries=count("retries"),
        fully_triggered=count("all_triggered"),
        missed_events=sum(r["planned"] - r["triggered"] for r in rows),
        terminal=dict(Counter(r["terminal"] for r in rows)),
    )


def analyze(d, output):
    cfg = read(d / "schedule.json")
    rows = lines(d / "results.jsonl")
    need(sha(d / "results.jsonl") == read(d / "seal.json")["files"]["results.jsonl"], d)
    complete = [r for r in rows if r["status"] == "complete"]
    group = cfg["group"]
    ref = {(r["seed"], r["case"], r["arm"]): r for r in complete}
    result = dict(
        run=d.name,
        group=group,
        seal=sha(d / "seal.json"),
        commit=cfg["git_commit"],
        n=len(rows),
        technical=len(rows) - len(complete),
        arms={},
        cases={},
        triggers={},
        paired={},
    )
    cases = list(dict.fromkeys(r["case"] for r in rows))
    for a in cfg["config"]["arms"]:
        sub = [r for r in complete if r["arm"] == a]
        result["arms"][a] = metric(sub)
        result["cases"][a] = {k: metric([r for r in sub if r["case"] == k]) for k in cases}
        if group != "development":
            result["triggers"][a] = metric([r for r in sub if r["all_triggered"]])
        comparisons = {}
        for b in ("direct", "repair", "adaptive"):
            pairs = [
                (r, ref[r["seed"], r["case"], b]) for r in sub if (r["seed"], r["case"], b) in ref
            ]
            wins = [r["case"] for r, t in pairs if r["task_success"] and not t["task_success"]]
            losses = [r["case"] for r, t in pairs if not r["task_success"] and t["task_success"]]
            both = [(r, t) for r, t in pairs if r["task_success"] and t["task_success"]]
            comparisons[b] = dict(
                n=len(pairs),
                wins=dict(Counter(wins)),
                losses=dict(Counter(losses)),
                both_success=len(both),
                both_fail=len(pairs) - len(both) - len(wins) - len(losses),
                common_success_delta_calls=round(mean(r["calls"] - t["calls"] for r, t in both), 4)
                if both
                else None,
                common_success_delta_s=round(
                    mean(r["duration"] - t["duration"] for r, t in both), 4
                )
                if both
                else None,
            )
        result["paired"][a] = comparisons
    if group == "confirmation":
        detail = []
        for r in complete:
            p = d / "runs" / r["run"]
            first = None
            timings = []
            for event in lines(p / "events.jsonl"):
                if event["kind"] == "recovery" and event["data"].get("state"):
                    timings.append(event["data"]["state"]["speed"])
                if first is None and event["kind"] == "result" and event["data"]["failure_code"]:
                    first = event["data"]["request_id"]
            missing = sorted(
                set(range(r["planned"])) - {e["index"] for e in read(p / "injections.json")}
            )
            detail.append(
                dict(
                    **{
                        k: r[k]
                        for k in (
                            "run",
                            "arm",
                            "case",
                            "seed",
                            "task_success",
                            "reported",
                            "false_success",
                            "safety_stop",
                            "first_error",
                            "first_error_s",
                            "terminal",
                            "calls",
                            "duration",
                            "wall_s",
                            "retries",
                            "recovery_s",
                            "budget_exhausted",
                            "invalid_followups",
                            "invalid_accepted",
                            "recovered",
                            "triggered",
                            "planned",
                            "terminal_error_mm",
                        )
                    },
                    first_failed_call=first,
                    untriggered_indices="|".join(map(str, missing)),
                    last_decision_speed=timings[-1] if timings else None,
                )
            )
        with (output / "confirmation.csv").open("x", newline="") as f:
            w = csv.DictWriter(f, fieldnames=detail[0], lineterminator="\n")
            w.writeheader()
            w.writerows(detail)
    return result


def main(names):
    output = run_dir(ROOT, "summary")
    print(output, flush=True)
    summary = {}
    for name in names:
        d = ROOT / name
        result = analyze(d, output)
        group = result["group"]
        summary[group] = result
        for a, r in result["arms"].items():
            print(
                group,
                a,
                r["physical"],
                r["recovered"],
                r["retries_started"],
                r["avg_s"],
                r["avg_calls"],
                r["avg_retry_to_end_s"],
            )
    write_json(output / "meta.json", dict(**revision(), script=sha(Path(__file__))))
    write_json(output / "full.json", summary)
    table = []
    for group, result in summary.items():
        for a, scenes in result["cases"].items():
            for case, r in scenes.items():
                table.append(
                    dict(
                        group=group,
                        arm=a,
                        case=case,
                        **{k: v for k, v in r.items() if k != "terminal"},
                        terminal=json.dumps(r["terminal"], sort_keys=True),
                    )
                )
    with (output / "E005.csv").open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=table[0], lineterminator="\n")
        w.writeheader()
        w.writerows(table)
    compact = {k: {name: v for name, v in s.items() if name != "cases"} for k, s in summary.items()}
    (output / "E005.json").write_text(json.dumps(compact, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
