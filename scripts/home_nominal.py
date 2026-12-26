"""One post-run audit of the selected trajectory, with separate source and horizon clocks."""

import mujoco as mj
import numpy as np
from handoff_data import Trace, csvout
from handoff_layers import stream
from home_history import ROOT, edges
from home_summary import cohort, rows
from sys0_mount import rotation

from rua.evaluation.handoff import onset
from rua.evaluation.record import run_dir


def audit(out, p, doc, record):
    x = Trace(ROOT, doc)
    i, j = edges(x)
    r = x.target[:3]
    m = x.m
    d = mj.MjData(m)

    def z(v):
        d.qpos[19:25] = v[6:12]
        mj.mj_forward(m, d)
        seat = d.body("x5_base_link")
        local = seat.xmat.reshape(3, 3).T @ (d.site("x5_ee").xpos - seat.xpos)
        return 1000 * (v[2] + rotation(*v[3:6])[2] @ local - r[2])

    sel = stream(x, "selected", 256)
    log = (x.folder / "wbc.log").read_text(errors="replace")
    assert "Publishing SLQ-MPC" in log and "task_floating.info" in log
    assert np.all(sel[:, 3:6] == x.b[:, 4:7])
    assert max(abs(sel[:, 5] - sel[:, 6])) < 1e-7
    assert np.max(abs(sel[:, 56:68] - sel[:, 225:237])) < 1e-8
    assert np.all(x.b[:, 83] == 1) and np.all(x.b[:, 76:83] == x.target)
    np.testing.assert_allclose(x.b[:, 5] - x.b[:, 4], 0.01, atol=1e-7)
    np.testing.assert_allclose(x.b[:, 7] - x.b[:, 4], 0.15, atol=1e-7)
    rec = rows(p / "policy.csv")
    lo, hi = m.jnt_range[13:19].T
    detail = []
    for u, y, a in zip(rec, sel, x.b, strict=True):
        init = y[56:68]
        nom = y[32:44]
        zinit = z(init)
        zn = z(nom)
        assert abs(zn - float(u["nom_z"])) < 1e-6
        # Replace mount first, arm second, going from the source to the nominal prediction.
        zm = z(np.r_[nom[:6], init[6:12]])
        detail.append(
            dict(
                seq=u["seq"],
                source=y[5],
                obs=y[3],
                ms=float(u["ms"]),
                policy_ms=1000 * (y[3] - y[5]),
                valid=u["covered"],
                source_z=zinit,
                nom_z=zn,
                actual_z=float(u["measured_z"]) if int(u["covered"]) else None,
                delta_mount=zm - zinit,
                delta_arm=zn - zm,
                eval_z=z(y[44:56]),
                ahead_z=z(a[32:44]),
                initial_j2=init[7],
                initial_j3=init[8],
                nom_j2=nom[7],
                nom_j3=nom[8],
                arm_margin=min(min(nom[6:] - lo), min(hi - nom[6:])),
                base_margin=min(
                    nom[2] - 0.35, 0.45 - nom[2], 0.30 - abs(nom[4]), 0.15 - abs(nom[5])
                ),
                velocity_margin=min(
                    np.array([0.6, 0.6, 0.2, 1, 0.4, 0.4, 5.5, 5.5, 5.5, 20, 20, 20])
                    - abs(y[20:32])
                ),
                cost=y[9],
                merit=y[10],
                sse=max(abs(y[11:14])),
            )
        )
    csvout(out / (x.key + ".csv"), detail)
    ms = np.array([u["ms"] for u in detail])

    def values(k):
        return np.array([u[k] for u in detail])

    tail = np.array(
        [x.end - 1 <= float(u["observed_wall"]) < x.end and int(u["covered"]) for u in rec],
        dtype=bool,
    )

    def first(name):
        k = onset(ms / 1000, values(name), 2, 0.020, 0.012)
        return None if k is None else k * 1000

    key = first("nom_z")
    ind = int(np.argmin(abs(ms - key))) if key is not None else 0
    q = detail[ind]
    last = {
        f"last_{k}": float(values(k)[tail].mean())
        for k in (
            "source_z",
            "delta_mount",
            "delta_arm",
            "nom_z",
            "eval_z",
            "ahead_z",
            "nom_j2",
            "nom_j3",
        )
    }
    return dict(
        slot=record["slot"],
        run=x.key,
        arm=record["arm"],
        first_ms=ms[0],
        first_source_z=detail[0]["source_z"],
        first_nom=detail[0]["nom_z"],
        first_eval=detail[0]["eval_z"],
        first_ahead=detail[0]["ahead_z"],
        t1_ms=(x.first - x.start) * 1000,
        source_onset=first("source_z"),
        nom_onset=key,
        eval_onset=first("eval_z"),
        ahead_onset=first("ahead_z"),
        at_seq=q["seq"],
        at_age=q["policy_ms"],
        at_init=q["source_z"],
        at_nom=q["nom_z"],
        at_mount=q["delta_mount"],
        at_arm=q["delta_arm"],
        source_J2=detail[0]["initial_j2"],
        source_J3=detail[0]["initial_j3"],
        min_arm=min(values("arm_margin")),
        min_base=min(values("base_margin")),
        min_velocity=min(values("velocity_margin")),
        cost_min=min(values("cost")),
        cost_max=max(values("cost")),
        max_sse=max(values("sse")),
        min_horizon=min(sel[:, 7] - sel[:, 6]),
        max_horizon=max(sel[:, 7] - sel[:, 6]),
        **last,
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "nominal")
    print(out, flush=True)
    items = [audit(out, p, d, q) for _, p, d, q in cohort()]
    csvout(out / "attribution.csv", items)
    for y in items:
        print(
            y["slot"],
            *[
                round(y[k], 3) if y[k] is not None else None
                for k in (
                    "first_source_z",
                    "first_nom",
                    "first_ahead",
                    "nom_onset",
                    "at_init",
                    "at_mount",
                    "at_arm",
                    "last_source_z",
                    "last_nom_z",
                    "last_ahead_z",
                )
            ],
        )
