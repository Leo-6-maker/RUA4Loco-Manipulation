"""Read-only lease diagnostic, no native graph and no authorization output."""

import json
import os
import sys
import time
from pathlib import Path

from r22_clock_guard import discipline, healthy, timer, unbroken


def run(o):
    sys.path.insert(0, str(o / "observer"))
    from common22 import snap
    from sync22 import gen, verify

    ref = json.loads((o / "leases/V2/start.json").read_text())["proof"]
    proof = verify()
    fd, _ = timer()
    start = time.monotonic()
    n = 0
    glitches = []
    try:
        with (o / "passive.jsonl").open("x") as out:
            while time.monotonic() - start < 85:
                t = time.monotonic_ns()
                kernel = discipline()
                ids = gen()
                ok = unbroken(fd)
                same = snap()["boot"] == ref["start"]["boot"]
                flags = dict(
                    timer=ok, kernel=healthy(kernel), generation=ids == ref["generation"], boot=same
                )
                row = dict(t=t, end=time.monotonic_ns(), flags=flags, ids=ids, kernel=kernel)
                if not all(flags.values()):
                    row["detail"] = [
                        r
                        for p in ("udp6", "unix")
                        for r in Path("/proc/net", p).read_text().splitlines()
                        if "chronyd.sock" in r or ":0143 " in r
                    ]
                    glitches.append(row)
                print(json.dumps(row), file=out)
                n += 1
                time.sleep(0.005)
    finally:
        os.close(fd)
    d = dict(n=n, first=proof, last=verify(), glitches=glitches)
    (o / "passive.json").write_text(json.dumps(d, indent=2))
    print(n, len(glitches))


if __name__ == "__main__":
    run(Path(os.environ["O"]))
