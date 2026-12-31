"""Read-only R36 witness, including the last good proposal of the interrupted cell."""

import argparse
import os
from pathlib import Path

from research.r35b.b13_evidence import restore
from research.r36_joint.lock import plugin
from research.r36b.allocation import allocations
from research.r36b.g1.replay import replay

from .records import J1, check, data, digest, rows, save, sha

SEAL = "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182"
SPENT = "21ad0e63981ca0f8b8fb446d345bfa166f6d77888ed50fd7bbdaf48bc5d3ca6b"


def verify_raw(raw, spent):
    index = rows(J1 / "raw_index.csv")
    check(sha(spent) == SPENT and not spent.is_symlink(), "prior one-shot marker")
    check(sha(raw / "batch-seal.json") == SEAL, "prior seal")
    check(len(index) == 1362 and len({e["path"] for e in index}) == 1362, "prior index")
    files = list(raw.rglob("*"))
    check(not any(p.is_symlink() for p in files), "prior link")
    check(
        {p.relative_to(raw).as_posix() for p in files if p.is_file()} == {e["path"] for e in index},
        "prior file set",
    )
    for e in index:
        p = raw / e["path"]
        check(
            p.resolve() == p and p.stat().st_size == int(e["size"]) and sha(p) == e["sha256"],
            "prior file",
        )
    check(allocations() == data(raw / "assigned.json"), "prior order")
    return dict(
        index=sha(J1 / "raw_index.csv"),
        files=len(index),
        bytes=sum(int(e["size"]) for e in index),
        batch=SEAL,
        spent=SPENT,
    )


def reproduce(raw):
    out = []
    for c in allocations()[:22]:
        d = raw / c["run_id"]
        r = data(d / "record.json")
        s = restore(d, r)
        a = replay(c, s, r, h2=plugin(c))
        usable = sum(not f["protected"] for f in r["vision"])
        out.append(
            dict(
                order=c["order"],
                arm=c["arm"],
                policy=c["policy"],
                schedule=c["scheduler"],
                registered=digest(c),
                identity=digest(r["binding"]["policy"]),
                inputs=sha(d / "feed.bin"),
                record=sha(d / "record.json"),
                trace=digest(r["proposals"]),
                summary=digest(r["policy"]),
                live_frames=usable,
                protected=len(r["vision"]) - usable,
                proposals=len(r["proposals"]),
                through=r["proposals"][-1]["tick"],
                sent=len(s.sent),
                withdrawn=len(s.withdrawn),
                receiver=sha(d / "events.csv"),
                terminal_record=s.terminal_cause,
                replay=digest(a),
            )
        )
        print("frozen replay", out[-1]["order"], c["arm"], out[-1]["proposals"], flush=True)
    check(out[-1]["through"] == 3776 and sum(x["protected"] for x in out) == 1, "safety prefix")
    check(sum(x["sent"] for x in out) == 2464 and sum(x["withdrawn"] for x in out) == 9, "journal")
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    args = p.parse_args()
    raw = Path(os.environ["RAW"])
    checked = verify_raw(raw, Path(os.environ["SPENT"]))
    save(args.output, dict(original=checked, frozen=reproduce(raw)))


if __name__ == "__main__":
    main()
