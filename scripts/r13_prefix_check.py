"""One registered offline check of two pre-key prefixes. No launch API."""

from dataclasses import asdict

from r7_common import R6, git, lines, require, rows, sha, write
from r13_startup_review import R02, RUN, progress

from rua.evaluation.r2 import table
from rua.evaluation.startup import before_locomotion


def small_window(folder):
    publish = next(t for t, k, v in lines(folder / "ros.jsonl") if k == "key" and v == "1")
    data = table(folder, "sim2")
    limited = (
        (float(r[1]), int(r[3]), int(r[4]), int(r[86]))
        for r in data
        if r[3] in (3, 10, 15, 16) and r[1] <= publish
    )
    n = len(progress(1)) + len(progress(2)) - 1
    result = before_locomotion(limited, publish, n)
    return dict(
        run=folder.name,
        issue_s=publish,
        cycle_budget=n,
        **asdict(result),
        source=sha(folder / "sim2.bin"),
        transport=sha(folder / "ros.jsonl"),
    )


def main():
    out = R02 / "prefix"
    out.mkdir()
    write(
        out / "intent.json",
        dict(
            revision=git("rev-parse", "HEAD"),
            scope="no graph, prefix analysis",
            change="Cut off telemetry before emission, not the later key read or process exit",
            exclude="Use of future completion or final trial status to distinguish startup progress",
            consequence="If distinct, propose a real FSM readiness receipt instead of an elapsed delay",
        ),
    )
    data = [small_window(d) for d in [RUN, next(R6.glob("runs/*83e643a0"))]]
    rows(out / "comparison.csv", data)
    require([d["label"] for d in data] == ["WAIT", "COUNT_REACHED"], "prefix")
    print([(d["completed_cycle"], d["relative_cycles"], d["label"]) for d in data])


if __name__ == "__main__":
    main()
