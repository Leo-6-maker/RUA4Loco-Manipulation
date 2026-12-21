"""Restart comparisons, clock sensitivity, and evidence split for the sealed cohort."""

import numpy as np
from check_e005 import need, read
from handoff_data import BASE, OLD, ROOT, Trace, csvout
from handoff_t0 import bounds

from rua.evaluation.r1 import restarts
from rua.evaluation.record import revision, run_dir, write_json
from rua.harness.sys0 import SKILLS, admitted


def qualify(out):
    comparisons = []
    modes = []
    checks = []
    roles = [(BASE, k) for k in OLD] + [
        (ROOT, read(next(ROOT.glob("registration/*/verified.json"))))
    ]
    for root, item in roles:
        x = Trace(root, item)
        comparisons.append(read(x.folder / "metrics.json"))
        for name, clock in [
            ("previous_bridge_then_nearest", x.h[:, 0]),
            ("nearest_capture", x.wall),
        ]:
            t = x.b[0, 1]
            stamps = np.array([t, t + 0.5])
            indices = (
                [np.argmin(abs(clock - x.b[np.searchsorted(x.b[:, 1], u), 1])) for u in stamps]
                if name.startswith("previous")
                else [x.near(s) for s in stamps]
            )
            actual, bound = bounds(x.p[indices], x.target[:3])
            modes.append(
                dict(
                    run=x.key,
                    rule=name,
                    actual=actual,
                    lower_bound=bound,
                    skew0_ms=1000 * (clock[indices[0]] - t),
                    skew1_ms=1000 * (clock[indices[1]] - t - 0.5),
                )
            )
        c = x.c
        w = (c[:, 1] >= x.start) & (c[:, 1] < x.first)
        phases = {
            "pre": (x.start - 0.25, x.start),
            "unsupported_cmd": (x.start, x.first),
            "B": (x.times["B_hold"], x.end),
        }
        for tag, (a, b) in phases.items():
            sub = (c[:, 1] >= a) & (c[:, 1] < b)
            actual = c[sub]
            checks.append(
                dict(
                    run=x.key,
                    phase=tag,
                    n=len(actual),
                    four=int((x.h[sub, 10] == 15).sum()),
                    max_hand_seq=int(x.h[sub, 4].max()),
                    pads=int(x.h[sub, 11].sum()),
                    gap_mm=float(x.h[sub, 7].mean() * 1000),
                    tcp_start=x.p[sub][0].tolist(),
                    tcp_end=x.p[sub][-1].tolist(),
                    peak_J4_speed=max(abs(actual[:, 29])),
                    J4_ref=actual[0, 11],
                    max_J4_torque=max(abs(actual[:, 41])),
                    fallback_samples=int(w.sum()),
                )
            )
    csvout(out / "clock.csv", modes)
    csvout(out / "checks.csv", checks)
    pairs = restarts(comparisons)
    write_json(out / "F.json", pairs)
    limits = {
        "A": "PASS",
        "B": "PASS",
        "D": "PASS",
        "C": "BLOCKED",
        "F": "UNVERIFIED",
        "E": "BLOCKED",
        "W": "BLOCKED",
        "G": "UNVERIFIED",
    }
    available = {k: admitted(k, limits, 0, skill.load) for k, skill in SKILLS.items()}
    need(
        {k for k, v in available.items() if v} == {"stand", "open_gripper", "close_gripper"},
        "unauthorized skill",
    )
    write_json(
        out / "admission.json",
        dict(
            inputs=limits,
            unloaded_only=available,
            active_cancel=False,
            confirmation={str(i): "NOT_RUN" for i in range(1, 11)},
        ),
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "qualification")
    print(out)
    write_json(out / "registration.json", revision())
    qualify(out)
