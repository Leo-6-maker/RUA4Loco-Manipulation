"""Read-only same-input cuts. Never continue into an alternate physical future."""

from dataclasses import asdict

from research.r35b.b13_evidence import restore
from research.r36b.runtime import effective
from research.r37.design import request_for
from research.r37.records import check, data, digest
from research.r38.camera import reconstruction

from .stance import select


def compare(c, folder, r, other, *, test_next=False, through=None):
    req = request_for(c)
    model = select(req, other)
    s = restore(folder, r)
    if c.get("campaign"):
        _, sensor = reconstruction(c, req, r, s)
    else:
        from research.r36b.vision import VisionStream

        sensor = VisionStream(c["vision_seed"])
    cursor = iter(zip(s.rows, s.visibility_ns, r["vision"], strict=True))
    count = 0
    last = None

    def ingest():
        (raw, ns), visible, obs = next(cursor)
        f = sensor.push(raw, ns, visible)
        check(f.audit() == obs and not f.protected, "camera audit")
        model.ingest(f, effective(c, f.tick)[1])
        return f

    def propose(f):
        xy, version = effective(c, f.tick)
        return model.propose(
            f.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=f.source_tick,
            vision_age_ms=f.vision_age_ms,
        )

    def windows():
        return [x for x in model.shadow if x.get("kind") == "overlap"]

    def result(fork):
        return dict(
            arm=c["arm"],
            compared=other,
            decisions=count,
            last=last,
            divergence=fork,
            windows=windows(),
            alternative_at42=None,
        )

    for p in r["proposals"]:
        t = p["tick"]
        if through is not None and t > through:
            break
        f = ingest()
        while f.tick < t:
            f = ingest()
        check(f.tick == t and f.row, "timeline")
        if p["proposal"] is None:
            continue
        alt = propose(f)
        last = t
        if digest(asdict(alt)) != digest(p["proposal"]):
            fork = dict(
                tick=t,
                source=f.source_tick,
                actual=p["proposal"],
                alternate=asdict(alt),
                state=p["state"],
            )
            answer = result(fork)
            if test_next and alt.reason == "R39_WAIT_NEW":
                # A diagnostic of the next source only on pre-existing publications
                # before the recorded first different send. Never feed a later effect.
                bound = s.sent.get(int(p["packet"][1]), {}).get("send_ns")
                answer["prewrite_probe"] = None
                if bound is not None:
                    model.commit(alt)
                    f = ingest()
                    if f.tick == t + 1 and max(f.arrival_ns, f.row[3], f.visible_ns) <= bound:
                        nxt = propose(f)
                        answer["prewrite_probe"] = dict(
                            next=asdict(nxt),
                            window=windows()[-1],
                            lead_ms=(bound - f.visible_ns) / 1e6,
                        )
            return answer
        if p["state"] == "withdrawn":
            model.withdraw(alt, p["reason"])
        elif p["state"] in ("idle", "sent"):
            model.commit(alt)
            if alt.cid:
                model.sent(alt, s.sent[alt.cid])
        else:
            model.unresolved(alt)
        count += 1
    return result(None)


def history():
    from research.r38.design import matrix, target

    out = []
    for stage, n, arms in (
        ("38R1", 4, ("P10", "P11")),
        ("38A1", 7, ("P11",)),
        ("38A2", 6, ("P11",)),
    ):
        c = matrix(stage)[n - 1]
        folder = target(stage) / c["run_id"]
        r = data(folder / "record.json")
        check(c["arm"] == "C2", "wrong history")
        for arm in arms:
            out.append(dict(block=c["block_id"], **compare(c, folder, r, arm, test_next=True)))
    return out


if __name__ == "__main__":
    import json

    print(json.dumps(history(), ensure_ascii=False, sort_keys=True, indent=2))
