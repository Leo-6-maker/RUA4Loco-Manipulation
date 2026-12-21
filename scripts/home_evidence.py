"""Review receipts and first-adoption torque terms against the already decomposed R2 logs."""

import sys

import mujoco as mj
import numpy as np
from handoff_data import BASE, BENCH, OLD, csvout, read, sha
from home_history import R1, ROOT
from home_summary import cohort, rows
from sys0_mount import rotation

from rua.evaluation.handoff import onset
from rua.evaluation.r2 import table
from rua.evaluation.record import run_dir, write_json


def verify(root, item):
    p = root / "runs" / item["run"]
    assert sha(p / "hashes.json") == item["frozen"]
    hashes = read(p / "hashes.json")
    for k, v in hashes.items():
        assert sha(p / k) == v
    assert (
        sha(root / "review" / item["review"] / "full.bin")
        == read(root / "review" / item["review"] / "result.json")["codec"]
    )
    return dict(run=item["run"], seal=item["frozen"], files=len(hashes))


def forecast(folder, cells, ref, base, applied):
    """Descriptive split of the largest upward preview revision in the first 250 ms."""
    b = table(folder, "bridge")
    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    d = mj.MjData(m)

    def height(v):
        d.qpos[19:25] = v[6:12]
        mj.mj_forward(m, d)
        mount = d.body("x5_base_link")
        offset = mount.xmat.reshape(3, 3).T @ (d.site("x5_ee").xpos - mount.xpos)
        return 1000 * (v[2] + rotation(*v[3:6])[2] @ offset - ref)

    n = sum(float(a["ms"]) <= 250 for a in cells)
    z = np.array([float(c["ahead_z"]) for c in cells[:n]])
    j = int(np.argmax(np.diff(z))) + 1
    old, new = b[j - 1, 32:44], b[j, 32:44]
    dz = height(new) - height(old)
    assert abs(dz - z[j] + z[j - 1]) < 1e-6
    dm = height(np.r_[new[:6], old[6:]]) - height(old)
    da = height(np.r_[old[:6], new[6:]]) - height(old)
    return dict(
        **base,
        seq_before=j,
        seq_after=j + 1,
        ms=cells[j]["ms"],
        source_changed=bool(b[j - 1, 6] != b[j, 6]),
        obs_dt_ms=1000 * (b[j, 4] - b[j - 1, 4]),
        source_dt_ms=1000 * (b[j, 6] - b[j - 1, 6]),
        old_z=z[j - 1],
        new_z=z[j],
        preview_jump=dz,
        mount_first=dm,
        arm_second=dz - dm,
        arm_first=da,
        mount_second=dz - da,
        nominal_z=cells[j]["nom_z"],
        source_z=cells[j]["source_z"],
        matched_use=any(int(q["bridge"]) == j + 1 for q in applied),
    )


def main(out, nominal):
    forecasts = []
    proof = [verify(BASE, it) for it in OLD]
    proof.append(verify(R1, read(next(R1.glob("registration/*/verified.json")))))
    force, continuous, events, stress, links = [], [], [], [], []
    for slot, p, doc, row in cohort():
        proof.append(verify(ROOT, doc))
        folder = ROOT / "runs" / row["run"]
        reg = read(slot / "registered.json")
        m = read(folder / "manifest.json")
        assert m["home"]["seal"] == reg["seal"]
        raw = table(folder, "sim2")
        c = raw[raw[:, 3] == 10]
        i = np.flatnonzero(c[:, 77])[0]
        j = np.flatnonzero(c[:, 78])[0]
        enc = np.memmap(folder / "hand.map", dtype="<f8", mode="r").reshape(-1, 224)[1 : len(c) + 1]
        assert np.all(c[i:j, 75]) and not c[j:, 75].any()
        rx = rows(p / (doc["run"] + "_matched.csv"))
        assert int(rx[0]["i"]) == j
        br = int(rx[0]["bridge"])
        nominal_rows = rows(nominal / (doc["run"] + ".csv"))
        received = nominal_rows[br - 1]
        assert int(received["seq"]) == br and float(received["source"]) == float(rx[0]["source"])
        tr = rows(p / "transport.csv")[0]
        assert float(tr["q_copy"]) == float(tr["dq_copy"]) == 0
        base = dict(slot=row["slot"], arm=row["arm"], run=row["run"][-8:])
        logs = read(folder / "metrics.json")
        load = read(folder / "loaded.json")
        links.append(
            dict(
                **base,
                head=m["git_commit"],
                frozen=reg["seal"],
                binary=load["fixed"]["sha"],
                WBC=load["go2_x5_ocs2_node"]["sha"],
                MPC=load["mobile_manipulator_mpc_node"]["sha"],
                mujoco=load["libmujoco"],
                seed=m["seed"],
                setup=sha(folder / "manifest.json"),
                exits=logs["exits"],
                status=logs["status"],
                interventions=logs["v1"]["interventions"],
                B=logs["v1"]["B_hold"]["qualified"],
                chain=logs["chain"]["class"],
                all_applied=tr["possible"],
                matched=tr["matched"],
                duplicates=tr["reuse"],
                back=tr["back"],
            )
        )
        for k, phase in [(i - 1, "HOME"), (i, "gap_start"), (j - 1, "gap_end"), (j, "first_use")]:
            a = c[k]
            tq = a[53] * (a[11] - enc[k, 124])
            tv = a[59] * (a[17] - enc[k, 142])
            assert abs(tq + tv + a[71] - a[35]) < 1.0e-5
            force.append(
                dict(
                    **base,
                    phase=phase,
                    cycle=k + 1,
                    sim=a[4],
                    q_ref=a[11],
                    encoder=enc[k, 124],
                    dq_ref=a[17],
                    speed=enc[k, 142],
                    position=tq,
                    velocity=tv,
                    ff=a[71],
                    request=a[35],
                    bias_sample=a[47],
                    signed_jump=a[35] - c[k - 1, 35],
                    absolute_loss=abs(a[35] - c[i - 1, 35]),
                )
            )
        near = rows(p / "integration.csv")
        t = np.array([float(v["ms"]) for v in nominal_rows])

        def positive(k, t=t, nominal_rows=nominal_rows):
            a = onset(t / 1000, [max(0.0, float(v[k])) for v in nominal_rows], 2, 0.02, 0.012)
            return None if a is None else 1000 * a

        continuous.append(
            dict(
                **base,
                rx_id=rx[0]["rx"],
                bridge=br,
                selected=rx[0]["policy"],
                query_nominal_z=received["nom_z"],
                source_z=received["source_z"],
                eval_z=received["eval_z"],
                ahead_z=received["ahead_z"],
                positive_source=positive("source_z"),
                positive_nominal=positive("nom_z"),
                positive_eval=positive("eval_z"),
                positive_ahead=positive("ahead_z"),
                max_closure=max(
                    float(u["closure"]) for u in rows(p / "policy.csv") if int(u["covered"])
                ),
            )
        )
        forecasts.append(forecast(folder, nominal_rows, table(folder, "bridge")[0, 78], base, rx))
        rows0 = [v for v in near if 0 <= float(v["ms"]) < 500]
        for foot, bit in zip(["FL", "FR", "RL", "RR"], [1, 2, 4, 8], strict=True):
            absent = [v for v in rows0 if not int(float(v["mask"])) & bit]
            N = [float(v[foot]) for v in rows0]
            stress.append(
                dict(
                    **base,
                    foot=foot,
                    first_missing=absent[0]["ms"] if absent else None,
                    missing_ms=len(absent) * 2,
                    min_N=min(N),
                    max_N=max(N),
                    mean_N=np.mean(N),
                )
            )
        start = read(p / "events.json")["t0 切入 WBC"]
        for key, wall in read(p / "events.json").items():
            k = np.argmin(abs(c[:, 1] - wall))
            evt = min(
                nominal_rows,
                key=lambda v, wall=wall, start=start: abs(float(v["ms"]) - (wall - start) * 1000),
            )
            delay = float(evt["ms"]) - (wall - start) * 1000
            events.append(
                dict(
                    **base,
                    event=key,
                    wall=wall,
                    nearest_cycle=k + 1,
                    nearest_sim=c[k, 4],
                    skew_ms=(c[k, 1] - wall) * 1000,
                    obs_skew_ms=delay,
                    nearest_selected_obs=evt["obs"] if abs(delay) <= 6 else None,
                )
            )
    for fn, v in [
        ("forecast", forecasts),
        ("effort", force),
        ("first", continuous),
        ("events", events),
        ("feet", stress),
        ("identity", links),
        ("seals", proof),
    ]:
        csvout(out / (fn + ".csv"), v)
    for k in ["binary", "WBC", "MPC", "mujoco"]:
        assert len({v[k] for v in links}) == 1
    write_json(
        out / "evidence.json",
        dict(
            verified=len(proof),
            files=sum(v["files"] for v in proof),
            arm_variants=2,
            builds=1,
            boot_count=len(links),
        ),
    )


if __name__ == "__main__":
    out = run_dir(ROOT, "evidence")
    print(out, flush=True)
    main(out, ROOT / "nominal" / sys.argv[1])
