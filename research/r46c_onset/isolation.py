"""Remove disposition and future before a second replay, then perturb one input at a time.
All changes are transient in memory. No writes to source files or restoration of a live process.
"""

import argparse
from bisect import bisect_right
from pathlib import Path
from types import SimpleNamespace

from research.r46c.archives import load, require, save

from .prefix import Boundary, before_write, cut, split
from .recount import OUT, rows
from .sources import g2_rows


def abridge(s, rec, cid, i, j):
    gate = s.checks[cid]["gate_ns"]
    end = bisect_right(s.visibility_ns, gate)
    s.rows = s.rows[:end]
    s.visibility_ns = s.visibility_ns[:end]
    s.decisions = s.decisions[: j + 1]
    s.observed = s.observed[: j + 1]
    s.checks = {k: v for k, v in s.checks.items() if k <= cid}
    s.checks[cid].pop("state")
    s.sent = {k: v for k, v in s.sent.items() if k < cid}
    s.withdrawn = {k: v for k, v in s.withdrawn.items() if k < cid}
    journal = [dict(v) for v in s.journal.entries() if v["request"] <= cid]
    require(journal[-1]["request"] == cid and journal[-1]["terminal_ns"] > gate, "target")
    journal[-1].pop("state")
    journal[-1]["terminal_ns"] = None
    s.journal = SimpleNamespace(entries=lambda: journal)
    s.terminal_ns = s.terminal_cause = None
    s.fences = [v for v in s.fences if v["ns"] <= gate]
    require(not s.revocation, "unexpected revocation")
    x = rec["xr"]
    requests = [v for v in x["requests"] if v["cid"] <= cid]
    keep = "cid epoch tool owner payload_sha256 request_id attempted start_ns dispatch_ns".split()
    requests[-1] = {n: requests[-1][n] for n in keep}
    xr = dict(session=x["session"], owners=x["owners"][:1], requests=requests)
    s.host = SimpleNamespace(evidence=xr)
    prop = rec["proposals"][: j + 1]
    for k in ("state", "reason"):
        prop[-1].pop(k, None)
    return dict(binding=rec["binding"], xr=xr, vision=rec["vision"][:i], proposals=prop)


def test(d, c, proof):
    from research.r44 import runtime

    cid, i, j = [int(proof[n]) for n in ("cid", "visible", "prefix_decisions")]
    rec = load(d / "record.json")
    s = runtime.b13_evidence.restore(d, rec)
    mini = abridge(s, rec, cid, i, j)
    m, sensor, window, history, vote, ni, nj, _ = cut(runtime, c, s, mini)
    require((ni, nj) == (i, j), "window")
    q, clock, auth, p = before_write(s, i, j, history)
    b = Boundary(m, sensor, window, q, clock, history, auth, p)
    _, _, h = split(b, vote)
    require(h == proof["snapshot_sha256"], "suffix leak")
    tests = [
        (s.checks[cid], "current_epoch", 0),
        (s.checks[cid], "latest_tick", 0),
        (s.checks[cid], "op", 1),
        (s.checks[cid], "active_owner", None),
        (s.checks[cid], "gate_ns", 1),
        (s.checks[cid], "authorized", False),
        (mini["xr"]["requests"][-1], "payload_sha256", ""),
        (s.journal.entries()[-1], "terminal_ns", clock[-1] - 1),
        (s.journal.entries()[0], "digest", ""),
        (mini["xr"]["requests"][0], "correlated", False),
    ]
    out = dict(block=c["block_id"], abridged_equal=int(h == proof["snapshot_sha256"]))
    for obj, name, bad in tests:
        original = obj[name]
        require(original != bad, "no mutation")
        obj[name] = bad
        try:
            before_write(s, i, j, history)
        except ValueError:
            out["rejected_" + name] = 1
        else:
            raise ValueError("undetected " + name)
        finally:
            obj[name] = original
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    save(
        args.out,
        [
            test(d, c, r)
            for (_, d, c, _, _), r in zip(
                g2_rows(args.root), rows(OUT / "prefix_check.csv"), strict=True
            )
        ],
    )
