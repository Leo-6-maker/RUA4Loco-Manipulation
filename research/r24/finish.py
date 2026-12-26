"""Resume independent graph-free cells. Every failure stays in the denominator."""

import json
import sys
from pathlib import Path

from adapt import scenarios
from handoffs import rows
from launch import FREE, ownership, run
from matrix import matrix


def resume(o):
    tasks = {**dict(rows()), **dict(matrix("loop")), **dict(matrix("axis")), **dict(scenarios())}
    track = o / "remaining_design.json"
    if not track.exists():
        track.write_text(json.dumps(tasks, indent=2))
    assert json.loads(track.read_text()) == tasks
    for name, s in tasks.items():
        if (o / name).exists():
            rows_done = [
                json.loads(x)
                for x in (o / "islands.jsonl").read_text().splitlines()
                if json.loads(x)["case"] == name
            ]
            assert len(rows_done) == 1 and json.loads((o / name / "scenario.json").read_text()) == s
            continue
        try:
            run(o, name, s)
        except RuntimeError:
            if ownership() != FREE or not (o / name / "exception.log").exists():
                raise
            log = (o / name / "island.log").read_text(errors="replace")
            if "TERMINATED: overdue solve" not in log and "TERMINATED: stale decision" not in log:
                raise
            print("recorded timing veto; continuing independent cells", flush=True)
    # One new, explicitly separate attempt per technical veto. No rerun for task misses.
    for name, s in tasks.items():
        if (o / name / "exception.log").exists() and not (o / (name + "_retry")).exists():
            assert (
                "TERMINATED: overdue solve" in (o / name / "island.log").read_text()
                or "TERMINATED: stale decision" in (o / name / "island.log").read_text()
            )
            run(o, name + "_retry", s)


if __name__ == "__main__":
    resume(Path(sys.argv[1]))
