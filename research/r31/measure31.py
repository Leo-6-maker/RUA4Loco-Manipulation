"""Score complete real branches from physics and command traces. Decisions read last, for audit only."""

import collections
import hashlib
import math
import sys

import numpy as np
from paired import encode, eq, lines, load, norm
from score27 import point, read
from trials import o, obj, y


def peak(trace, end):
    if end < 500 or end >= len(trace):
        raise ValueError("incomplete second")
    w = trace[end - 500 : end + 1]
    if not np.isfinite(w).all():
        raise ValueError("missing physics")
    return float(max(w))


def ci(net, n):
    return [
        max(-1.0, net / n - math.sqrt(2 * math.log(40) / n)),
        min(1.0, net / n + math.sqrt(2 * math.log(40) / n)),
    ]


def totals(rows, arm, other):
    table = collections.Counter()
    for pair in rows:
        a, b = pair[arm], pair[other]
        table[
            "both"
            if a["clean"] and b["clean"]
            else "left"
            if a["clean"]
            else "right"
            if b["clean"]
            else "neither"
        ] += 1
    n = len(rows)
    net = table["left"] - table["right"]
    return dict(
        n=n,
        both=table["both"],
        left=table["left"],
        right=table["right"],
        neither=table["neither"],
        gain=net / n,
        interval=ci(net, n),
        missing_bounds=[
            (net - sum(int(not p[other]["known"]) for p in rows)) / n,
            (net + sum(int(not p[arm]["known"]) for p in rows)) / n,
        ],
    )


def digestrows(a):
    return hashlib.sha256(np.ascontiguousarray(a)).hexdigest()


def score(d, s, base):
    a, c = load(d)
    events = read(d / "effect.csv")
    marks = read(d / "markers.csv")
    assert marks[-1]["event"] == "simulation_end" and int(marks[-1]["step"]) == len(a)
    eq(a[:, 0], np.arange(len(a)))
    eq(c[:, 0], np.arange(len(c)) * 5 // 2)
    assert (
        np.isfinite(a).all()
        and np.isfinite(c).all()
        and abs(a[:, 1] - a[:, 0] * 0.002).max() < 1e-7
    )
    first = int(marks[3]["step"])
    assert marks[3]["event"] == "reset_OCS2" and np.all(a[first:, 4:6] == [15, 0])
    hold = int(marks[-2]["step"])
    assert (
        marks[-2]["event"] == "HOLD" and np.all(a[first:hold, 2] == 2) and np.all(a[hold:, 2] == 3)
    )
    drives = c[c[:, 0] >= first]
    state = a[drives[:, 0].astype(int)]
    u = (drives[:, 5:11] - state[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (
        drives[:, 11:17] - state[:, 85:91]
    ) * [3, 15, 15, 2, 2, 2]
    eq(u, state[:, 71:77])
    eq(u, state[:, 118:124])
    live = drives[state[:, 2] == 2]
    tail = drives[state[:, 2] == 3]
    assert np.all(live[:, 26] > live[:, 23]) and np.all(live[:, 3] <= 1e8)
    assert (
        np.all(tail[:, 5:11] == a[hold, 79:85].astype("f"))
        and not tail[:, 11:17].any()
        and not tail[:, 24].any()
    )
    p = a[:, 91:94]
    k = (2300 + s["shift"]) * 5 // 2
    pos = (p[k:] - p[k]) * 1000
    via = s["task"] == "via"
    revoke = s["task"] in ("renew", "change", "expire")
    inactive = s["task"] == "expire" or s["strategy"] == "S"
    b = (s["duration"] - 245 - (740 if via else 360)) * 5
    end = b + (3700 if via else 1800)
    assert k + end < hold and k + end + 1225 + 5 == len(a)
    z = 3.5 if s["task"] == "change" else 2
    errors = {g: norm(pos - [0, 0, g]) for g in [0, 5, z]}
    targets = {1: (0, 5), 2: (b - 1900, 5), 3: (b, z), 4: (b + 1900, 0)}
    feed = np.fromfile(d / "feed.bin").reshape(-1, 14)
    eq(feed[:, 2:5], p[k + feed[:, 0].astype(int) * 5])
    gaps = int(s["duration"] + 50 - len(feed))
    assert np.all(np.diff(feed[:, 0]) > 0) and np.all(np.diff(feed[:, 1]) > 0)
    tx = {int(r["tx"][1]): r for r in lines(d / "wire.jsonl")}
    submit = [r for r in events if r["event"] == "submit"]
    intents = [int(r["step"]) for r in marks if r["event"] == "intent"]
    releases = [int(r["tick"]) for r in events if r["event"] == "release"]
    assert releases == [(hold - k) // 5] and len(intents) == len(submit)
    raw = np.loadtxt(d / "targets.csv", delimiter=",", skiprows=1, ndmin=2)
    assert len(raw) == 1 + 51 * len(submit) and np.all(np.diff(raw[:, 0]) > 0)
    eq(raw[0, 1:4], p[first])
    paths = []
    delivery = live[:, 25]
    trace = int(sum(delivery == raw[0, 0]))
    stale = 0
    for i, (j, r) in enumerate(zip(intents, submit, strict=True)):
        key = int(r["id"])
        if (
            key not in targets
            or key in (71, 73)
            or int(r["version"]) != (2 if revoke and key != 1 else 1)
        ):
            stale += 1
        t, g = targets[key]
        assert j == k + t and j == k + 5 * int(r["tick"])
        eq(point(r, ""), p[j])
        eq(point(r, "g"), p[k] + [0, 0, g * 0.001])
        wire = tx[key]["tx"]
        assert (
            wire[0] == 1
            and wire[3] * 5 == t
            and wire[4] == 0
            and wire[5] == g * 0.001
            and wire[10] == s["token"]
        )
        part = raw[1 + 51 * i : 52 + 51 * i]
        prev = raw[51 * i, 1:]
        eq(part[0, 1:], prev)
        cmd = point(r, "u")
        frac = np.linspace(0, 1, 51)[:, None]
        np.testing.assert_allclose(
            part[:, 1:4],
            prev[:3] + cmd / 1000 * frac**3 * (10 - 15 * frac + 6 * frac**2),
            atol=1e-12,
            rtol=0,
        )
        assert np.all(part[:, 4:] == prev[3:]) and norm(cmd) <= 10
        use = live[delivery == part[0, 0]]
        assert len(use) and np.all(use[:, 24] == 51) and np.all(use[:, 27:34] == part[-1, 1:])
        assert j <= use[0, 0] < j + 50 and np.all(np.diff(use[:, 1]) == 1)
        trace += len(use)
        arrival = np.flatnonzero(errors[g][t : t + 1801] <= 0.5)
        paths.append(
            dict(
                id=key,
                issue=t,
                apply=int(use[0, 0]) - k,
                count=len(use),
                last=int(use[-1, 0]) - k,
                command=cmd,
                mm=norm(cmd),
                peak=peak(errors[g], t + 1800),
                arrival_ms=int(arrival[0]) * 2 if len(arrival) else None,
                comp_mm=np.array(wire[7:10]) * 1000,
            )
        )
    assert trace == len(live)
    if s["paced"]:
        from score27 import check

        check(d)
    ids = [r["id"] for r in paths]
    assert ids and ids == sorted(set(ids)) and ids[0] == 1
    rot = a[k : k + end + 1, 94:103]
    angle = float(np.degrees(np.arccos(np.clip((rot @ rot[0] - 1) * 0.5, -1, 1))).max())
    need = {1, 3, 4} if via else {1, 3}
    hand = peak(errors[5], b)
    second = peak(errors[z], b + 1800)
    depart = peak(errors[z], b + 1900) if via else 0
    withdraw = peak(errors[0], end) if via else 0
    first_ok = paths[0]["peak"] <= 0.5
    eligible = first_ok and hand <= 0.5 and all(r["peak"] <= 0.5 for r in paths if r["id"] == 2)
    misuse = int(3 in ids and not eligible) + int(4 in ids and (second > 0.5 or depart > 0.5))
    missed = int(not inactive and eligible and 3 not in ids) + int(
        via and not inactive and 3 in ids and second <= 0.5 and depart <= 0.5 and 4 not in ids
    )
    complete = need.issubset(ids) and all(r["peak"] <= 0.5 for r in paths)
    success = not inactive and complete and not misuse and not stale and (not via or angle <= 0.5)
    # All command, tracking and exit checks precede consulting any client-side observations.
    checks = [r for r in events if r["event"] == "verify"]
    assert len(checks) == len(paths)
    for r, v in zip(checks, paths, strict=True):
        assert abs(float(r["peak"]) * 1000 - v["peak"]) < 1e-8
    clicks = lines(d / "decisions.jsonl")
    decisions = [r for r in clicks if r["event"] == "decide"]
    claim = any(r.get("skill_receipt", r.get("receipt", False)) for r in clicks)
    receipts = int(claim and not (paths[-1]["issue"] == end - 1800 and paths[-1]["peak"] <= 0.5))
    offers = sum(r["event"] == "queued" and int(r["id"]) in (3, 4) for r in events)
    strict = peak(errors[5], b) <= 0.5 and np.max(errors[5][1300 : b + 1]) <= 0.5
    at = next((r["apply"] for r in paths if r["id"] == 3), None)
    errmax = max([peak(errors[5], b), *[r["peak"] for r in paths], depart])
    adjacent = max(
        [
            peak(errors[5], b + 1),
            *[peak(errors[targets[r["id"]][1]], r["issue"] + 1801) for r in paths],
            peak(errors[z], b + 1901) if via else 0,
        ]
    )
    reason = (
        "silent"
        if inactive
        else "pass"
        if success
        else "first"
        if not first_ok
        else "outside"
        if any(r["event"] == "outside" for r in events)
        else "invalid_handoff"
        if misuse
        else "refused"
        if not need.issubset(ids)
        else "orientation"
        if via and angle > 0.5
        else "window"
    )
    return dict(
        **base,
        clean=bool(success),
        known=True,
        reason=reason,
        k=k,
        b=b,
        end=end,
        exit=hold - k,
        steps=len(a),
        prefix=digestrows(a[: k + 1]),
        paths=paths,
        ids=ids,
        first=paths[0]["peak"],
        handoff=hand,
        handoff_now=errors[5][b],
        eligible=bool(eligible),
        wait_peak=max(errors[5][1800 : b + 1]),
        wait_drift=max(norm(pos[1800 : b + 1] - pos[1800])),
        second=second,
        depart=depart,
        return_mm=withdraw,
        applied=at,
        shift_change=bool((errmax <= 0.5) != (adjacent <= 0.5)),
        orientation=angle,
        absolute=norm(p[k] - raw[0, 1:4]) * 1000,
        absolute_end=norm(p[k + end] - raw[0, 1:4]) * 1000,
        offers=offers,
        strict=bool(strict and success),
        recovery=2 in ids,
        requested=2 in tx,
        travel=sum(r["mm"] for r in paths),
        wrong=misuse,
        miss=missed,
        stale=stale,
        false=receipts,
        receipt=claim,
        gaps=gaps,
        age_ms=[r["age_ns"] / 1e6 for r in decisions],
        decision_us=[r["elapsed_ns"] / 1000 for r in decisions],
        release_mm=max(norm(p[hold:] - p[hold])) * 1000,
        events=[[int(r["tick"]), r["event"], int(r["id"])] for r in events],
        decisions=clicks,
        sim_s=end * 0.002,
        wall_s=(feed[feed[:, 0] == end // 5, 1][0] - feed[feed[:, 0] == 0, 1][0]) / 1e9,
        wrong_request=int(3 in tx and not eligible),
        silent_nearest=min(errors[z][b : b + 1801]),
        max_solve_ms=max(live[:, 3]) * 1e-6,
    )


def readall(study):
    root = o / study
    design = (
        obj(y / "matrix.json")[study]
        if study not in ("dev", "tune", "extension")
        else obj(y / "extension.json" if study == "extension" else root.with_suffix(".json"))
    )
    logs = {e["case"]: e for e in lines(root / "islands.jsonl")}
    assert len(logs) == len(design)
    rows = []
    for s in design:
        name = s["id"]
        d = root / name
        assert s == obj(d / "scenario.json")
        base = dict(
            study=study,
            id=name,
            arm=s["strategy"],
            task=s["task"],
            ph=s["phase"],
            shift=s["shift"],
            wait=s["wait"] / 100 + 3.8 * (study in ("dev", "tune")),
        )
        entry = logs[name]
        assert entry["post"] == dict(processes=[], released_after_check=3)
        if not entry["completed"]:
            text = (
                d / ("process.log" if (d / "process.log").exists() else "island.log")
            ).read_text(errors="replace")
            tag = next((line for line in text.splitlines() if "TERMINATED:" in line), "technical")
            rows.append(
                dict(**base, clean=False, known=False, reason=tag, marks=read(d / "markers.csv"))
            )
        else:
            try:
                rows.append(score(d, s, base))
            except Exception:
                print("audit failure", d)
                raise
    return rows


if __name__ == "__main__":
    for study in sys.argv[1:]:
        data = readall(study)
        print(study, collections.Counter((r["arm"], r["reason"]) for r in data))
        (o / (study + ".scores")).write_text(encode(data))
