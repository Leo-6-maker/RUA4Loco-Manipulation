"""Verify pre/post handoff separately. Never send a request or run a controller."""

import os
from pathlib import Path

import numpy as np
from forecast import get_gains, scene, trajectory
from paired import encode, load, norm, obj


def compute(o):
    model = scene()
    kp, kd = get_gains(Path(os.environ["W"]))
    rows = []
    for key, z in obj(o / "scores.json").items():
        if z["group"] not in ("loop", "line"):
            continue
        d = o / z["group"] / key
        a, b = load(d)
        sample = np.asarray(obj(d / "samples.json"))
        cmds = np.asarray(obj(d / "commands.json"))
        p = a[:, 91:94] * 1e3
        for i, e in enumerate(z["epochs"]):
            at = e["entry"]
            h = e["hold"]
            stop = z["epochs"][1]["entry"] if i == 0 else len(a)
            t = sample[sample[:, 1] == i]
            assert np.all(t[t[:, 3] == 3, 11] == 0)
            assert np.all(b[(b[:, 0] >= h) & (b[:, 0] < stop), 17] == 0)
            first_hold = t[t[:, 3] == 3][0, 4]
            target = np.array(e["target"])
            qpos = a[h - 1, 6:33]
            # Same measurement as the latch, prediction is computed offline.
            _, pred, _, _ = trajectory(model, kp, kd, qpos, a[h - 1, 33:59])
            rec = dict(
                name=key,
                epoch=i,
                after_release_commands=int(
                    np.sum((cmds[:, 0] >= first_hold) & (cmds[:, 1] == i) & (cmds[:, 2] == 3))
                ),
                late_apply=0,
                observed=p[stop - 1] - p[h],
                distance=norm(p[stop - 1] - p[h]),
                error=norm(p[stop - 1] - pred[:3]),
                predicted=pred[:3] - p[h],
                end=norm(p[stop - 1] - e["origin"]),
            )
            if "policy_time" in e:
                policy = e["policy_time"]
                # First physics sample after policy receipt. The actual MRT selection is not tagged.
                first = t[np.searchsorted(t[:, 4], policy)]
                k = at + int(first[2]) * 5 // 2
                rec.update(
                    on_submit=norm(p[e["offer"]] - e["reset"]),
                    on_reset_at_receipt=norm(p[k] - e["reset"]),
                    on_install_at_receipt=norm(p[k] - target),
                    EE_source_delta=e["ee_offset"],
                    observed_step=k,
                )
            if z["group"] == "line" and i == 1:
                origin = e["origin"]
                late = norm(p[h:stop] - origin)
                rec["last_second_max"] = max(norm(p[h - 500 : h] - origin))
                rec["terminal_peak"] = max(late)
                rec["first_outside_ms"] = (
                    int(np.flatnonzero(late > 10)[0] * 2) if max(late) > 10 else None
                )
                rec["pre_hold_streak_ms"] = int(
                    2 * np.cumprod(norm(p[h - 1 : at : -1] - origin) <= 10).sum()
                )
            rows.append(rec)
    (o / "boundaries.json").write_text(encode(rows))
    notes = [v for v in rows if "on_submit" in v]
    for field in (
        "on_submit",
        "on_reset_at_receipt",
        "on_install_at_receipt",
        "EE_source_delta",
        "after_release_commands",
        "error",
    ):
        a = np.array([s[field] for s in notes])
        print(field, len(a), min(a), max(a), int(sum(a > 10)))
    for r in rows:
        if r["name"].endswith("_Y") and r["epoch"]:
            print(
                r["name"],
                r["pre_hold_streak_ms"],
                r["first_outside_ms"],
                round(r["error"], 3),
                np.round(r["observed"], 2),
            )


if __name__ == "__main__":
    compute(Path(os.environ["O"]))
