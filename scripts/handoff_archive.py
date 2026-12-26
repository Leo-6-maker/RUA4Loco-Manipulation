"""Prepare a local display-only SYS0 index from the three immutable physical recordings."""

from pathlib import Path

import numpy as np
from check_e005 import need, read, sha
from handoff_data import BASE, CFG, OLD, ROOT, Trace, csvout

from rua.evaluation.r1 import trace
from rua.evaluation.record import encode, run_dir, write_json
from rua.studio.archive import inspect_run
from rua.studio.native import SCENE, NativeModel

DISPLAY = Path("outputs/SYS0")


def pack(x, folder, model, events, *, extra=None, label=None):
    _, _, _, frames = trace(x.folder, model)
    doc = inspect_run(x.folder)
    marks = doc["events"]
    marks["start"] = x.start - 0.25
    marks["HOME 末帧"] = x.wall[np.searchsorted(x.wall, x.start) - 1]
    marks["WBC 接管"] = x.start
    marks["首个无目标周期"] = x.c[np.searchsorted(x.c[:, 1], x.start), 1]
    marks["首次有效桥接"] = x.b[0, 1]
    marks["首次采用"] = x.first
    marks["B 末秒"] = x.end - 1
    lost = np.flatnonzero((x.wall >= x.start) & (x.h[:, 10] != 15))
    if len(lost):
        marks["首次不足四足接触"] = x.wall[lost[0]]
    for ms in CFG["snapshots_ms"][1:]:
        marks[f"接管 +{ms} ms"] = x.start + ms / 1000
        marks[f"桥接 +{ms} ms"] = x.b[0, 1] + ms / 1000
    for _, k, v in x.events:
        if k == "hand_effect":
            marks["夹爪到位 #" + str(int(v[4]))] = v[0]
    doc["reason"] = "接管观测。未下发 reach，未做负载抓取。"
    if extra:
        marks.update(extra)
        doc["reason"] = f"{label} · 仅空载接管 · 未下发轨迹"
    exact = set()
    for event_name, t in marks.items():
        i = x.near(t)
        exact.add(i)
        events.append(
            dict(
                run=x.key,
                event=event_name,
                wall=t,
                sim=x.v[i],
                skew_ms=1000 * (x.wall[i] - t),
                support=int(x.h[i, 10]),
                j4_q=x.c[i, 23],
                j4_cmd=x.c[i, 11],
                j4_ctrl=x.c[i, 35],
            )
        )
    dest = run_dir(DISPLAY, "review")
    robot = read(x.folder / "manifest.json")["sys0"]
    n = 0
    with (dest / "frames.jsonl").open("x") as f:
        for i, a in enumerate(frames):
            if (
                i % 4
                and i not in exact
                and not -0.25 <= a["wall"] - x.start <= 1.0
                and i < len(frames) - 1
            ):
                continue
            need(a["wall"] == x.wall[i] and np.linalg.norm(x.p[i] - a["ee"]) < 1e-7, "FK")
            a.update(
                q=x.h[i, 16:43].tolist(),
                model=robot["model"],
                gap=x.h[i, 7],
                command=x.h[i, 5],
                hand_seq=int(x.h[i, 4]),
                support=int(x.h[i, 10]),
                name=label or "SYS0-R1 · HOME → WBC",
            )
            f.write(encode(a) + "\n")
            n += 1
    write_json(folder / (x.key + ".json"), doc)
    return dict(
        file=dest.name,
        stage=robot["stage"],
        **({"label": label} if label else {}),
        hand_model=robot["model"],
        bench=CFG["bench"],
        valid=True,
        frames=sha(dest / "frames.jsonl"),
        events=sha(folder / (x.key + ".json")),
        count=n,
    )


if __name__ == "__main__":
    out = run_dir(DISPLAY, "archive")
    print(out, flush=True)
    model = NativeModel(Path("../wbc_mujoco_minimal") / SCENE)
    index = {}
    events = []
    for root, k in [(BASE, v) for v in OLD] + [
        (ROOT, read(next(ROOT.glob("registration/*/verified.json"))))
    ]:
        x = Trace(root, k)
        index[x.key] = pack(x, out, model, events)
    write_json(out / "index.json", index)
    csvout(out / "replay.csv", events)
    print(sha(out / "index.json"), [v["count"] for v in index.values()])
