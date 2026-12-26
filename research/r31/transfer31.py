"""New installed-manager evidence, distinct from all paired outcomes."""

import os
import sys
from pathlib import Path

import numpy as np
from measure31 import peak
from paired import encode, eq, load, norm
from quant28 import markers
from trials import digest, o, obj, p30, save


def evaluate(d):
    s = obj(d / "scenario.json")
    assert obj(d / "after.json") == s["ownership"] == dict(processes=[], released_after_check=3)
    assert all(digest(d / path) == h for path, h in s["sources"].items())
    events = obj(d / "events.json") if (d / "events.json").exists() else []
    result = dict(
        id=d.name,
        done=False,
        clean=False,
        events=[
            r
            for r in events
            if r[1]
            in (
                "admission",
                "predecessor",
                "r31",
                "offer",
                "complete",
                "reference_family",
                "lag",
                "fatal",
                "fault",
                "outside",
            )
        ],
        exit=events[-3:],
    )
    if not events or (d / "exception.log").exists():
        return result
    stamps = markers(d)
    a, b = load(d)
    eq(a[:, 0], np.arange(len(a)))
    assert stamps[-1][0] == "simulation_end" and stamps[-1][1] == len(a)
    resets = [k for n, k, _ in stamps if n == "reset_OCS2"]
    k = resets[-1] + 2500
    h = [k for n, k, _ in stamps if n == "HOLD"][-1]
    assert np.all(a[k:h, 2] == 2) and np.all(a[h:, 2] == 3)
    b = b[b[:, 0] >= resets[0]]
    cmd = np.array(obj(d / "commands.json"))
    valid = b[:, 17] > 0
    eq(cmd[b[valid, 17].astype(int) - 1, 4:], b[valid, 5:17])
    state = a[b[:, 0].astype(int)]
    assert not (valid & (state[:, 2] == 3)).any()
    u = (b[:, 5:11] - state[:, 79:85]) * [40, 70, 70, 25, 25, 25] + (
        b[:, 11:17] - state[:, 85:91]
    ) * [3, 15, 15, 2, 2, 2]
    np.testing.assert_allclose(u, state[:, 71:77], atol=1e-7)
    np.testing.assert_allclose(u, state[:, 118:124], atol=1e-7)
    paths = obj(d / "paths.json")
    windows = obj(d / "windows.json")
    policies = obj(d / "policies.json")
    xyz = a[k:, 91:94]
    pos = 1000 * (xyz - xyz[0])
    f = norm(pos - [0, 0, 5])
    g = norm(pos - [0, 0, 2])
    evidence = obj(d / "evidence.json")
    checks = []
    for i, (t, n, _, old, doc, goal) in enumerate(paths):
        assert n == 1000 + 760 * i
        w = [r for r in windows if t <= r[0] < (paths[i + 1][0] if i + 1 < len(paths) else np.inf)]
        assert len(w) and np.allclose(w[-1][2][-1], goal, atol=1e-6, rtol=0)
        points = np.asarray([x["position"] for x in doc["ee"]["waypoints"]])
        assert (
            len(points) == 51
            and norm(points[0] - old[:3]) < 1e-9
            and norm(points[0] - points[-1]) <= 0.01
        )
        q = k + i * 1900
        assert max(norm(points - a[q, 91:94])) <= 0.010000001
        drives = b[(b[:, 0] >= q) & (b[:, 0] <= q + 1800) & valid]
        checks.append(
            dict(
                start=q,
                first_solver_ms=(w[0][0] - t) * 1e3,
                windows=len(w),
                commands=len(drives),
                goal=goal,
                delta=(points[-1] - points[0]) * 1000,
            )
        )
    if paths:
        assert len(evidence) == 800 and all(evidence)
    result.update(
        done=True,
        paths=checks,
        first=peak(f, 1800),
        handoff=peak(f, 1900),
        second=peak(g, 3700),
        first_vec=pos[[1300, 1550, 1800]] - [0, 0, 5],
        second_vec=pos[[3200, 3450, 3700]] - [0, 0, 2],
        absolute=norm(xyz[0] - policies[0][5][:3]) * 1e3,
        release_mm=max(norm(a[h:, 91:94] - a[h, 91:94])) * 1000,
        origin=k,
        B=sum(evidence),
        steps=len(a),
    )
    result["clean"] = (
        len(paths) == 2
        and max(result[k] for k in ["first", "second", "handoff"]) <= 0.5
        and all(q["commands"] == 721 for q in checks)
    )
    return result


def audit():
    fixed = Path(obj(p30 / "A1/admission.json")["binary"])
    spec = obj(fixed.parent / "build.json")
    current = Path(os.environ["W"])
    assert digest(fixed) == spec["products"]["fixed"]
    files = {f: digest(current / f) for f in spec["inputs"]}
    assert files == spec["inputs"]
    frozen = obj(p30 / "gate.json")["sources"]
    assert all(digest(k) == v for k, v in frozen.items())
    save(
        o / "installation.json",
        dict(
            build=spec,
            files=files,
            ordinary=digest(current / "build/mujoco/bin/rl_sim_mujoco"),
            frozen=frozen,
        ),
    )


if __name__ == "__main__":
    if "verify" in sys.argv:
        audit()
    r = [evaluate(d) for d in sorted((o / "transfer").iterdir()) if (d / "after.json").exists()]
    (o / "ros.json").write_text(encode(r))
    for x in r:
        print(
            x["id"],
            x["done"],
            x["clean"],
            [round(x.get(k, -1), 4) for k in ("first", "handoff", "second")],
            len(x.get("paths", [])),
        )
