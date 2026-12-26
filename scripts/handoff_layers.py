"""Read-only alignment of actual policy selection, control and step boundaries."""

from collections import defaultdict

import mujoco as mj
import numpy as np
from check_e005 import need, read
from handoff_data import BASE, CFG, OLD, ROOT, Trace, csvout, deg
from handoff_t0 import audit
from sys0_mount import rotation

from rua.evaluation.handoff import onset, selected
from rua.evaluation.r2 import table
from rua.evaluation.record import revision, run_dir, write_json


def stream(x, name, width):
    p = np.memmap(x.folder / (name + ".map"), mode="r", dtype="<f8").reshape(-1, width)
    n = int(p[0, 0])
    need(0 < n <= 32768 and p[0, 1] == 0 and p[0, 2] == width, name)
    a = p[1 : n + 1]
    need(np.isfinite(a).all() and np.array_equal(a[:, 0], np.arange(1, n + 1)), name)
    return a


def pd(x):
    c = x.c
    i = np.searchsorted(c[:, 1], x.start)
    j = np.searchsorted(c[:, 1], x.first)
    k = np.searchsorted(c[:, 1], x.end)
    need(i < j < k, "no fallback")
    enc = x.h[:, 121:127]
    vel = x.h[:, 139:145]
    demand = c[:, 68:74] + c[:, 50:56] * (c[:, 8:14] - enc) + c[:, 56:62] * (c[:, 14:20] - vel)
    diff = np.max(abs(demand[i - 1 : k] - c[i - 1 : k, 32:38]), axis=0)
    np.testing.assert_allclose(c[i:j, 8:14], enc[i:j], atol=1e-7)
    t = x.wall
    intr = np.arange(i, j)
    v = x.p[intr] - x.target[:3]
    return dict(
        run=x.key,
        fallback_n=j - i,
        command_gap_ms=1000 * (c[j, 1] - x.start),
        first_ms=1000 * (c[i, 1] - x.start),
        min_z_mm=1000 * min(v[:, 2]),
        actual_mm=1000 * np.linalg.norm(v[-1]),
        max_pd_residual_Nm=float(max(diff)),
        first_support_loss_ms=1000
        * (t[np.flatnonzero((t >= x.start) & (x.h[:, 10] != 15))[0]] - x.start)
        if np.any((t >= x.start) & (x.h[:, 10] != 15))
        else None,
        z_before_first_mm=1000 * v[-1, 2],
        before_j4=c[i - 1, 23],
        first_j4=c[i, 23],
        last_fallback_j4=c[j - 1, 23],
        first_wbc_j4=c[j, 11],
        last_fallback_velocity=c[j - 1, 29],
        initial_vel=c[i, 29],
        pd_change=c[i, 35] - c[i - 1, 35],
        init_bias=c[i, 47],
        q3_min=float(min(c[i:k, 22])),
        q3_limit_peak=float(max(abs(c[i:k, 64]))),
        first_set_cmd=x.v[i],
        first_policy_cmd=x.v[j],
    )


def accuracy(x, sel, step):
    b = x.b
    np.testing.assert_array_equal(b[:, 0], sel[:, 2])
    np.testing.assert_array_equal(b[:, 4:7], sel[:, 3:6])
    np.testing.assert_allclose(b[:, 8:20], sel[:, 44:56], atol=1e-10)
    need(np.all(sel[:, 19] == sel[:, 8]), "missing inputs")
    need(
        np.all((sel[:, 18] == 1) & (sel[:, 68] == 0)),
        "not feedforward, analyze linear controller separately",
    )
    delta = abs(b[:, 20:32] - sel[:, 20:32])
    need(delta.max() < CFG["max_feedback_residual"], "input mismatch")
    rx = table(x.folder, "rx")
    active = table(x.folder, "update")
    received = {a[4]: a for a in rx}
    switched = {a[4]: a for a in active}
    need(len(received) == len(rx) and len(switched) == len(active), "ambiguous")
    need(
        all(
            selected(received[p[5]][1], switched[p[5]][1], a[1], p[6], p[7], p[4])
            for p, a in zip(sel, b, strict=True)
        ),
        "policy window or ordering",
    )
    np.testing.assert_array_equal(step[1:, 4:57], step[:-1, 79:132])
    np.testing.assert_allclose(step[1:, 2], step[:-1, 78], atol=1e-12)
    np.testing.assert_allclose(step[:, 78] - step[:, 2], x.m.opt.timestep, atol=1e-12)
    need(
        step[0, 1] < x.start - 0.25 and step[-1, 1] > x.end and np.all(np.diff(step[:, 1]) > 0),
        "time coverage",
    )
    c = x.c
    j = np.searchsorted(c[:, 1], step[:, 1]) - 1
    valid = (step[:, 1] >= x.start - 0.25) & (step[:, 1] < x.end)
    np.testing.assert_array_equal(step[valid, 69:75], c[j[valid], 32:38])
    # A held control can span multiple steps. Each row joins the applied actuation to the next state.
    lo = x.m.actuator_ctrlrange[12:18]
    tau = np.clip(step[valid, 69:75], lo[:, 0], lo[:, 1])
    np.testing.assert_allclose(tau, step[valid, 132:138], atol=1e-8)
    cmd = step[valid, 69:75]
    cycles, counts = np.unique(j[valid], return_counts=True)
    switch_ctrl = np.searchsorted(c[:, 1], x.start)
    post = np.flatnonzero(j == switch_ctrl)[0]
    first = step[post]
    ee = {v[0]: (tm, v[1]) for tm, k, v in x.events if k == "ee" and v[2] == 1}
    phases = [v for tm, k, v in x.events if k == "policy"]
    data = dict(
        n=len(sel),
        rx=len(rx),
        updates=len(active),
        used=len(set(b[:, 6])),
        published_seen=len(phases),
        source_missing_publication=sum(k not in set(phases) for k in switched),
        state_error=float(np.max(abs(b[:, 8:20] - sel[:, 44:56]))),
        controller_type="feedforward",
        feedback_delta=float(delta.max()),
        out_of_window=0,
        lookahead_clipped=int(sum(b[:, 7] < b[:, 4] + 0.15 - 1e-8)),
        max_age_ms=1000 * max(b[:, 4] - b[:, 6]),
        max_observation_to_bridge_ms=1000 * max(b[:, 1] - b[:, 4] - min(b[:, 1] - b[:, 4])),
        max_cmd_vs_ahead=float(np.max(abs(b[:, 56:62] - b[:, 38:44]))),
        max_dq_vs_input=float(np.max(abs(b[:, 62:68] - b[:, 26:32]))),
        max_clamp=float(max(b[:, 84])),
        phase_steps=len(cmd),
        steps=len(step),
        saturated=int(np.any(cmd != tau, axis=1).sum()),
        cycles=len(cycles),
        zoh_steps=[int(min(counts)), int(max(counts))],
        zero_step_cycles=int(np.ptp(cycles) + 1 - len(cycles)),
        first_step_ms=1000 * (first[1] - x.start),
        first_ctrl=first[72],
        first_force=first[135],
        first_bias=first[141],
        first_dq=first[52],
        after_dq=first[127],
        step_us=np.percentile(
            1e6 * (step[:, 3] - step[:, 1] + step[:, 175] - step[:, 77]), [50, 95, 99, 100]
        ).tolist(),
        policy_us=np.percentile(1e6 * (sel[:, 237] - sel[:, 1]), [50, 95, 99, 100]).tolist(),
        max_dt_ms=1000 * np.diff(step[:, 1]).max(),
    )
    return data, ee, received, switched


def quaternion(r):
    q = np.empty(4)
    mj.mju_mat2Quat(q, np.ascontiguousarray(r).reshape(-1))
    return np.roll(q, -1)


def decompose(x, s, h, ee, received, switched, out):
    # Estimate local WBC clock offset from the lower envelope of in-process log
    # times. The trace is taken after Evaluate. No inter-thread ID from time.
    b = x.b
    offset = min(b[:, 1] - b[:, 4])
    d = mj.MjData(x.m)
    seat = d.body("x5_base_link")
    tip = d.site("x5_ee")

    def fk(q):
        d.qpos[:] = q
        mj.mj_forward(x.m, d)
        rot = seat.xmat.reshape(3, 3)
        return rot.T @ (tip.xpos - seat.xpos), rot.T @ tip.xmat.reshape(3, 3)

    def plan(v):
        q = d.qpos.copy()
        q[19:25] = v[6:12]
        return fk(q)

    rows = []
    row_ids = {v: idx + 1 for idx, v in enumerate([v for _, k, v in x.events if k == "policy"])}
    r = x.target[:3]
    for a, y in zip(b, s, strict=True):
        stamp = offset + a[4]
        i = np.argmin(abs(h[:, 1] - stamp))
        z = h[i]
        skew = (z[1] - stamp) * 1000
        covered = y[6] <= a[4] <= y[7] and abs(skew) <= CFG["max_pair_ms"]
        obs = a[44:56]
        nom = y[32:44]
        xyz, ori = fk(z[4:31])
        m = seat.xpos.copy()
        rot = seat.xmat.reshape(3, 3).copy()
        mount_est = rotation(*obs[3:6])
        imu = d.site("imu")
        transform_error = 1000 * np.linalg.norm(
            imu.xpos + imu.xmat.reshape(3, 3) @ np.array([0.07557, 0, 0.05768]) - m
        )
        p2 = m + rot @ xyz
        p3 = z[163:166]
        R3 = z[166:175].reshape(3, 3)
        local, axis = plan(nom)
        rot0 = rotation(*nom[3:6])
        p0 = nom[:3] + rot0 @ local
        p1 = m + rot @ local
        reverse = nom[:3] + rot0 @ xyz
        obs_pos, obs_ori = plan(obs)
        recon = obs[:3] + mount_est @ obs_pos
        feedback = np.array(ee[a[4]][1][:7])
        np.testing.assert_allclose(
            z[4:7] + d.body("base_link").xmat.reshape(3, 3) @ x.m.body("x5_base_link").pos,
            m,
            atol=1e-7,
        )
        dr = 1000 * np.diff(np.stack([r, p0, p1, p2, p3]), axis=0)
        angle0 = deg(quaternion(rot0 @ axis), x.target[3:])
        j = np.searchsorted(x.c[:, 1], a[1])
        entry = dict(
            seq=int(a[0]),
            rx=int(received[y[5]][0]),
            public_seen=row_ids.get(y[5]),
            active=int(switched[y[5]][0]),
            source=y[5],
            observed_wall=stamp,
            select_wall=switched[y[5]][1],
            bridge_wall=a[1],
            controller=a[4],
            query=a[5],
            arm_query=a[7],
            front=y[6],
            back=y[7],
            ms=1000 * (stamp - x.start),
            bridge_ms=1000 * (stamp - b[0, 1]),
            sim=z[2],
            step=i + 1,
            skew_ms=skew,
            covered=int(covered),
            next_cycle=j + 1,
            mount_observed=1000 * np.linalg.norm(m - obs[:3]),
            mount_angle=deg(quaternion(mount_est), quaternion(rot)),
            imu_transform=transform_error,
            controller_fk=1000 * np.linalg.norm(recon - feedback[:3]),
            ee_measured=1000 * np.linalg.norm(feedback[:3] - p3),
            ctrl_deg=deg(quaternion(mount_est @ obs_ori), feedback[3:]),
            theta_nom=angle0,
            theta_mount=deg(quaternion(rot @ axis), x.target[3:]),
            theta_actual=deg(quaternion(R3), x.target[3:]),
            theta_site=deg(quaternion(rot @ ori), quaternion(R3)),
            closure=np.max(abs(dr.sum(axis=0) - 1000 * (p3 - r))),
            nominal=1000 * np.linalg.norm(p0 - r),
            actual=1000 * np.linalg.norm(p3 - r),
            feedback_delta=np.max(abs(a[20:32] - y[20:32])),
            lookahead_q=np.max(abs(a[56:62] - a[14:20])),
            arm_velocity_scale_residual=np.max(abs(a[62:68] - 0.4 * a[26:32])),
        )
        for label, vec in zip(
            (
                "nom",
                "mount",
                "joint",
                "site",
                "reverse_joint",
                "reverse_mount",
                "coupling",
                "measured",
            ),
            [
                *dr,
                1000 * (reverse - p0),
                1000 * (p2 - reverse),
                1000 * (p2 - p1 - reverse + p0),
                1000 * (p3 - r),
            ],
            strict=True,
        ):
            for axis, v in zip("xyz", vec, strict=True):
                entry[label + "_" + axis] = v
        rows.append(entry)
    csvout(out / "policy.csv", rows)
    valid = [r for r in rows if r["covered"]]
    need(max(r["closure"] for r in valid) < CFG["max_reconstruction_mm"], "closure")
    summaries = []
    for phase, start, end in [
        ("transition", x.start, x.start + 0.5),
        ("first_eval", x.b[0, 1], x.b[0, 1] + 0.5),
        ("B", x.times["B_hold"], x.end),
        ("last_s", x.end - 1, x.end),
    ]:
        group = [r for r in rows if start <= r["observed_wall"] < end]
        g = [r for r in group if r["covered"]]
        means = {
            k: float(np.mean([r[k] for r in g]))
            for k in list(rows[0])[list(rows[0]).index("mount_observed") :]
        }
        summaries.append(dict(phase=phase, total=len(group), valid=len(g), **means))
    csvout(out / "decomposition.csv", summaries)
    return rows


def changes(x, rows, out):
    c = x.c
    sig = []

    def add(name, unit, t, y, level):
        y = np.asarray(y)
        mask = (t >= x.start) & (t < x.end)
        a = t[mask]
        v = y[mask]
        zero = onset(a, v, level, CFG["sustain_ms"] / 1000, CFG["max_gap_ms"] / 1000)
        sig.append(
            dict(
                signal=name,
                unit=unit,
                threshold=level,
                onset_ms=None if zero is None else 1000 * (zero - x.start),
                peak=np.nanmax(abs(v)),
                last_mean=np.nanmean(v[a >= x.end - 1]),
                valid=int(np.isfinite(v).sum()),
            )
        )

    add(
        "tcp_from_target",
        "mm",
        x.wall,
        1000 * np.linalg.norm(x.p - x.target[:3], axis=1),
        CFG["tcp_mm"],
    )
    before = np.searchsorted(c[:, 1], x.start) - 1
    for j in range(6):
        for name, v, unit in [
            ("q_cmd_home", c[:, 8 + j] - c[before, 8 + j], "rad"),
            ("q_actual_home", c[:, 20 + j] - c[before, 20 + j], "rad"),
            ("q_cmd_actual", c[:, 8 + j] - c[:, 20 + j], "rad"),
            ("dq", c[:, 26 + j], "rad_s"),
            ("demand_home", c[:, 32 + j] - c[before, 32 + j], "Nm"),
        ]:
            add(
                f"{name}_{j + 1}",
                unit,
                c[:, 1],
                v,
                CFG[dict(rad="q_rad", rad_s="dq_rad_s", Nm="tau_Nm")[unit]],
            )
    for label, unit, level in [
        ("nominal", "mm", 2),
        ("mount_z", "mm", 2),
        ("joint_z", "mm", 2),
        ("controller_fk", "mm", 2),
        ("feedback_delta", "rad_s", 0.05),
        ("lookahead_q", "rad", 0.005),
    ]:
        add(
            label,
            unit,
            np.array([r["observed_wall"] for r in rows]),
            [r[label] if r["covered"] else np.nan for r in rows],
            level,
        )
    csvout(out / "onsets.csv", sig)


def analysis(out):
    x = Trace(ROOT, read(next(ROOT.glob("registration/*/verified.json"))))
    groups = defaultdict(list)
    audit(x, out, groups)
    for name, values in groups.items():
        csvout(out / (name + ".csv"), values)
    hand = [pd(Trace(BASE, k)) for k in OLD] + [pd(x)]
    csvout(out / "fallback.csv", hand)
    need(max(r["max_pd_residual_Nm"] for r in hand) < 1e-5, "PD")
    s = stream(x, "selected", 256)
    h = stream(x, "steps", 184)
    info, ee, rx, active = accuracy(x, s, h)
    write_json(out / "checks.json", info)
    rows = decompose(x, s, h, ee, rx, active, out)
    changes(x, rows, out)
    print("coverage", sum(y["covered"] for y in rows), len(rows))
    for k in [
        "controller_fk",
        "ee_measured",
        "site_z",
        "arm_velocity_scale_residual",
        "theta_site",
        "closure",
        "skew_ms",
    ]:
        print(k, max(abs(y[k]) for y in rows if y["covered"]))
    np.savez_compressed(
        out / "joint_trace.npz",
        t=x.c[:, 1] - x.start,
        q=x.c[:, 20:26],
        cmd=x.c[:, 8:14],
        tau=x.c[:, 32:38],
        bias=x.c[:, 44:50],
        force=x.c[:, 38:44],
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "layers")
    print(out, flush=True)
    write_json(out / "registration.json", revision())
    analysis(out)
