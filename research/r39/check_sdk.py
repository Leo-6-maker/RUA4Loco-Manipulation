"""Run R39 cells against the original isolated memory peer only (no plant)."""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
from research.r37.sdk import isolated, sandbox, session  # noqa:E402
from research.r39.design import matrix  # noqa:E402


def inside():
    isolated()
    group = matrix("39G0")
    results = [session(group[i], "plateau") for i in (4, 5)]
    results.extend(session(group[5], k) for k in ("race", "revoke", "alarm"))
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
                prefix + "exec .venv/bin/python -I -B research/r39/check_sdk.py --memory",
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
