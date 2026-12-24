"""Historical test set. Freeze equation before selection. Do not qualify old trials anew."""

import hashlib
import json
import os
import struct
from collections import Counter
from pathlib import Path

import mujoco as mj
import numpy as np
from equilibrium import evaluate
from geometry import load, read
from r7_common import BENCH

from rua.evaluation.r2 import table


def extract(d, sha):
    doc = load(d / "manifest.json")
    if doc.get("sys0", {}).get("model") != sha:
        return dict(reason="different or unproved model")
    a = read(d / "ros.jsonl")
    if (d / "emergency.json").exists():
        a = sorted(a + load(d / "emergency.json"), key=lambda r: r[0])
    keys = [t for t, k, v in a if k == "key" and v == "2"]
    if len(keys) != 1:
        return dict(reason="HOLD request count")
    ack = next((t for t, k, v in a if t > keys[0] and k == "mode" and v == "HOLD"), None)
    if not ack:
        return dict(reason="no HOLD readback")
    n, f, p = struct.unpack("<QQQ", (d / "hand.map").open("rb").read(24))
    if not 0 < n <= 65536 or f or p:
        return dict(reason="invalid record header")
    h = np.memmap(d / "hand.map", mode="r", dtype="<f8", shape=(n + 1, 224))[1:]
    j = np.searchsorted(h[:, 0], ack)
    if j >= n or h[-1, 0] - ack < 1.5:
        return dict(reason="short tail")
    a = table(d, "sim2")
    c = a[a[:, 3] == 10]
    if len(c) != n or not np.array_equal(c[:, 20:26], h[:, 35:41]):
        return dict(reason="not aligned")
    changes = a[(a[:, 3] == 5) & (a[:, 4] == 1) & (a[:, 1] >= keys[0])][:, 1]
    if len(changes) != 1 or not changes[0] <= ack:
        return dict(reason="mode transition unverified")
    k = np.searchsorted(c[:, 1], changes[0])
    if not (
        np.all(c[k:, 8:14] == c[k, 8:14])
        and np.all(c[k:, 14:20] == 0)
        and np.all(c[k:, 68:74] == 0)
        and np.all(c[k:, 50:62] == c[k, 50:62])
        and np.all(c[k, 50:56] > 0)
        and np.all(h[k:, 10] == 15)
        and not h[k:, 11].any()
        and not np.any((a[:, 3] == 9) & (a[:, 4] == 1) & (a[:, 1] > changes[0]))
    ):
        return dict(reason="nonconstant HOLD, intervention or support")
    return dict(
        reason="included",
        duration=h[-1, 0] - ack,
        latch=c[k, 8:14].tolist(),
        kp=c[k, 50:56].tolist(),
        first=h[k, 16:43].tolist(),
        last=h[-1, 16:43].tolist(),
        key_sequence="".join(v for t, e, v in read(d / "ros.jsonl") if e == "key"),
        digest=hashlib.sha256(h.tobytes()).hexdigest(),
    )


def select(root, out):
    sha = hashlib.sha256((BENCH / "go2_x5.xml").read_bytes()).hexdigest()
    seen = set()
    docs = []
    for p in sorted(root.glob("rua-*/outputs/*/**/runs/*/hand.map")):
        if "SYS0-R25" in p.parts:
            continue
        try:
            r = extract(p.parent, sha)
        except (ValueError, KeyError, OSError, IndexError, TypeError, struct.error) as e:
            r = dict(reason="record unavailable", error=repr(e))
        if r["reason"] == "included":
            if r["digest"] in seen:
                r = dict(reason="duplicate")
            else:
                seen.add(r["digest"])
        docs.append(dict(path=str(p.parent.relative_to(root)), **r))
    (out / "historical_inputs.json").write_text(json.dumps(docs, indent=2, allow_nan=False))
    print(Counter(t["reason"] for t in docs))


def test_history(out):
    model = mj.MjModel.from_xml_path(str(BENCH / "scene.xml"))
    s = mj.MjData(model)
    result = []
    for r in load(out / "historical_inputs.json"):
        if r["reason"] != "included":
            continue
        x = evaluate(model, np.array(r["first"]), np.array(r["latch"]), np.array(r["kp"]))
        s.qpos[:] = r["last"]
        mj.mj_forward(model, s)
        end = s.site("x5_ee").xpos.copy() * 1000
        # Retrospective diagnostic only: substitute the observed final base.
        conditioned = mj.MjData(model)
        conditioned.qpos[:] = r["first"]
        conditioned.qpos[:7] = r["last"][:7]
        conditioned.qpos[19:25] = x["q"]
        mj.mj_forward(model, conditioned)
        transformed = conditioned.site("x5_ee").xpos.copy() * 1000
        result.append(
            dict(
                path=r["path"],
                keys=r["key_sequence"],
                constant_mm=np.linalg.norm(x["rigid"] - end),
                final_base_diagnostic_mm=np.linalg.norm(transformed - end),
                base_translation_mm=np.linalg.norm(
                    np.array(r["last"][:3]) - np.array(r["first"][:3])
                )
                * 1000,
                prediction_mm=np.linalg.norm(x["eq"] - end),
                arm_rad=max(abs(s.qpos[19:25] - x["q"])),
                observed_mm=(end - x["base"]).tolist(),
                estimate_mm=(x["eq"] - x["base"]).tolist(),
            )
        )
    (out / "history.json").write_text(json.dumps(result, indent=2, allow_nan=False))
    if result:
        print(Counter(r["keys"] for r in result))
        for key in [
            "constant_mm",
            "prediction_mm",
            "final_base_diagnostic_mm",
            "base_translation_mm",
            "arm_rad",
        ]:
            print(key, np.percentile([r[key] for r in result], [0, 50, 100]))


if __name__ == "__main__":
    o = Path(os.environ["O"])
    if not (o / "historical_inputs.json").exists():
        select(Path(os.environ["P"]), o)
    test_history(o)
