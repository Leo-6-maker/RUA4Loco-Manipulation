"""Pack measured q only, including failed acquisition and cadence events."""

import mujoco as mj
import numpy as np
from first_build import ROOT, SPEC, need, read, run_dir, sha, write_json
from first_score import load, measure
from handoff_archive import DISPLAY
from handoff_data import csvout
from handoff_layers import quaternion
from run_first import BENCH, SLOTS, identity, verify_run

from rua.evaluation.record import encode

SWEEP = ROOT / "sweep/20261222T071254.408639Z_900ae7df"
LEGACY = ROOT / "sweep/20261222T071146.812634Z_c4b3e41c"
A = ROOT / "compare/20261222T071006.385011Z_6b4585d0"


def allruns():
    seal = "fcc7e2377fc267992daab6ea561c04bb4710a43b7c09da1aed4d5fa9392451cd"
    p = ROOT / "runs" / read(ROOT / "slots/Q0/capture.json")["run"]
    need(sha(p / "hashes.json") == seal, "v1")
    for name, h in read(p / "hashes.json").items():
        need(sha(p / name) == h, name)
    yield "v1", p
    frozen = identity()
    for slot in sorted(SLOTS.iterdir()):
        yield "v2", verify_run(slot.name, frozen)


def pose(body):
    return np.r_[body.xpos, quaternion(body.xmat)].tolist()


def pack(rev, p, m, archive, rows):
    o, h, s, t, c, e, ph = load(p)
    run, _ = measure(p)
    stage = run["stage"]
    a = np.flatnonzero(o[:, 4])
    i, j = a[0], a[-1] + 1
    k = np.searchsorted(o[:, 0], ph["hold"])
    end = next((t for t, key, v in e if key == "B_end"), ph["stop"])
    keys = {v: t for t, key, v in e if key == "key"}
    marks = {
        "起身请求": keys["0"],
        "RL 请求": keys["1"],
        "HOME": keys["3"],
        "HOME 末周期": o[i - 1, 0],
        "start": o[i, 0],
        "B 首次采用": o[i, 0],
        "首次积分": s[np.searchsorted(s[:, 1], o[i, 0]), 1],
        "保持检查": ph["hold"],
        "末次采用": o[j - 1, 0],
        "停止请求": ph["stop"],
        "HOLD 锁存": o[j, 0],
        "退出末帧": o[-1, 0],
    }
    desc = "支撑失败" if rev == "v1" else "时序失败" if run["failed"] else "保持合格"
    if rev == "v1":
        marks["支撑不足退出"] = ph["stop"]
        marks["被动等待期间"] = o[np.searchsorted(o[:, 1], 0.75), 0]
    else:
        marks["保持结束"] = end
        b = o[k : np.searchsorted(o[:, 0], end)]
        x = k + np.argmax(np.diff(b[:, 1]))
        marks["最大控制间隔前"] = o[x, 0]
        marks["最大控制间隔后"] = o[x + 1, 0]
    if stage.startswith("Q1"):
        vv = np.load(SWEEP / (stage + "_1.npy"))
        marks["桌面风险（离线）"] = s[np.argmin(vv[:, 1]), 1]
    label = f"R5 · B {rev} · {stage} · {desc}"
    exact = set()
    track = []
    for name, stamp in sorted(marks.items(), key=lambda item: item[1]):
        n = int(np.argmin(abs(o[:, 0] - stamp)))
        exact.add(n)
        track.append(
            dict(
                t=stamp,
                us=(stamp - o[i, 0]) * 1e6,
                label=name,
                unknown=False,
                cycle=n + 1,
                seq=int(o[n, 5]),
                interval_ms=1000 * (o[n, 1] - o[n - 1, 1]) if n else None,
            )
        )
        rows.append(
            dict(
                run=p.name,
                event=name,
                wall=stamp,
                sim=o[n, 1],
                skew_ms=(o[n, 0] - stamp) * 1000,
                cycle=n + 1,
                seq=int(o[n, 5]),
                support=int(h[n, 10]),
                j4=h[n, 38],
                target=c[n, 11],
                Nm=c[n, 35],
            )
        )
    d = mj.MjData(m)
    dest = run_dir(DISPLAY, "review")
    series = []
    with (dest / "frames.jsonl").open("x") as stream:
        for n, x in enumerate(h):
            if n % 2 and n not in exact and n < len(h) - 1:
                continue
            d.qpos[:] = x[16:43]
            mj.mj_forward(m, d)
            tcp = pose(d.site("x5_ee"))
            mode = (
                "B IK"
                if i <= n < j
                else "HOLD"
                if n >= j
                else "HOME"
                if o[n, 0] >= keys["3"]
                else "DAMPING"
            )
            f = dict(
                applied=int(c[n, 5]),
                base=pose(d.body("base_link")),
                command=x[5],
                controller_ee=None,
                controller_time=None,
                desired=None,
                desired_pose=None,
                ee=tcp[:3],
                err=None,
                events=[],
                feedback_age_s=None,
                gap=x[7],
                hand_seq=int(x[4]),
                idx=len(series),
                imu=pose(d.site("imu")),
                mode=mode,
                model=SPEC["model"],
                mount=pose(d.body("x5_base_link")),
                name=label,
                planning=None,
                policy_age_ms=None,
                policy_at=None,
                q=d.qpos.tolist(),
                reference=None,
                run=p.name,
                skill=stage,
                state="failed" if n == len(h) - 1 and run["failed"] else "running",
                source="native",
                support=int(x[10]),
                t=x[1],
                target_at=None,
                tcp=tcp,
                wall=o[n, 0],
            )
            series.append([o[n, 0], tcp[2] * 1000, None, None, None])
            stream.write(encode(f) + "\n")
    path = archive / (p.name + ".json")
    write_json(
        path,
        dict(
            events=marks,
            series=series,
            track=track,
            trace=[[r[0], r[1] / 1000] for r in series],
            issue=None,
            layers=[],
            reason=label + " · 仅空载，未加载桌面或物体",
        ),
    )
    return dict(
        file=dest.name,
        stage="stand",
        label=label,
        hand_model=SPEC["model"],
        bench=BENCH.name,
        valid=not run["failed"],
        frames=sha(dest / "frames.jsonl"),
        events=sha(path),
        count=len(series),
    )


if __name__ == "__main__":
    m = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    archive = run_dir(DISPLAY, "archive")
    rows = []
    records = {p.name: pack(v, p, m, archive, rows) for v, p in allruns()}
    csvout(archive / "replay.csv", rows)
    write_json(archive / "index.json", records)
    print(archive.name, sha(archive / "index.json"), [r["count"] for r in records.values()])
