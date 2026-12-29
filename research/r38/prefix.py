"""Replay only as far as the first same-input fork. No policy continuation."""

from dataclasses import asdict

from research.r35b import b13_evidence
from research.r36b.runtime import effective
from research.r37.design import request_for
from research.r37.records import check, digest

from .camera import variant
from .history import original, samples


def probe(name, arm, stop):
    folder, c, rec, _ = original(name)
    obs = iter(samples(folder, c, rec, stop))
    s = b13_evidence.restore(folder, rec)
    m = variant(request_for(c), arm)
    for i, p in enumerate(rec["proposals"]):
        t = p["tick"]
        for f in obs:
            xy, version = effective(c, f.tick)
            m.ingest(f, version)
            if f.tick == t:
                break
        check(t == f.tick and f.row and p["proposal"], "missing prefix")
        q = m.propose(
            f.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )
        if digest(asdict(q)) != digest(p["proposal"]):
            check(
                m.forked
                and m.shadow[-1]["tick"] == t
                and tuple(p["packet"]) == tuple(m.shadow[-1]["base_packet"]),
                "unexplained fork",
            )
            return dict(
                name=name,
                method=arm,
                matching=i,
                fork=t,
                reason=q.reason,
                old=p["packet"],
                new=list(q.packet),
                visible=m.shadow[-1],
            )
        if p["state"] == "withdrawn":
            m.withdraw(q, p["reason"])
        else:
            m.commit(q)
            if q.cid:
                m.sent(q, s.sent[q.cid])
        if t == stop:
            return dict(name=name, method=arm, matching=i + 1, fork=None)
    raise ValueError("missing endpoint")


if __name__ == "__main__":
    import json

    out = []
    for name, ctrl, method, t in (("D14", "C3", "A3", 3619), ("D25", "C2", "A2", 2114)):
        a = probe(name, ctrl, t)
        b = probe(name, method, t)
        check(a["fork"] is None and b["fork"] == t, "stale wait not reproduced")
        out.extend((a, b))
    print(json.dumps(out, indent=2, sort_keys=True))
