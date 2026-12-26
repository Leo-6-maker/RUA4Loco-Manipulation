"""Same archived D0 input prefixes with Python profiling. No ROS, simulated outputs or dispatch."""

import ast
import statistics
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns

from r7_common import lines, read, require, rows, write
from r10_campaign import index
from r14_audit import OUT
from r14_cursor import ROW, ControlCursor, post_event
from r14_ready import check
from r14_score import runpath

from rua.evaluation.r2 import table


def historical(revision):
    data = subprocess.check_output(["git", "show", revision + ":scripts/r14_online.py"])
    node = next(
        t for t in ast.parse(data).body if isinstance(t, ast.FunctionDef) and t.name == "controls"
    )
    env = {"struct": struct, "check": check}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "recorded-controls", "exec"), env)
    return env["controls"]


def probe(frame, kind, arg):
    if kind in ("call", "return") and frame.f_code in (historical.__code__, probe.__code__):
        raise AssertionError


def main():
    slot = OUT / "D0"
    require(
        index(slot) == read(OUT / "D0.seal") and not read(slot / "verdict.json")["qualified"],
        "failed D0",
    )
    path = runpath(slot)
    journal = lines(path / "startup.jsonl")
    checks = [x for x in journal if x["event"] == "CHECK"]
    done = next(x for x in journal if x["event"] == "DONE")
    ros = lines(path / "ros.jsonl")
    require([v for t, k, v in ros if k == "published"] == ["0"], "no key 1")
    old = historical(read(slot / "admission.json")["revision"])
    table2 = table(path, "sim2")
    pid = int(table2[0, 2])
    evidence = []
    timings = []
    for item in checks:
        f = item["facts"]
        ages = [1000 * (item["mono"] - v) for v in f["times"]]
        evidence.append(
            dict(
                cycle=f["cycle"],
                sample=f["sample"],
                wall=item["mono"],
                control_ms=ages[0],
                hand_ms=ages[3],
                arm_ms=ages[4],
                odom_ms=ages[5],
                within_100ms=max(ages) <= 100,
                after_completion=post_event(
                    done["receipt"],
                    dict(zip(("arm", "odom"), f["times"][4:], strict=True)),
                    f["times"][0],
                    f["times"][3],
                ),
            )
        )
    require(
        [e["within_100ms"] for e in evidence] == [True, True, False]
        and not any(e["after_completion"] for e in evidence),
        "failed before publish",
    )
    dest = OUT / "development"
    dest.mkdir()
    rows(dest / "ages.csv", evidence)
    buf = (path / "sim2.bin").read_bytes()
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        for trial in range(8):
            cursor = None
            offset = 0
            with (folder / "sim2.bin").open("wb", buffering=0) as f:
                f.truncate(len(buf))
                for e in evidence:
                    size = ROW.size * (
                        1
                        + int(
                            table2[(table2[:, 3] == 10) & (table2[:, 86] == e["cycle"]), 0].item()
                        )
                    )
                    f.write(buf[offset:size])
                    offset = size
                    if cursor is None:
                        cursor = ControlCursor(folder, pid)
                    values = {}
                    work = [
                        ("scan", lambda: old(folder, pid, "0")),
                        ("cursor", lambda cursor=cursor: cursor.update("0")),
                    ]
                    for name, fn in work[:: 1 if trial % 2 == 0 else -1]:
                        sys.setprofile(probe)
                        try:
                            start = perf_counter_ns()
                            values[name] = fn()
                            elapsed = perf_counter_ns() - start
                        finally:
                            sys.setprofile(None)
                        timings.append(
                            dict(trial=trial, cycle=e["cycle"], reader=name, ms=elapsed / 1e6)
                        )
                    require(values["scan"] == values["cursor"], "reader parity")
    rows(dest / "timing.csv", timings)
    summary = {
        name: statistics.median(
            sum(x["ms"] for x in timings if x["trial"] == i and x["reader"] == name)
            for i in range(8)
        )
        for name in ("scan", "cursor")
    }
    write(
        dest / "summary.json",
        dict(median_combined_reader_ms=summary, projections_identical=True, attempts=0),
    )
    print(evidence, summary)


if __name__ == "__main__":
    main()
