"""Isolated post-run physical scoring, with no access to method, report, seed or conditions."""

from math import dist, isfinite


def sample(model, data):
    cube = model.geom("payload").id
    table = model.geom("bench").id
    pads = {model.geom(name).id for name in ("jaw_l", "jaw_r")}
    pairs = [set(pair) for pair in data.contact.geom if cube in pair]
    return dict(
        t=float(data.time),
        xyz=data.qpos[9:12].tolist(),
        velocity=data.qvel[9:12].tolist(),
        table=any(table in pair for pair in pairs),
        pad=any(pads & pair for pair in pairs),
    )


def score(samples, stop, cfg):
    tail = samples[-cfg["samples"] :]
    if len(tail) != cfg["samples"] or stop:
        return False
    return all(
        all(map(isfinite, [s["t"], *s["xyz"], *s["velocity"]]))
        and abs(s["t"] - tail[0]["t"] - i * cfg["dt"]) < 1e-8
        and s["table"]
        and not s["pad"]
        and dist(s["xyz"], cfg["target_m"]) < cfg["distance_m"]
        and dist(s["velocity"], (0, 0, 0)) < cfg["speed_m_s"]
        for i, s in enumerate(tail)
    )
