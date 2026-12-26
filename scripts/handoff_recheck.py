"""One preregistered setpoint substitution on immutable entry snapshots."""

import numpy as np
from check_e005 import need, read
from handoff_data import BASE, OLD, ROOT, Trace, csvout
from handoff_layers import pd, stream

from rua.evaluation.record import revision, run_dir, write_json


def compare(x):
    verified = pd(x)
    need(verified["max_pd_residual_Nm"] < 1e-5, "actual reproduction")
    c = x.c
    i = int(np.searchsorted(c[:, 1], x.start))
    now = c[i]
    old = c[i - 1]
    need(now[5] == old[5] and now[1] < x.first and not x.h[i, 4], "snapshot")
    alt = (
        now[68:74]
        + now[50:56] * (old[8:14] - x.h[i, 121:127])
        + now[56:62] * (now[14:20] - x.h[i, 139:145])
    )
    for j in range(6):
        yield dict(
            run=x.key,
            j=j + 1,
            ms=1000 * (now[1] - x.start),
            home_q=old[8 + j],
            new_q=now[8 + j],
            q=now[20 + j],
            dq=now[26 + j],
            kp=now[50 + j],
            kd=now[56 + j],
            bias=now[44 + j],
            feedforward=now[68 + j],
            home=old[32 + j],
            actual=now[32 + j],
            alternate=alt[j],
            restored_delta=alt[j] - old[32 + j],
            drop=old[32 + j] - now[32 + j],
            pre_Z_mm=verified["z_before_first_mm"],
        )


def main():
    out = run_dir(ROOT, "recheck")
    print(out)
    write_json(out / "registration.json", revision())
    rows = []
    for base, doc in [(BASE, k) for k in OLD] + [
        (ROOT, read(next(ROOT.glob("registration/*/verified.json"))))
    ]:
        x = Trace(base, doc)
        rows.extend(compare(x))
    csvout(out / "substitution.csv", rows)
    steps = stream(x, "steps", 184)
    nxt = steps[np.searchsorted(steps[:, 1], x.c[np.searchsorted(x.c[:, 1], x.start), 1])]
    need(abs(nxt[135] - rows[-3]["actual"]) < 1e-6, "force alignment")
    ok = all(
        r["drop"] > 1 and r["bias"] > 1 and abs(r["restored_delta"]) < 0.1 and r["pre_Z_mm"] < -2
        for r in rows
        if r["j"] == 4
    )
    write_json(
        out / "verdict.json", dict(prediction_met=bool(ok), joint=4, simulated_counterfactual=False)
    )
    print(ok)


if __name__ == "__main__":
    main()
