"""Sample unmodified native generalized positions and correlate observations by receipt time."""

import json
from collections import deque
from math import dist

import numpy as np

from rua.evaluation.record import encode, write_json


def reference(window, stamp):
    times, poses = window
    if not times or len(times) != len(poses) or stamp is None:
        return None
    j = int(np.searchsorted(times, stamp))
    if j == 0 or j == len(times):
        return poses[0 if j == 0 else -1]
    a, b = np.array(poses[j - 1]), np.array(poses[j])
    u = (stamp - times[j - 1]) / (times[j] - times[j - 1])
    value = (1 - u) * a + u * b
    for k in range(3, len(a), 7):
        if a[k : k + 4] @ b[k : k + 4] < 0:
            value[k : k + 4] -= 2 * u * b[k : k + 4]
        value[k : k + 4] /= np.linalg.norm(value[k : k + 4])
    return value.tolist()


def snapshot(model, q, wall, sim, latest, run, phase, mode):
    poses = model.read(q)
    stamp, ee = latest.get("ee", (None, [None, None]))
    age = None if stamp is None else wall - stamp
    policy_t = latest.get("policy", (None, None))[0]
    fresh = policy_t is not None and wall - policy_t < 0.25 and age is not None and age < 0.10
    desired = (
        reference(latest.get("policy_window", (0, ([], [])))[1], ee[0])
        if fresh and mode == "WBC"
        else None
    )
    actual = poses["tcp"]
    return {
        **poses,
        "model": model.digest,
        "source": "native",
        "run": run,
        "skill": phase,
        "mode": mode,
        "t": round(sim, 6),
        "wall": wall,
        "q": q.tolist(),
        "ee": actual[:3],
        "reference": desired,
        "desired": desired[:3] if desired else None,
        "err": dist(actual[:3], desired[:3]) * 1000 if desired else None,
        "controller_time": ee[0],
        "feedback_age_s": age,
        "controller_ee": ee[1],
        "state": "running",
        "events": [],
        "name": "Go2-X5",
    }


class Reader:
    def __init__(self, folder, model):
        self.folder = folder
        self.model = model
        self.next = -1
        self.pending = deque()
        self.latest = {}
        self.phase = "A_start"
        self.mode = "START"
        self.sim_offset = self.event_offset = 0

    def read(self, period=0.02):
        raw = self.folder / "sim.bin"
        log = self.folder / "ros.jsonl"
        if not raw.exists() or not log.exists():
            return
        with raw.open("rb") as fh:
            fh.seek(self.sim_offset)
            buf = fh.read()
        count = len(buf) // 256
        self.sim_offset += count * 256
        with log.open("rb") as fh:
            fh.seek(self.event_offset)
            for line in fh:
                if not line.endswith(b"\n"):
                    break
                self.event_offset += len(line)
                ts, key, val = json.loads(line)
                if key in ("ee", "policy_window", "policy", "phase", "mode"):
                    self.pending.append((ts, key, val))
        for row in np.frombuffer(buf, dtype="<f8", count=count * 32).reshape(-1, 32):
            wall, sim = map(float, row[:2])
            while self.pending and self.pending[0][0] <= wall:
                t, k, v = self.pending.popleft()
                self.latest[k] = (t, v)
                if k == "phase":
                    self.phase = v
                if k == "mode":
                    self.mode = v
            if sim + 1e-8 < self.next:
                continue
            self.next = sim + period
            f = snapshot(
                self.model, row[7:], wall, sim, self.latest, self.folder.name, self.phase, self.mode
            )
            f["applied"] = int(row[4])
            yield f


def publish(folder, frame):
    path = folder.parents[1] / "live" / (folder.name + ".json")
    path.parent.mkdir(exist_ok=True)
    write_json(path.with_suffix(".tmp"), frame)
    path.with_suffix(".tmp").replace(path)


def archive(folder, model, summary):
    manifest = json.loads((folder / "manifest.json").read_text())
    if model.digest != manifest["model"]:
        raise ValueError("Scene changed")
    frames = list(Reader(folder, model).read())
    if frames:
        frames[-1]["state"] = "done" if summary["reported"] else "failed"
        tmp = folder / "frames.tmp"
        tmp.write_text("".join(encode(f) + "\n" for f in frames))
        tmp.replace(folder / "frames.jsonl")
    write_json(folder / "metrics.tmp", summary)
    (folder / "metrics.tmp").replace(folder / "metrics.json")
