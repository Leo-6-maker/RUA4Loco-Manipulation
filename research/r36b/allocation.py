"""R36 G0 locked *offline* allocation, goal clock and external-force audit.

The policy receives a released goal only. Keep all script, seed, schedule and
outcome metadata at the task-authority or scorer boundary. No plant launcher.
"""

import ast
import csv
import hashlib
import io
import json
import math
import struct
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INPUTS = ROOT / "reports/r36b/inputs"
R34 = ROOT / "research/r34"
MAIN = "1062d79f5798dec73450c3deec13bd92ff2090ca"
PILOT_SHA = "41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a"
SL_SHA = "c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef"
FROZEN = {
    "dev_calibrate34.py": "63290beb88787e1e6ab8f3ccf533d2d3161749a604ff1a3ad8d878f81ae80239",
    "common34.py": "7c596c54fde214dd531349b2cfa06715e1966eaf42e2a21ef2e633e56b0a88ca",
    "testbed/plant34.cpp": "3547caaed83b9a923369532c35c6fa919f1f563570a0fd8ad4653064afb7a8ba",
    "PROTOCOL34.md": "9128714293fe43af5b775eb1a4839abeec0489f54ad6b42c30e424dc33fdb6b5",
    "scenes/scene_two_station.xml": "a24203efa44762cf10bb0c60d44de2ef8650e2fc95fb7837a167a2ae5f98275a",
}
ARMS = {
    "S": ("B1", "R0"),
    "00": ("H1", "R0"),
    "10": ("H2", "R0"),
    "01": ("H1", "R1"),
    "11": ("H2", "R1"),
}
TEMPLATES = ("F1", "F2", "F3", "F4", "F6", "SL")


def _require(ok, why):
    if not ok:
        raise ValueError(why)


def _read(path, expected):
    raw = path.read_bytes()
    _require(
        not path.is_symlink() and hashlib.sha256(raw).hexdigest() == expected,
        "changed " + path.name,
    )
    return raw


def goal_version(template: str, tick: int) -> int:
    _require(template in TEMPLATES and type(tick) is int and tick >= 0, "invalid goal clock")
    return 2 if template == "F4" and tick >= 1060 else 1


def active_goal(template: str, tick: int) -> tuple[float, float]:
    """Upstream only. Release just this version, even after a skipped transition."""
    version = goal_version(template, tick)
    if template == "F4":
        return (0.425, 1.18 if version == 1 else 0.74)
    return (0.425, 1.12 if template == "SL" else 0.9)


def goal_history(template):
    """Scorer or authority use only. Keep future entries out of the policy."""
    return [(t, active_goal(template, t)) for t in ((0, 1060) if template == "F4" else (0,))]


def _templates():
    # Read only the exact literal used by run_confirm34, never import a legacy runner.
    files = {name: _read(R34 / name, h) for name, h in FROZEN.items()}
    (specs,) = [
        n.value
        for n in ast.parse(files["dev_calibrate34.py"]).body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == "R34_FAMILY_SPECS"
    ]
    entries = {
        name[:2]: record for name, record in ast.literal_eval(specs) if name[:2] in TEMPLATES
    }
    basis = json.loads(_read(INPUTS / "T1_S2_MATRIX.json", SL_SHA))
    sl = basis["cells"][4]
    _require(
        sl["rank"] == 5 and sl["candidate_id"] == "T1S2_05" and basis["init_grip"] == 0.044,
        "SL source",
    )
    entries["SL"] = dict(sl, duration_ticks=basis["deadline_tick"])
    _require(set(entries) == set(TEMPLATES), "family assignment")
    lines = {}
    for name, record in entries.items():
        goal = dict(slot_b_xy=list(active_goal(name, 0)))
        if name == "F4":
            goal.update(slot_shift_tick=1060, slot_shift_xy=list(active_goal(name, 1060)))
        _require(
            record["duration_ticks"] == 4200 and record["public_task"] == goal, "goal schedule"
        )
        script = record["disturbances"]
        _require(script[0].split()[0] in ("CUBE_INIT", "CUBE_INIT_QUAT"), "cube")
        for line in script[1:]:
            _event(line)
        lines[name] = script
    return lines


def _event(line):
    op, trigger, offset, length, kind, *args = line.split()
    offset, length = int(offset), int(length)
    _require(
        op == "ON_EVENT"
        and trigger in ("carry_walk_start", "release_b", "walk_stop_b")
        and 0 <= offset
        and 0 < length
        and offset + length <= 21000,
        "event bounds",
    )
    if kind == "WRENCH":
        _require(args[0] in ("base_link", "target_cube") and len(args) == 7, "wrench body")
        body = args[0]
        vector = list(map(float, args[1:]))
        _require(all(math.isfinite(x) for x in vector) and vector[3:] == [0, 0, 0], "wrench vector")
        force = vector[:3]
    else:
        _require(kind == "GRIP_SLIP" and args == ["0.044"], "slip")
        body = force = None
    # plant34 applies disturbances before processing events at this step.
    # A zero offset starts affecting motion at +1, keeping the original end.
    return dict(
        trigger=trigger,
        kind=kind,
        body=body,
        force_xyz_n=force,
        configured_offset=offset,
        configured_steps=length,
        first_possible_offset=max(offset, 1),
        end_offset_exclusive=offset + length,
    )


def allocations() -> list[dict]:
    scripts = _templates()
    blocks = list(csv.DictReader(io.StringIO(_read(INPUTS / "PILOT32.csv", PILOT_SHA).decode())))
    _require(
        len(blocks) == 32
        and len({b["vision_seed"] for b in blocks}) == 32
        and len({(b["phase"], b["shift"]) for b in blocks}) == 32,
        "independent inputs",
    )
    rows = []
    for number, b in enumerate(blocks, 1):
        name = b["template"]
        p, j, seed, ms = (int(b[k]) for k in ("phase", "shift", "vision_seed", "xr_added_ms"))
        _require(
            0 <= p < 4
            and abs(j) <= 40
            and not j % 2
            and ms in (0, 40)
            and seed >= 0
            and b["block_id"] == f"P{number:02}"
            and b["physical_authorized"] == "0",
            "design bounds",
        )
        arms = [b[f"arm_{i}"] for i in range(1, 6)]
        _require(set(arms) == set(ARMS), "missing arm")
        origin = 2300 + j
        lines = scripts[name]
        digest = hashlib.sha256(("\n".join(lines) + "\n").encode()).hexdigest()
        for position, arm in enumerate(arms, 1):
            policy, scheduler = ARMS[arm]
            order = len(rows) + 1
            key = hashlib.sha256(f"{PILOT_SHA}/{order}".encode()).hexdigest()[:24]
            rows.append(
                dict(
                    run_id=key,
                    order=order,
                    block_id=b["block_id"],
                    position=position,
                    stratum=b["stratum"],
                    arm=arm,
                    policy=policy,
                    scheduler=scheduler,
                    template=name,
                    vision_seed=seed,
                    phase=p,
                    shift=j,
                    origin_step=origin * 5 // 2,
                    relative_rl_phase=(p - origin) % 4,
                    xr_added_ms=ms,
                    delay_ms=ms,
                    duration_ticks=4200,
                    init_grip=0.044,
                    async_rt=True,
                    transport="xr",
                    layout="parallel",
                    obs_mode="deployable",
                    max_recoveries=3,
                    skills="G1",
                    physical_authorized=0,
                    disturbances=list(lines),
                    script_sha256=digest,
                )
            )
    for i in range(5):
        counts = Counter(c["arm"] for c in rows[i::5])
        _require(
            set(counts) == set(ARMS) and all(n in (6, 7) for n in counts.values()), "order balance"
        )
    for ms in (0, 40):
        for tier, counts in [
            ("standard", dict(F1=4, F2=4)),
            ("challenge", dict(F3=2, F4=2, F6=2, SL=2)),
        ]:
            _require(
                Counter(
                    c["template"]
                    for c in rows[::5]
                    if c["stratum"] == tier and c["xr_added_ms"] == ms
                )
                == counts,
                "stratum",
            )
    return rows


def _at_b(old):
    # The translation and attitude sensor positions at a drive are the
    # previous Euler step's geometry. The scene uses an unrotated imu site.
    w, x, y, z = old[11:15]
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    imu_y = old[9] - 0.02557 * 2 * (x * y + w * z) + 0.04232 * 2 * (y * z - w * x)
    return imu_y > 0.45 or abs(yaw) > 1.05


def _anchors(states, events, markers, origin_step):
    origins = [int(m["step"]) for m in markers if m["event"] == "origin"]
    _require(origins == [origin_step], "origin marker")
    started = []
    anchors = {}
    grip = 0.044
    last = origin_step
    for e in events:
        k = int(e["step"])
        _require(
            last <= k and k == origin_step + 5 * int(e["tick"]) and k < len(states), "event clock"
        )
        last = k
        if e["event"] == "grip":
            prev, grip = grip, float(e["grip"])
            if prev < 0.020 and grip >= 0.035 and states[k][50] > 0.45:
                anchors.setdefault("release_b", k)
        if e["event"] == "walk":
            started.append(k)
            if states[k][59] == 3 and states[k][51] > 0.54:
                anchors.setdefault("carry_walk_start", k)
    _require(
        started == [int(m["step"]) for m in markers if m["event"] == "walk_start"], "walk marker"
    )
    for m in markers:
        if m["event"] in ("walk_end", "cancel_walk"):
            k = int(m["step"])
            _require(origin_step <= k < len(states), "stop clock")
            if _at_b(states[k - 1]):
                anchors.setdefault("walk_stop_b", k)
    return anchors


def _again(states, start, index, mask):
    if start is None:
        return None
    for k in range(start + 1, len(states)):
        if int(states[k][index]) & mask and not int(states[k - 1][index]) & mask:
            return k
    return None


def disturbance_rows(states, events, markers, lines, origin_step):
    """Post-hoc only. Require schedule and per-step activity bitsets to agree.

    A wrench bit does not measure force or the split between simultaneous
    active wrenches. The returned impulse is integrated scripted force over
    the verified active interval. Any overlap is explicitly flagged.
    """
    _require(
        0 < origin_step < len(states)
        and all(r[0] == i and abs(r[1] - i * 0.002) < 1e-8 for i, r in enumerate(states)),
        "state timeline",
    )
    anchors = _anchors(states, events, markers, origin_step)
    expected = bytearray(len(states))
    counts = bytearray(len(states))
    rows = []
    for line in lines[1:]:
        cfg = _event(line)
        anchor = anchors.get(cfg["trigger"])
        a = b = None
        bit = 1 if cfg["kind"] == "WRENCH" else 4
        n = 0
        if anchor is not None:
            a, b = (
                anchor + cfg["first_possible_offset"],
                min(len(states), anchor + cfg["end_offset_exclusive"]),
            )
            n = max(0, b - a)
            if not n:
                a = b = None
            else:
                for k in range(a, b):
                    expected[k] |= bit
                    counts[k] += 1
        status = (
            "not_triggered"
            if anchor is None
            else "outside_record"
            if not n
            else "active"
            if n == cfg["end_offset_exclusive"] - cfg["first_possible_offset"]
            else "partial"
        )
        release = cfg["trigger"] == "release_b"
        rows.append(
            dict(
                cfg,
                status=status,
                anchor_step=anchor,
                first_step=a,
                end_exclusive=b,
                observed_offset=a - anchor if a is not None else None,
                active_steps=n,
                impulse_xyz_ns=[f * 0.002 * n for f in cfg["force_xyz_n"]] if bit == 1 else None,
                release_retouch_step=_again(states, anchor, 61, 4) if release else None,
                release_repad_step=_again(states, anchor, 59, 3) if release else None,
                force_retouch_step=_again(states, a, 61, 4) if release else None,
                force_repad_step=_again(states, a, 59, 3) if release else None,
            )
        )
    for i, r in enumerate(states):
        _require(
            r[7] == int(r[7]) and int(r[7]) & 7 == expected[i], f"disturbance bit mismatch at {i}"
        )
    for row in rows:
        row["overlap"] = bool(
            row["active_steps"]
            and any(c > 1 for c in counts[row["first_step"] : row["end_exclusive"]])
        )
    return rows


def disturbance_audit(folder: Path, cell: dict) -> list[dict]:
    """Verify the frozen script plus raw trigger and activation evidence."""
    lines = cell["disturbances"]
    script = ("\n".join(lines) + "\n").encode()
    _require(_read(folder / "disturbances.txt", cell["script_sha256"]) == script, "script bytes")

    def table(name):
        with (folder / name).open(newline="") as f:
            return list(csv.DictReader(f))

    states = list(struct.iter_unpack("<64d", (folder / "states.bin").read_bytes()))
    _require(states and lines == _templates()[cell["template"]], "template mismatch")
    pose = list(map(float, lines[0].split()[1:]))
    _require(math.dist(pose[:3], states[0][49:52]) < 1e-9, "initial position")
    if len(pose) == 7:
        q = pose[3:]
        _require(
            math.dist([x / math.hypot(*q) for x in q], states[0][52:56]) < 1e-9, "initial rotation"
        )
    rows = disturbance_rows(
        states, table("events.csv"), table("markers.csv"), lines, cell["origin_step"]
    )
    for row in rows:
        k = row["anchor_step"]
        t = (k - cell["origin_step"]) // 5 if k is not None else None
        row["goal_at_trigger"] = list(active_goal(cell["template"], t)) if t is not None else None
        row["goal_version"] = goal_version(cell["template"], t) if t is not None else None
    return rows


def historical_probe(directory: Path):
    """Read one previously sealed G3 XR F2 case. No R36 outcome estimate."""
    from research.r34.common34 import DeployableObsFilter

    from .vision import FEED, VisionStream

    manifest = "14ab6f4d5372d837ea6f0068e522e139a26f823f1f97562f0b558b02d110f703"
    hashes = json.loads(_read(directory / "hashes.json", manifest))
    for name in (
        "events.csv",
        "markers.csv",
        "states.bin",
        "disturbances.txt",
        "gate_evidence.json",
        "feed.bin",
    ):
        _read(directory / name, hashes[name])
    lines = _templates()["F2"]
    cell = dict(
        template="F2",
        origin_step=5750,
        disturbances=lines,
        script_sha256=hashes["disturbances.txt"],
    )
    impulse = disturbance_audit(directory, cell)
    seed = next(c["vision_seed"] for c in allocations() if c["template"] == "F2")
    stream = VisionStream(seed)
    old = DeployableObsFilter(seed)
    packets = struct.iter_unpack("<52dQ", (directory / "feed.bin").read_bytes())
    visible = json.loads((directory / "gate_evidence.json").read_bytes())["visibility_ns"]
    h = hashlib.sha256()
    rows = hashlib.sha256()
    lag = Counter()
    dropped = 0
    for pkt, pub in zip(packets, visible, strict=True):
        v = stream.push(pkt[:52], pkt[52], pub)
        b = FEED.pack(*v.row)
        _require(not v.gap and b == FEED.pack(*old.apply(pkt[:52])), "R34 published-frame mismatch")
        rows.update(b)
        h.update(
            (
                json.dumps(v.audit(), allow_nan=False, sort_keys=True, separators=(",", ":")) + "\n"
            ).encode()
        )
        lag[v.lag_ticks] += 1
        dropped += v.dropped
    return dict(
        kind="historical G3 XR F2, exogenous R36 camera replay only",
        source_seal=manifest,
        calls=len(visible),
        noise_seed=seed,
        noise_tape_sha256=stream.tape_sha256,
        passed=True,
        row_sha256=rows.hexdigest(),
        audit_sha256=h.hexdigest(),
        lag_ticks=dict(lag),
        simulated_drops=dropped,
        disturbance=impulse,
    )


def projection():
    return dict(
        plan_sha=MAIN,
        pilot_sha256=PILOT_SHA,
        sl_sha256=SL_SHA,
        sources=FROZEN,
        physical_starts=0,
        authorized=0,
        goal_schedules={k: [[t, list(g)] for t, g in goal_history(k)] for k in TEMPLATES},
        templates={k: [_event(x) for x in v[1:]] for k, v in _templates().items()},
        cells=allocations(),
    )


if __name__ == "__main__":
    raw = (
        json.dumps(projection(), ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
    ).encode()
    _require(raw == (INPUTS / "allocation.json").read_bytes(), "offline expansion differs")
    print("32 blocks, 160 assignments, no launch authority", hashlib.sha256(raw).hexdigest())
