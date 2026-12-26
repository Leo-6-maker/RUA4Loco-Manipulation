"""System Python only. Compare observer overhead on the actual archived WBC preview inputs."""

import csv
import json
import statistics
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from r14_observer import targeted

sys.path.insert(0, str(Path("src/rua/evaluation").resolve()))
from r1_request import preview, request  # noqa: E402


@contextmanager
def broad(listener, *unused):
    sys.setprofile(listener)
    try:
        yield
    finally:
        sys.setprofile(None)


class Inert:
    def exercise(self, data):
        out = preview(request("C2"), *data)
        self.action(1)
        return out

    def action(self, seq):
        return seq


def measure(path):
    events = [json.loads(line) for line in (path / "ros.jsonl").read_bytes().splitlines()]
    expected = next(v for _, k, v in events if k == "sys0_preview")
    end = next(t for t, k, v in events if k == "precheck")
    source = {k: v for t, k, v in events if k in ("ee", "obs") and t < end}
    data = source["ee"][1], source["obs"][1], source["obs"][0]
    test = Inert()
    code = test.exercise.__code__
    action = test.action.__code__
    records = []

    def observer(frame, kind, arg):
        if kind in ("call", "return") and frame.f_code in (code, action):
            records.append((frame.f_code.co_name, kind, frame.f_locals.get("seq")))

    for n in range(10):
        for mechanism in (broad, targeted)[:: 1 if n % 2 == 0 else -1]:
            records.clear()
            with mechanism(observer, code, action):
                start = time.perf_counter_ns()
                result = test.exercise(data)
                cost = time.perf_counter_ns() - start
            if result != expected or records != [
                ("exercise", "call", None),
                ("action", "call", 1),
                ("action", "return", 1),
                ("exercise", "return", None),
            ]:
                raise RuntimeError("output or receipt divergence")
            yield dict(
                run=path.name,
                trial=n,
                reader=mechanism.__name__,
                ms=cost / 1e6,
                windows=result["windows"],
                receipts=len(records),
            )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    output = root / "observer.csv"
    measurements = []
    for slot in ("D0", "X1"):
        (p,) = (root / slot / "runs").glob("*")
        results = list(measure(p))
        measurements += results
        print(
            slot,
            {
                key: statistics.median(r["ms"] for r in results if r["reader"] == key)
                for key in ("broad", "targeted")
            },
        )
    with output.open("x") as f:
        writer = csv.DictWriter(f, fieldnames=list(measurements[0]))
        writer.writeheader()
        writer.writerows(measurements)
