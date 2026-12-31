"""Paper-only R38 index over static observations. No control, transport or subprocess."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from .audit_contact import ROOT, csvbytes, read, require
from .opportunities import ARMS, NA, opportunity_tables, unique

RETIRED = "HISTORICAL_ONLY"


def deny_launch(_request):
    """No permission object and no path to an executor, including for a valid index."""
    raise PermissionError("GLOBAL_STOP: index only. No physical or dynamics authority.")


def sha(doc):
    return hashlib.sha256(
        json.dumps(
            doc, separators=(",", ":"), sort_keys=True, ensure_ascii=True, allow_nan=False
        ).encode()
    ).hexdigest()


def features(v, step):
    keep = (
        "tick",
        "placement",
        "epoch",
        "version",
        "source",
        "age_ms",
        "source_ok",
        "history_ok",
        "confirmed_steps",
        "active",
        "ready",
        "tcp",
        "xyzw",
        "yaw",
        "goal",
        "xyz",
        "wxyz",
        "pad_proxy",
        "surface_proxy",
        "stable6",
        "native_dz",
        "native_op",
        "native_digest",
    )
    return sha(
        dict(
            {k: v[k] for k in keep},
            iters=step["iters"],
            wait_age=step["wait_age"],
            wait_count=step["wait_count"],
        )
    )


def pick(step, used):
    """At most one control per condition per task. No future predicate."""
    labels = []
    if step["first_all"]:
        labels.append("first_any")
    for other in ARMS[:3]:
        if step["live_C3"] and step["live_" + other] and step["C3"] != step[other]:
            labels.append("C3_vs_" + other)
    if step["all_before"] and step["down"]:
        tests = {
            "consensus_positive": step["common"] and not step["negative"] and not step["first_all"],
            "pending_activity": step["why"] == "unconfirmed",
            "stale": step["estimate"] and not step["usable"],
            "blocked_risk": step["risk"] and not step["risk_common"],
        }
        for key, value in tests.items():
            if value and key not in used:
                labels.append(key)
    require(not used.intersection(labels), "repeated primary split")
    used.update(labels)
    return labels


def pilot(root):
    visible = unique(read(root / "visible.csv"), "name", "tick")
    points = []
    coverage = []
    for stage in ("D", "V"):
        cases, steps, _ = opportunity_tables(stage, root)
        by = defaultdict(list)
        for step in steps:
            by[step["name"]].append(step)
        for case in cases:
            name = case["name"]
            if case["started"] != "1":
                require(not by[name], "non-start cannot produce a prefix")
                coverage.append(
                    dict(
                        name=name,
                        stage=stage,
                        block=case["block_id"],
                        n=0,
                        why="not_started",
                        labels=NA,
                    )
                )
                continue
            used = set()
            n = 0
            previous = -1
            for z in by[name]:
                require(int(z["tick"]) > previous, "prefix order")
                previous = int(z["tick"])
                labels = pick(z, used)
                if not labels:
                    continue
                v = visible[name, z["tick"]]
                n += 1
                live = {k: z[k] if z["live_" + k] else NA for k in ARMS}
                points.append(
                    dict(
                        name=name,
                        block=z["block_id"],
                        recorded_arm=z["arm"],
                        place=z["placement"],
                        tick=z["tick"],
                        source=z["source"],
                        epoch=z["epoch"],
                        version=z["version"],
                        labels=" ".join(labels),
                        all_before=z["all_before"],
                        **live,
                        lower_mm=z["lower"],
                        progress_mm=z["progress"],
                        local_signature=features(v, z),
                        stream_through_sha=v["stream_sha"],
                        decisions_before_sha=v["decisions_before_sha"],
                        selector_input_sha=v["native_digest"],
                        scope=RETIRED,
                        can_launch=0,
                        alternative_outcome=NA,
                    )
                )
            why = "indexed" if n else "no_placement" if not by[name] else "no_selected_prefix"
            coverage.append(
                dict(
                    name=name,
                    stage=stage,
                    block=case["block_id"],
                    n=n,
                    why=why,
                    labels=" ".join(sorted(used)) or NA,
                )
            )
    return points, coverage


def legacy(root):
    """Use published J1 witnesses. No hindsight selection, no new execution."""
    directory = root.parent / "screen"
    idx = unique(read(directory / "first.csv"), "order", "rule")
    witnesses = json.loads((directory / "witnesses.json").read_bytes())
    by = defaultdict(dict)
    names = dict(zip(("original", "limit", "stall", "budget"), ARMS, strict=True))
    for h in witnesses:
        k = str(h["order"]), h["rule"]
        require(
            sha(h) == idx[k]["hash"] and idx[k]["score_alternative"] == NA, "J1 witness mismatch"
        )
        if h["rule"] in names:
            by[k[0]][names[h["rule"]]] = h
    out = []
    for order, group in by.items():
        require(set(group) == set(ARMS), "missing comparator")
        base = group["C0"]
        cut = min(q["through"] for q in group.values())
        windows = [[w for w in q["witnesses"] if w["tick"] <= cut] for q in group.values()]
        distinct = False
        local = None
        for rec in zip(*windows, strict=True):
            keys = {sha({k: v for k, v in w.items() if k != "action"}) for w in rec}
            require(len(keys) == 1 and not distinct, "broken common prefix")
            distinct = len({w["action"] for w in rec}) > 1
            local = keys.pop()
        if distinct:
            require(
                all(w[-1]["tick"] == cut and w[-1]["source"] <= cut for w in windows), "nonlocal"
            )
        hashes = {q["visible_sha256"] for q in group.values() if q["through"] == cut}
        require(
            len(hashes) == 1 and (not distinct or any(q["difference"] for q in group.values())),
            "published prefix",
        )
        out.append(
            dict(
                name="J1-" + order.zfill(2),
                block=base["block"],
                recorded_arm=base["arm"],
                through=cut,
                first_split=cut if distinct else None,
                **{
                    k: w[-1]["action"] if distinct else NA
                    for k, w in zip(group, windows, strict=True)
                },
                local_signature=local if distinct else None,
                stream_through_sha=hashes.pop(),
                scope=RETIRED,
                can_launch=0,
                alternative_outcome=NA,
            )
        )
    return out


def audit(root=ROOT, dest=None):
    points, cases = pilot(root)
    history = legacy(root)
    unique(points, "name", "tick")
    require(len(cases) == 128 and len(history) == 9, "missing population")
    if dest:
        dest.mkdir(mode=0o700, exist_ok=False, parents=True)
    for label, table in dict(points=points, coverage=cases, history=history).items():
        data = csvbytes(table)
        if dest:
            with (dest / (label + ".csv")).open("xb") as f:
                f.write(data)
        else:
            require(
                (root / "r38" / (label + ".csv")).read_bytes() == data, "changed index " + label
            )
    print(
        "Index",
        len(points),
        "local signatures",
        len({p["local_signature"] for p in points}),
        "J1 splits",
        sum(h["first_split"] is not None for h in history),
    )
    print(Counter(k for p in points for k in p["labels"].split()))
    print(Counter(p["why"] for p in cases))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", type=Path)
    audit(dest=parser.parse_args().write)
