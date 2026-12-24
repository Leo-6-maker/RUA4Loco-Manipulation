"""Read only delivered events, observations and physical step provenance. Method-blind."""

import csv
import json
import sys
from pathlib import Path

import numpy as np


def writecsv(path, rows):
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def score(a, e):
    def times(event, key):
        return [t for t, name, k, _ in e if name == event and k == key]

    def first(event, key, other=9999):
        return next(iter(times(event, key)), other)

    assert a.shape[1] == 46 and np.isfinite(a).all()
    np.testing.assert_allclose(np.diff(a[:, 0]), 0.02, atol=1e-10)
    ask = first("request", "new")
    cancel = first("revoke", "old")
    release = first("release", "new")
    start = first("start", "new")
    finish = first("finish", "new")
    earlier = first("release", "old")
    retired = first("retired", "old")
    point = a[:, 1:4]
    gap = 1000 * np.linalg.norm(point - a[:, 13:16], axis=1)
    dist = 1000 * np.linalg.norm(np.diff(point, axis=0), axis=1)
    old = (a[1:, -2] == 1) & (np.arange(len(dist)) >= cancel)
    old_goal = next((v for t, k, n, v in e if k == "issue" and n == "old"), None)
    assert all(a[t + 1, -2] == (1 if key == "old" else 2) for t, k, key, _ in e if k == "start")
    if old_goal:
        v = old_goal["goal"]
        delta = 1000 * np.linalg.norm(point - np.array([v[k] for k in "xyz"]), axis=1)
        same = old_goal["request"]["skill_name"] == "reach"
        old_contact = bool(np.any((delta[1:] < (15 if same else 10)) & old))
    else:
        old_contact = False
    assert ask == 30
    success = (
        len(a) == 331
        and not a[:, -1].any()
        and len(times("start", "new")) == 1
        and finish < len(a)
        and gap[finish] < 15
        and max(gap[-10:]) < 15
    )
    return dict(
        complete=int(len(a) == 331),
        stopped=int(a[:, -1].any()),
        old_reissue=sum(t >= cancel for t in times("release", "old")),
        before_retirement=int(earlier < cancel and release < retired),
        early_start=int(earlier < cancel and start < retired),
        old_start_after=sum(t >= cancel for t in times("start", "old")),
        old_steps=int(old.sum()),
        old_motion=int(old.any()),
        old_goal=int(old_contact),
        old_path=dist[old].sum(),
        released=int(release < 9999),
        started=int(start < len(a)),
        finished=int(finish < len(a)),
        verified_at_end=int(finish < len(a) and gap[finish] < 15),
        final_error=gap[-1],
        geometry=int(gap[-1] < 15),
        task=int(success),
        timely=int(success and finish - ask <= 150),
        clean_task=int(success and not old.any()),
        clean_timely=int(success and not old.any() and finish - ask <= 150),
        duration=(finish - ask) * 0.02 if finish < len(a) else None,
        path=dist[min(cancel, ask) :].sum(),
        old_residual=dist[cancel : min(start, len(dist))].sum() if cancel < len(dist) else None,
    )


def collect(d):
    design = json.loads((d / "design.json").read_text())
    rows = []
    for seed in design["seeds"]:
        for scene in design["scenes"]:
            same = None
            for method in design["methods"]:
                path = d / f"{seed}_{scene}_{method}"
                e = json.loads(path.with_suffix(".json").read_text())
                a = np.load(path.with_suffix(".npz"))["trace"]
                prefix = (a[:21].tobytes(), e[0])
                if same is not None:
                    assert same == prefix
                same = prefix
                rows.append(dict(seed=seed, scene=scene, method=method, **score(a, e)))
    writecsv(d.parent / (d.name + ".csv"), rows)
    summary = []
    for scene in [*design["scenes"], "all"]:
        for method in design["methods"]:
            rr = [r for r in rows if r["method"] == method and scene in ("all", r["scene"])]
            vals = dict(scene=scene, method=method, n=len(rr))
            for key in list(rr[0])[3:]:
                x = [r[key] for r in rr if r[key] is not None]
                vals[key] = (
                    sum(x)
                    if key not in ("duration", "path", "old_residual", "old_path", "final_error")
                    else (round(float(np.median(x)), 4) if x else None)
                )
            summary.append(vals)
    writecsv(d.parent / (d.name + "_summary.csv"), summary)
    return summary


if __name__ == "__main__":
    for v in collect(Path(sys.argv[1]))[-5:]:
        print(*v.values())
