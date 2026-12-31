"""Read-only CPU evidence from R34 H1 prefixes. Stop at the first differing packet."""

import csv
import hashlib
import json
import struct
from dataclasses import asdict
from pathlib import Path

import numpy as np

from research.r35b.b2.intake import digest, require
from research.r35b.b13_policy import _canonical, _state, _typed
from research.r36_joint.lock import plugin
from research.r36_joint.tapes import group
from research.r36b.g1.controls import _timeline
from research.r36b.g1.probes import commit
from research.r36b.g1.provider import Common
from research.r36b.vision import VisionStream
from rua.harness.mobile import MobileRequest


def audit(name):
    folder = (
        Path.home() / "projects/rua-sys0-r34-decision/outputs/SYS0-R34/confirm34_deployable" / name
    )

    def signature():
        return {
            n: digest(folder / n)
            for n in ("states.bin", "ticks.bin", "events.csv", "markers.csv", "scenario.json")
        }

    before = signature()
    sc = json.loads((folder / "scenario.json").read_bytes())
    require(
        sc["id"] == name
        and sc["arm"] == "H1"
        and sc["obs_mode"] == "deployable"
        and sc["family"] in ("F1_nominal", "F3_far_misalign_A_gust", "F6_sideways_cube_nudge")
        and sc["public_task"] == {"slot_b_xy": [0.425, 0.90]},
        "scope",
    )
    states = np.fromfile(folder / "states.bin", dtype="<f8").reshape((-1, 64))
    ticks = np.fromfile(folder / "ticks.bin", dtype="<f8").reshape((-1, 24))
    marks = list(csv.DictReader((folder / "markers.csv").read_text().splitlines()))
    (origin,) = [int(r["step"]) for r in marks if r["event"] == "origin"]
    require(origin == (2300 + sc["shift"]) * 5 // 2, "origin")
    events = [
        r
        for r in csv.DictReader((folder / "events.csv").read_text().splitlines())
        if not r["event"].startswith("safety_stop")
    ]
    history = {int(r["tick"]): r for r in events}
    require(len(history) == len(events), "duplicate")
    key = int(hashlib.sha256(("obs_" + sc["scenario_key"]).encode()).hexdigest()[:8], 16)
    camera = VisionStream(key)
    req = MobileRequest("prefix", goal_xy=(0.425, 0.90), max_retries=3)
    selector = plugin(group()["10"])
    models = [Common(req, "H1"), Common(req, "H2", h2=selector)]
    baseline = hashlib.sha256()
    frames = hashlib.sha256()
    n = 0
    worst = 0.0
    divergence = None
    stage_diff = None
    phase_diff = None
    previous = []
    for t, fields in enumerate(_timeline(states, ticks, events, origin, marks)):
        k = origin + 5 * t
        s = states[k]
        require(
            fields[2] == s[1] and fields[45] is not None and fields[4] == s[2], "stale or uncertain"
        )
        row = [0.0] * 52
        for i, v in fields.items():
            row[i] = float(v)
        # Causal surrogate clock only. No R34 wall or drive claims.
        row[0] = float(t)
        row[3] = float(1_000_000_000 + t * 10_000_000)
        row[8:11] = s[15:18]
        row[15:18] = s[8:11]
        row[18:24] = s[27:33]
        row[24:28] = states[k - 1, 45:49]
        row[28] = s[4]
        row[30:33] = s[49:52]
        row[33:36] = s[56:59]
        row[36:38] = s[59], s[61]
        row[44], row[47] = s[60], s[62]
        row[48:52] = s[52:56]
        # Orientation, body velocity fields unused by the alternatives stay masked.
        v = camera.push(row, int(row[3]))
        frames.update(struct.pack("<52d", *v.row))
        pp = []
        for m in models:
            m.ingest(v, 1)
            pp.append(
                m.propose(
                    v.row,
                    goal_xy=req.goal_xy,
                    goal_version=1,
                    vision_tick=v.source_tick,
                    vision_age_ms=v.vision_age_ms,
                )
            )
        p, q = pp
        if stage_diff is None and _state(models[0]._pending[1]) != _state(models[1]._pending[1]):
            left, right = [vars(m._pending[1]) for m in models]
            stage_diff = dict(
                tick=t,
                keys=[
                    k for k in left if _canonical(_typed(left[k])) != _canonical(_typed(right[k]))
                ],
            )
        if phase_diff is None and p.phase != q.phase:
            phase_diff = t
        if divergence is None and (
            p.reason != q.reason or p.phase != q.phase or p.state_sha256 != q.state_sha256
        ):
            divergence = dict(tick=t, H1=asdict(p), H2=asdict(q))
        previous.append(dict(tick=t, H1=asdict(p), H2=asdict(q)))
        previous = previous[-2:]
        e = history.get(t)
        require(bool(p.cid) == bool(e), f"presence {t}")
        if e:
            op = int(p.packet[0])
            require(
                int(e["id"]) == p.cid
                and int(e["epoch"]) == p.epoch + int(op in (2, 4))
                and e["event"] == ["", "submit", "cancel", "grip", "release", "walk"][op],
                f"event {t}",
            )
            cols = (
                {3: "dx", 4: "dy", 5: "dz", 6: "dur"}
                if op in (1, 5)
                else {7: "grip"}
                if op == 3
                else {}
            )
            for i, j in cols.items():
                worst = max(worst, abs(float(e[j]) - p.packet[i]))
            require(worst < 1e-9, f"payload {t}: {worst}")
            n += 1
        if struct.pack("<12d", *p.packet) != struct.pack("<12d", *q.packet):
            require(signature() == before and all(x.packet[8] == 0 for x in pp), "changed")
            return dict(
                run_id=name,
                raw_sha256=before,
                camera_seed=key,
                common_ticks=t,
                first_tick=t,
                checked_events_inclusive=n,
                max_payload_error=worst,
                inputs_inclusive=frames.hexdigest(),
                equal_packets=baseline.hexdigest(),
                H1=asdict(p),
                H2=asdict(q),
                first_state_or_reason=divergence,
                first_frozen_model_diff=stage_diff,
                first_phase_diff=phase_diff,
                last_two=previous,
                choice=models[-1].choices[-1],
                selections=[(x["wire"]["row"][0], x["action"]) for x in models[-1].choices],
                historical_event={k: v for k, v in e.items() if k not in ("mono_ns",)}
                if e
                else None,
                alternative_outcome=None,
            )
        baseline.update(struct.pack("<12d", *p.packet))
        for m, r in zip(models, pp, strict=True):
            commit(m, r)
    raise ValueError("no divergent packet")


if __name__ == "__main__":
    print(
        json.dumps(
            [
                audit("D34_" + s + "_H1")
                for s in (
                    "F3_far_misalign_A_gust_s0",
                    "F6_sideways_cube_nudge_s1",
                    "F3_far_misalign_A_gust_s2",
                    "F1_nominal_s2",
                )
            ],
            sort_keys=True,
            allow_nan=False,
            indent=2,
        )
    )
