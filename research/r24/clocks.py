"""Stage locked observer dependencies, verify a new Hyper-V generation. Never set a clock."""

import json
import os
import sys
import time
from pathlib import Path

from native_stage import digest


def prepare(e, o, t):
    tools = e / "tools"
    observer = o / "observer"
    pin = json.loads((e / "lock.json").read_text())["program"]

    def read(n):
        p = tools / (n + ".py")
        assert digest(p) == pin[str(p)]
        return p.read_text()

    src = read("common22")
    (observer / "common22.py").write_text(
        "\n".join(src.splitlines()[:2])
        + """
R,O,T=[D(os.environ[k]) for k in ('R','O','T')]
"""
        + src[src.index("def git") : src.index("def readplan")]
    )
    (observer / "sync22.py").write_text(read("sync22"))
    z = read("lease22")
    (observer / "lease22.py").write_text(
        z[: z.index("def past")]
        + """
def past():
 a=lines(O/'host.jsonl')[-40:]
 assert a[-1]['at']-a[0]['at']>35e9
 assert all(x['boot']==snap()['boot'] and x['no_step'] and x['ok'] for x in a)
 assert all(0<v['end']-u['at']<2e9 for u,v in zip(a,a[1:]))
 assert 0<time.monotonic_ns()-a[-1]['end']<2e9
 assert max(x['real']-x['end'] for x in a)-min(x['real']-x['at'] for x in a)<=EPS
 return dict(first=a[0],last=a[-1],count=len(a))
"""
        + z[z.index("def validate") :]
    )
    sys.path.append(str(observer))
    from common22 import snap
    from lease22 import past, verify

    p = t / "identity"
    if not p.exists():
        p.write_text(json.dumps(dict(boot=snap()["boot"], ns=snap()["ns_time"])))
    past()
    start = None
    for _ in range(18):
        a = verify()
        with (o / "verify.jsonl").open("a") as f:
            print(json.dumps(a), file=f)
        print(a["ok"], a["age_s"], a["chrony_tracking_csv"][3], flush=True)
        if a["ok"] and a["age_s"] < 21:
            if (
                start
                and start["generation"] == a["generation"]
                and start["distro_invocation"] == a["distro_invocation"]
                and a["chrony_tracking_csv"][3] != start["chrony_tracking_csv"][3]
            ):
                (o / "sync1.json").write_text(json.dumps(a))
                return
            start = a
        else:
            start = None
        time.sleep(2)
    raise RuntimeError("no valid sequence")


if __name__ == "__main__":
    prepare(*(Path(os.environ[k]) for k in ("E", "O", "T")))
