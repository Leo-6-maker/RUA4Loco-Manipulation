"""Summarize sealed physical signals independently from geometric projections."""

import shutil

import grasp_station as g
import mujoco as mj
import numpy as np
from first_archive import DISPLAY, LEGACY, SWEEP, A, allruns
from first_build import ROOT, SPEC, need, read, register, sha, write_json
from first_pre import loadrows
from first_score import load, measure, pairs
from handoff_data import csvout
from native.first_math import angular
from run_first import PRE, PROOF

ARCHIVE = DISPLAY / "archive/20261222T071400.164209Z_caf2ebc0"


def separating_axis(p, r, half, center, size):
    """OBB against axis-aligned box. Positive is a separating lower bound."""
    xyz = np.eye(3)
    axes = np.vstack([xyz, r.T, np.cross(xyz[:, None, :], r.T[None, :, :]).reshape(-1, 3)])
    axes = axes[np.linalg.norm(axes, axis=1) > 1e-10]
    axes /= np.linalg.norm(axes, axis=1)[:, None]
    return max(abs(axes @ (p - center)) - abs(axes @ r) @ half - abs(axes) @ size)


def check_table(out):
    report = []
    for x in loadrows(SWEEP / "sweep.csv"):
        if x["station"] != "1":
            continue
        m = g.scene(np.array(g.CONF["sites"][0][:3]))
        d = mj.MjData(m)
        q = np.array([float(x[f"q{k}"]) for k in range(27)])
        d.qpos[:] = q
        mj.mj_forward(m, d)
        desk = m.geom("desk").id
        a = m.geom("left_surface" if x["part"] == "x5_link7" else "right_surface").id
        dist = separating_axis(
            d.geom_xpos[a],
            d.geom_xmat[a].reshape(3, 3),
            m.geom_size[a],
            d.geom_xpos[desk],
            m.geom_size[desk],
        )
        hit = [c.dist for c in d.contact if set(c.geom) == {a, desk}]
        need(dist < 0 and hit and min(hit) < 0, "independent box overlap")
        report.append(
            dict(
                stage=x["stage"],
                t=x["t"],
                part=x["part"],
                ccd_mm=x["desk_mm"],
                sat_mm=dist * 1000,
                contact_mm=min(hit) * 1000,
            )
        )
    csvout(out / "overlap.csv", report)


def check_run(out, rev, p):
    v, end = measure(p)
    o, h, s, t, c, events, ph = load(p)
    a = np.flatnonzero(o[:, 4])
    i, j = a[0], a[-1] + 1
    k = np.searchsorted(o[:, 0], ph["hold"]) - 1
    stop_index = np.searchsorted(
        o[:, 0], next((z for z, key, _ in events if key == "B_end"), ph["stop"])
    )
    b = o[k:stop_index]
    u = k + np.argmax(np.diff(b[:, 1]))
    idx = np.searchsorted(s[:, 1], o[a, 0])
    # Strict lower bound on observed consumption, never count two cycles for the same step.
    ok = (s[idx, 69:75] == o[a, 89:95]).all(axis=1) & (s[idx, 1] < o[a + 1, 0])
    force = np.max(abs(s[idx[ok], 132:138] - o[a[ok], 89:95]))
    stage = v["stage"]
    triggers = t[(t[:, 3] == 14) & (t[:, 4] == 1)]
    need(len(triggers) == 1 and np.all(o[j:, 4] == 0), "HOLD")
    need(
        any(
            key == "loaded" and val == read(p / "manifest.json")["binary"] for _, key, val in events
        ),
        "load",
    )
    slot = ROOT / ("slots" if rev == "v1" else "v2-slots") / stage
    result = read(slot / "capture.json")
    ref = b[0, 8:11]
    orient = b[0, 11:20].reshape(3, 3)
    direction = np.array([r[11:20].reshape(3, 3)[:, 1] for r in b])
    last_pose = b[-1, 11:20].reshape(3, 3)
    age = [
        np.diff([z for z, key, _ in events if key == kind and o[i, 0] <= z < o[j, 0]])
        for kind in ("arm", "odom")
    ]
    ex = [z for z, key, v in events if key == "key" and v == "2"][0]
    sent = [v for z, key, v in events if key == "packet"]
    need(not any(z > ex for z, key, _ in events if key == "packet"), "late packet")
    dt = np.diff(o[:, 0])
    mask = (o[:, 0] >= ph["hold"]) & (o[:, 0] < ph["stop"])
    nstep = np.sum((s[:, 1] >= o[u, 0]) & (s[:, 1] < o[u + 1, 0]))
    v.update(
        version=rev,
        commit=read(p / "manifest.json")["git_commit"],
        capture=result["status"],
        verdict="FAIL" if v["failed"] else "PASS",
        max_sim_ms=1000 * max(np.diff(b[:, 1])),
        zero_sim=int(sum(np.diff(b[:, 1]) == 0)),
        max_gap_start=o[u, 1],
        max_gap_end=o[u + 1, 1],
        sim_gap_wall_ms=1000 * dt[u],
        gap_steps=int(nstep),
        max_feedback_gap_ms=1000 * max(max(x) for x in age),
        first_latency_ms=1000 * (o[i, 0] - sent[0][2]),
        exit_latency_ms=1000 * (o[j, 0] - ex),
        HOLD=int(len(triggers)),
        late=0,
        strict_steps=int(sum(ok)),
        strict_unique=len(np.unique(o[a[ok], 5])),
        force_residual=force,
        hold_last_mm=np.linalg.norm(b[-1, 8:11] - ref) * 1000,
        last_attitude_deg=np.degrees(np.linalg.norm(angular(last_pose @ orient.T))),
        axis_peak_deg=np.degrees(np.arccos(np.clip(np.min(direction @ direction[0]), -1, 1))),
        max_jerr_rad=abs(c[a, 8:14] - h[a, 35:41]).max(),
        hand_mm_min=min(h[a, 7]) * 1000,
        hand_mm_max=max(h[a, 7]) * 1000,
        min_J2=min(o[a, 78]),
        min_J3=min(o[a, 79]),
        tcp_end_z=b[-1, 10],
        getup_sim=o[
            np.searchsorted(
                o[:, 0], next(z for z, key, val in events if key == "key" and val == "0")
            ),
            1,
        ],
        peak_hold_torque_Nm=max(abs(c[a, 32:38]).max(axis=1)),
        active_support=int(sum(h[a, 10] == 15)),
        hold_full_steps=int(sum((s[:, 1] >= ph["hold"]) & (s[:, 1] < ph["stop"]))),
        hold_rows=int(sum(mask)),
    )
    times = []
    for name, n in (
        ("before", i - 1),
        ("first", i),
        ("hold", k),
        ("last", stop_index - 1),
        ("exit", j),
    ):
        for z in range(6):
            times.append(
                dict(
                    run=p.name,
                    phase=name,
                    sim=o[n, 1],
                    wall=o[n, 0],
                    seq=int(o[n, 5]),
                    joint=z + 1,
                    q=h[n, 35 + z],
                    dq=h[n, 61 + z],
                    target=c[n, 8 + z],
                    kp=c[n, 50 + z],
                    kd=c[n, 56 + z],
                    ff=c[n, 68 + z],
                    ctrl=c[n, 32 + z],
                    force=s[np.searchsorted(s[:, 1], o[n, 0]), 132 + z],
                )
            )
    return v, end, times


def projections(p):
    from run_first import BENCH

    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    actual = mj.MjData(m)
    virtual = mj.MjData(m)
    o, h, s, t, c, e, ph = load(p)
    end = next((z for z, key, _ in e if key == "B_end"), ph["stop"])
    u = np.searchsorted(o[:, 0], end) - 1
    for data in (actual, virtual):
        data.qpos[:] = h[u, 16:43]
    virtual.qpos[19:25] = c[u, 8:14]
    for data in (actual, virtual):
        mj.mj_forward(m, data)

    def site(data):
        v = data.site("x5_ee")
        return v.xpos, v.xmat.reshape(3, 3)

    a, r = site(actual)
    b, ori = site(virtual)
    return dict(
        joint_target_fk_error_mm=1000 * np.linalg.norm(a - b),
        joint_target_angle_deg=np.degrees(np.linalg.norm(angular(r @ ori.T))),
        pad_center_error_mm=1000 * np.linalg.norm(g.midpoint(actual) - g.midpoint(virtual)),
        pad_axis_deg=np.degrees(np.arccos(np.clip(r[:, 1] @ ori[:, 1], -1, 1))),
        J3_constraint=c[u, 64],
        J3_Nm=c[u, 34],
        J3_bias=c[u, 46],
        J4_constraint=c[u, 65],
        J4_Nm=c[u, 35],
        J4_bias=c[u, 47],
        last_fk_vs_logged_um=np.linalg.norm(a - o[u, 8:11]) * 1e6,
    )


def main():
    out = register("summary")
    ends = {}
    runs = []
    joints = []
    slots = []
    for revision, p in allruns():
        v, point, times = check_run(out, revision, p)
        v.update(projections(p))
        runs.append(v)
        joints.extend(times)
        if v["stage"].startswith("Q1"):
            ends[v["stage"]] = point
    for name in ("A", "B-v1", "B-v2"):
        records = {v["stage"]: v for v in runs if name == "B-" + v["version"]}
        for stage in SPEC["cohort"]:
            run = records.get(stage)
            if run:
                status = run["verdict"]
                why = run["failed"]
            else:
                status = "BLOCKED"
                why = {"A": "terminal screen", "B-v1": "support stop", "B-v2": "Q1b timing"}[name]
            slots.append(
                dict(
                    backend=name, stage=stage, run=run["run"] if run else "", status=status, why=why
                )
            )
    csvout(out / "slots.csv", slots)
    check_table(out)
    csvout(out / "runs.csv", runs)
    csvout(out / "joints.csv", joints)
    comparisons = list(pairs(ends))
    csvout(out / "pairs.csv", comparisons)
    csvout(
        out / "endpoints.csv",
        [
            dict(stage=key, **{f"{name}_{j}": v for name, a in z.items() for j, v in enumerate(a)})
            for key, z in ends.items()
        ],
    )
    ownership = loadrows(PRE.parent / "ownership.csv")
    for v in ownership:
        leg = int(v["ctrl"]) < 12
        arm = 12 <= int(v["ctrl"]) < 18
        v.update(
            frequency="RL 48.2-48.6 Hz / control 176-178 Hz" if leg else "control 176-178 Hz",
            transfer="RL" if leg else "HOME to B zero" if arm else "receiver",
            monitor="FSM / support / inference"
            if leg
            else "gate / native watchdog / PD / observer"
            if arm
            else "receiver / encoder",
            writer="mjData.ctrl[" + v["ctrl"] + "]",
        )
    csvout(out / "ownership.csv", ownership)
    for source in (
        SWEEP / "q2.csv",
        SWEEP / "sweep.csv",
        SWEEP / "geometry.csv",
        ARCHIVE / "replay.csv",
        A / "terminal.csv",
    ):
        shutil.copyfile(source, out / source.name)
    need(
        sha(ARCHIVE / "index.json")
        == "14aac96b40a841b45054781f84fa9877f4569f3940acbdab704ab741f206af6b",
        "archive",
    )
    need(sha(A / "terminal.csv") == read(A / "decision.json")["screen"], "cold")
    write_json(
        out / "decision.json",
        dict(
            scope="isolated MuJoCo",
            plan=SPEC,
            build=read(PROOF)["products"],
            pre=sha(PRE),
            archive=ARCHIVE.name,
            archive_hash=sha(ARCHIVE / "index.json"),
            results=dict(
                A=read(A / "decision.json"),
                B1="support stop",
                B2="Q0 PASS / Q1 timing FAIL",
                pair_positions_pass=sum(int(z["passed"]) for z in comparisons),
                Q2="BLOCKED",
                motion=0,
                dry=0,
                loaded=0,
            ),
            files={f.name: sha(f) for f in sorted(out.glob("*.csv"))},
            queries=[LEGACY.name, SWEEP.name],
        ),
    )


if __name__ == "__main__":
    main()
