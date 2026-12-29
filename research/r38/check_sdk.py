"""Run R38 cells against the original isolated memory peer only (no plant)."""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from research.r37.sdk import isolated, sandbox, session, stimuli  # noqa:E402
from research.r38.design import matrix  # noqa:E402


def challenge(cell, peer, mode):
    for raw in stimuli(cell, peer, mode):
        r = list(raw)
        if r[0] == 95:
            r[33] = 0.08
        yield tuple(r)
    for t in (99, 100):
        r[0] = float(t)
        r[1] += 0.01
        r[2] += 0.01
        r[3] = float(time.monotonic_ns())
        yield tuple(r)


def inside():
    isolated()
    group = matrix("38A1")
    results = [session(c, "plateau", source=challenge) for c in group[:4]]
    for result in results:
        event = result["repeat"]
        sandbox.require(
            event and event["delivered"] and event["target"] == 99 and event["source"] == 95
        )
        sandbox.require((result["shadow"][-1]["actual"] == "EXTEND") == (result["arm"] == "A2"))
    results.extend(session(group[2], k) for k in ("race", "revoke", "alarm"))
    print(
        json.dumps(
            [
                {
                    k: r[k]
                    for k in (
                        "mode",
                        "arm",
                        "delay_ms",
                        "revision",
                        "book",
                        "terminal",
                        "denied",
                        "rejected",
                        "withdrawals",
                        "choices",
                        "received",
                        "source_ticks",
                    )
                }
                for r in results
            ],
            indent=2,
        )
    )


if __name__ == "__main__":
    if sys.argv[1:] == ["--memory"]:
        inside()
    elif not sys.argv[1:]:
        prefix, separator, _ = sandbox.INNER.partition("exec .venv/bin/python")
        sandbox.require(bool(separator) and Path.cwd() == ROOT)
        os.execvpe(
            "flock",
            [
                "flock",
                "-n",
                str(Path.home() / ".cache/rua/r35-physics.lock"),
                "unshare",
                "-Urnimpf",
                "--mount-proc",
                "bash",
                "-c",
                prefix + "exec .venv/bin/python -I -B research/r38/check_sdk.py --memory",
            ],
            dict(
                PATH="/usr/bin:/usr/sbin:/bin",
                HOME=str(Path.home()),
                LANG="C.UTF-8",
                TMPDIR="/tmp",
                RUA_HOST_NET=os.readlink("/proc/self/ns/net"),
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
            ),
        )
    else:
        raise SystemExit("no arguments")
