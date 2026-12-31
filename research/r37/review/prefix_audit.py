"""Offline R37 v1 counterfactual audit of the five original J1 H1/R1 prefixes.

Requires Python 3.11 and NumPy. Run from any directory with -I -B and redirect stdout.
No RUA imports, checkpoints, simulation, runtime, policy calls, or post-divergence
rollouts. The R34 reconstruction covers only the branches in these exact sealed tapes.
The matrix check consumes assignment metadata alone, never a D or V noise stream.
"""

import argparse
import ast
import bisect
import csv
import hashlib
import io
import itertools
import json
import math
import os
import struct
from collections import Counter
from copy import copy
from dataclasses import dataclass
from pathlib import Path

import numpy as np

PERMIT = "f79de6d2432626c647512e487908ac034a759121ff3f6e072e2b7b736d462244"
CANDIDATES = "863ee1ce34d88d423051f632eb9de12c81545f82797fdfc08a4f7b03ed40a737"
INDEX = "60e29c781286074a0e71fd33a2f8ebc28bcde13f7dac33bda8f1b14b841a7091"
PILOT = "41bd1cb3ed5723501b179b250c60b34d1888dfdbd8ed01329e54f8934efdc06a"
SCENE = "a24203efa44762cf10bb0c60d44de2ef8650e2fc95fb7837a167a2ae5f98275a"
FAMILIES = "63290beb88787e1e6ab8f3ccf533d2d3161749a604ff1a3ad8d878f81ae80239"
SL = "c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef"
H1 = "79240c9e577fc33687b3334f12a983740edb2716b88a8fe653df0ceab436f854"
COMMON = "7c596c54fde214dd531349b2cfa06715e1966eaf42e2a21ef2e633e56b0a88ca"
ARMS = ("C0", "C1", "C2", "C3")
PLACE = "DESCEND_PLACE"
IDLE = (0.0,) * 12
FEED = struct.Struct("<52dQ")
PACKET = struct.Struct("<12d")


def check(test, why):
    if not test:
        raise ValueError(why)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, allow_nan=False, separators=(",", ":"), sort_keys=True).encode()


def fingerprint(obj):
    return sha(canonical(obj))


def pinned(path, wanted):
    data = path.read_bytes()
    check(not path.is_symlink() and sha(data) == wanted, f"source mismatch {path.name}")
    return data


def csv_rows(raw):
    return list(csv.DictReader(io.StringIO(raw.decode())))


def source_templates(repo):
    """Read frozen literals without importing scripts or executing allocation code."""
    node = ast.parse(pinned(repo / "research/r34/dev_calibrate34.py", FAMILIES))
    (literal,) = [
        n.value
        for n in node.body
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", "") == "R34_FAMILY_SPECS"
    ]
    families = {k[:2]: v for k, v in ast.literal_eval(literal)}
    slip = json.loads(pinned(repo / "reports/r36b/inputs/T1_S2_MATRIX.json", SL))
    item = slip["cells"][4]
    check(item["candidate_id"] == "T1S2_05" and slip["init_grip"] == 0.044, "slip basis")
    families["SL"] = dict(item, duration_ticks=slip["deadline_tick"])
    return families


def matrix(repo, permit, assigned):
    """Independent static expansion. The returned order digest includes every run ID."""
    old = csv_rows(pinned(repo / "reports/r36b/inputs/PILOT32.csv", PILOT))
    methods = source_templates(repo)
    seen_ids = {x["run_id"] for x in assigned}
    seeds = {int(x["vision_seed"]) for x in old}
    pairs = {(int(x["phase"]), int(x["shift"])) for x in old}
    check(len(seeds) == len(pairs) == 32 and len(seen_ids) == len(assigned) == 160, "J1 design")
    check(permit["scope"]["arms"] == list(ARMS), "order of candidates")
    output = {}
    for spec, (stage, n) in zip(permit["phases"], (("D", 8), ("V", 24)), strict=True):
        blocks = csv_rows(pinned(repo / spec["path"], spec["sha256"]))
        check(spec["stage"] == stage and len(blocks) == spec["blocks"] == n, "block count")
        expanded, symbols, cells, inventory = [], [], [], []
        balance, coverage = Counter(), Counter()
        for ordinal, b in enumerate(blocks, 1):
            key = f"{stage}{ordinal:02d}"
            family = b["template"]
            phase, shift, seed, latency = (
                int(b[k]) for k in ("phase", "shift", "vision_seed", "xr_added_ms")
            )
            check(
                b["block_id"] == key
                and b["physical_authorized"] == "0"
                and family in ("F1", "F2", "F3", "F4", "F6", "SL")
                and b["stratum"] == ("standard" if family in ("F1", "F2") else "challenge")
                and latency in (0, 40)
                and phase in range(4)
                and shift in range(-40, 41, 2)
                and (phase, shift) not in pairs
                and seed not in seeds,
                "assignment " + key,
            )
            expected_seed = int(sha(f"rua-r37-20261229/{key}".encode())[:8], 16) % (2**31)
            check(seed == expected_seed, "seed " + key)
            seeds.add(seed)
            pairs.add((phase, shift))
            coverage[family, latency] += 1
            method = methods[family]
            goal = {"slot_b_xy": [0.425, {"F4": 1.18, "SL": 1.12}.get(family, 0.9)]}
            if family == "F4":
                goal.update(slot_shift_tick=1060, slot_shift_xy=[0.425, 0.74])
            check(method["public_task"] == goal and method["duration_ticks"] == 4200, "intent")
            script = method["disturbances"]
            digest = sha(("\n".join(script) + "\n").encode())
            check(
                {c["script_sha256"] for c in assigned if c["template"] == family} == {digest},
                "script drift",
            )
            order = [b[f"arm_{j}"] for j in range(1, 5)]
            check(sorted(order) == list(ARMS), "arm assignment")
            for pos, arm in enumerate(order, 1):
                number = len(expanded) + 1
                rid = fingerprint([permit["campaign"], stage, spec["sha256"], number])[:24]
                check(rid not in seen_ids, "run ID reuse")
                seen_ids.add(rid)
                balance[latency, pos, arm] += 1
                symbols.append([rid, key, arm])
                cell = dict(
                    run_id=rid,
                    stage=stage,
                    order=number,
                    block_id=key,
                    position=pos,
                    stratum=b["stratum"],
                    arm=arm,
                    policy="H1",
                    rule=("original", "limit", "stall", "budget")[ARMS.index(arm)],
                    scheduler="R1",
                    template=family,
                    vision_seed=seed,
                    phase=phase,
                    shift=shift,
                    origin_step=(2300 + shift) * 5 // 2,
                    relative_rl_phase=(phase - 2300 - shift) % 4,
                    xr_added_ms=latency,
                    delay_ms=latency,
                    duration_ticks=4200,
                    init_grip=0.044,
                    async_rt=True,
                    transport="xr",
                    layout="parallel",
                    obs_mode="deployable",
                    max_recoveries=3,
                    skills="G1",
                    physical_authorized=0,
                    disturbances=script,
                    script_sha256=digest,
                )
                cells.append(cell)
                goals = [[0, goal["slot_b_xy"]]]
                if family == "F4":
                    goals.append([1060, goal["slot_shift_xy"]])
                inventory.append(dict(cell, goals=goals))
                expanded.append(
                    [
                        number,
                        key,
                        pos,
                        arm,
                        rid,
                        family,
                        phase,
                        shift,
                        (2300 + shift) * 5 // 2,
                        (phase - 2300 - shift) % 4,
                        latency,
                        seed,
                        digest,
                        goal,
                        4200,
                        0.044,
                        3,
                    ]
                )
        check(len(expanded) == spec["cells"] == 4 * n, "cell count")
        check(len(balance) == 32 and set(balance.values()) == {n // 8}, "position balance")
        if stage == "V":
            check(len(coverage) == 12 and set(coverage.values()) == {2}, "coverage")
        output[stage] = dict(
            csv_sha256=spec["sha256"],
            blocks=n,
            cells=len(expanded),
            each_position_per_delay=n // 8,
            ordered_run_block_arm_sha256=fingerprint(symbols),
            static_expansion_sha256=fingerprint(expanded),
            assignments_sha256=fingerprint(cells),
            assignments_with_goals_sha256=fingerprint(inventory),
            minimum_seconds=300 + 75 * len(expanded),
        )
    check(len(seen_ids) - 160 == permit["total_cell_cap"] == 128, "total")
    return output


@dataclass(frozen=True)
class View:
    """Only public signals needed by the reconstructed FSM and candidate rules."""

    tick: int
    epoch: int
    active: int
    busy: bool
    tcp: tuple
    q_xyzw: tuple
    base: tuple
    grip: float
    position: tuple
    velocity: tuple
    pads: bool
    support: int
    walking: bool
    yaw: float
    settled: int
    standing: bool
    q_wxyz: tuple
    source: int
    fresh: bool
    age_ms: float
    dropped: bool


def standing(row):
    return (
        row[28] == 15 and not row[38] and row[45] >= 55 and row[43] < 0.035 and abs(row[41]) < 0.08
    )


def project(feed, seed, archived):
    """One PCG64 camera draw per physical feedback tick, even between decisions.

    This sealed sample has contiguous FEED ticks. The final protection reuses the
    last tick, is identified by arrival order, and cannot yield another decision.
    """
    rng = np.random.Generator(np.random.PCG64(seed))
    scales = np.array([0.0025, 0.0025, 0.0015] + [0.004] * 3 + [0.015] * 4)
    images, source = {}, None
    for t, (r, audit) in enumerate(zip(feed, archived, strict=True)):
        check(
            r[3] == audit["packet_ns"] <= r[52] == audit["arrival_ns"]
            and r[0] == audit["tick"]
            and r[1] == audit["sim_s"]
            and r[2] == audit["capture_s"]
            and r[52] <= audit["visible_ns"]
            and all(map(math.isfinite, r)),
            "arrival",
        )
        if r[29]:
            check(
                t == len(feed) - 1
                and r[0] == t - 1
                and audit["protected"]
                and audit["source_tick"] is None
                and audit["row_sha256"] is None,
                "protected EOF",
            )
            check(
                r[4] == 2
                and r[29] == 1
                and 0 <= r[28] <= 15
                and all(r[i] == 0 for i in (*range(7, 28), *range(30, 52))),
                "alarm format",
            )
            return
        check(t == r[0] and r[4] == 2 and 0 <= r[1] - r[2] <= 0.025, "unexpected J1 feed")
        noise = rng.standard_normal(10) * scales
        q = r[48:52] + noise[6:]
        q /= np.linalg.norm(q)
        images[t] = (tuple(map(float, r[30:36] + noise[:6])), tuple(map(float, q)))
        drop = t >= 3 and rng.random() < 0.05
        previous = source
        if not drop:
            source = max(0, t - 3)
        pv, q = images[source]
        grip = (r[24] + r[25]) / 2
        pad = 0.009 <= grip <= 0.026 and r[44] > 0.2
        support = 2 if pv[2] < 0.25 else 0 if pv[2] > 0.545 else 1 if pv[1] < 0.45 else 4
        # Compare the complete historical projection before discarding clock and event metadata.
        projected = (*r[:30], *pv, 3.0 if pad else 0.0, support, *r[38:48], *q)
        check(
            audit["row_sha256"] == sha(struct.pack("<52d", *projected))
            and audit["source_tick"] == source
            and audit["dropped"] == drop
            and not audit["missing"]
            and not audit["protected"]
            and audit["gap"] == 0
            and audit["source_arrival_ns"] == feed[source][52]
            and audit["source_visible_ns"] == archived[source]["visible_ns"]
            and audit["source_packet_ns"] == feed[source][3]
            and audit["source_capture_s"] == feed[source][2]
            and audit["lag_ticks"] == t - source
            and audit["drop_age_ms"] == 10 * max(0, t - source - 3)
            and audit["vision_age_ms"] == 1000 * (r[1] - feed[source][2]),
            f"camera {t}",
        )
        yield View(
            t,
            int(r[5]),
            int(r[6]),
            bool(r[7]),
            r[8:11],
            r[11:15],
            r[15:17],
            grip,
            pv[:3],
            pv[3:],
            pad,
            support,
            bool(r[38]),
            r[42],
            int(r[45]),
            standing(r),
            q,
            source,
            source != previous,
            1000 * (r[1] - feed[source][2]),
            drop,
        )


def target(template, tick):
    """Supervisor only. No future goal or template identifier enters the decision rules."""
    if template == "F4":
        return ((0.425, 1.18), 1) if tick < 1060 else ((0.425, 0.74), 2)
    return (0.425, 1.12 if template == "SL" else 0.9), 1


def body(delta, yaw):
    x, y = delta
    c, s = math.cos(yaw), math.sin(yaw)
    return c * x + s * y, c * y - s * x


def g1(v, destination):
    """Parallel-station G1 displacement and duration in the world frame."""
    error = tuple(d - x for d, x in zip(destination, v.tcp, strict=True))
    x, y = body(error[:2], v.yaw)
    dx, dy = body((x * (2.8 if x >= 0 else 1.8), 2.65 * y), -v.yaw)
    ref = np.array([dx, dy, 1.45 * error[2]])
    length = float(np.linalg.norm(ref))
    if length > 0.14:
        ref *= 0.14 / length
        length = 0.14
    return (*map(float, ref), max(0.45, min(2.5, length / 0.11)))


def dock(goal):
    return (min(0.01, goal[0] - 0.415), goal[1])


def arm_reachable(v, goal, at_start=False):
    dx, dy = body((goal[0] - v.base[0], goal[1] - v.base[1]), v.yaw)
    core = 0.375 <= dx <= 0.445 and abs(dy) <= 0.095
    extended = 0.36 <= dx <= 0.46 and abs(dy) <= 0.165 and (at_start or (4200 - v.tick) < 2200)
    return abs(v.yaw) <= 0.35 and (core or extended)


@dataclass
class Baseline:
    """Independent R34 H1 interpreter for the branches encountered on J1 arm 01.

    It explicitly rejects unsupported branches instead of switching to recorded actions.
    The scheduler can veto only a staged movement on these five tapes.
    """

    goal: tuple
    phase: str = "INIT_CHECK_A"
    entered: int = 0
    cid: int = 1000
    last_move: int = -100
    count: int = 0
    grip_sent: bool = False
    grasp: tuple = ()
    waypoints: tuple = ()
    walk_next: str = ""
    cancel_sent: bool = False
    loss_ticks: int = 0
    recoveries: int = 0

    def enter(self, phase, tick):
        self.phase = phase
        self.entered = tick
        self.count = 0
        self.grip_sent = False
        self.cancel_sent = False
        return IDLE

    def issue(self, v, op, xyz_duration=(0.0,) * 4, width=0.0):
        self.cid += 1
        if op in (1, 5):
            self.last_move = v.tick
        if op == 1:
            self.count += 1
        return (
            float(op),
            float(self.cid),
            float(v.epoch),
            *xyz_duration,
            width,
            0.0,
            0.0,
            0.0,
            0.0,
        )

    def start_walk(self, v, destination, phase):
        dx, dy = dock(destination)
        check(abs(dy - v.base[1]) > 0.08 or v.base[0] > 0.03, "unexpected short walk")
        self.waypoints = ((-0.075, v.base[1]), (-0.075, dy), (dx, dy))
        self.walk_next = phase
        self.loss_ticks = 0
        return self.enter("WALK_EXEC", v.tick)

    def walk(self, v):
        if self.walk_next == "CHECK_ALIGN_B":
            self.loss_ticks = self.loss_ticks + 1 if not v.pads and v.position[2] < 0.56 else 0
            check(self.loss_ticks < 6, "unmodelled loss")
        if not self.waypoints:
            if v.walking and not self.cancel_sent:
                self.cancel_sent = True
                return self.issue(v, 2)
            if not v.walking and v.settled >= 55:
                self.enter(self.walk_next, v.tick)
            return IDLE
        dx, dy = (a - b for a, b in zip(self.waypoints[0], v.base, strict=True))
        lateral = math.hypot(dx, dy)
        yaw = (math.pi - v.yaw) % (2 * math.pi) - math.pi
        dist_tol, yaw_tol = (0.032, 0.09) if len(self.waypoints) == 1 else (0.055, 0.14)
        if lateral <= dist_tol and abs(yaw) <= yaw_tol:
            self.waypoints = self.waypoints[1:]
            return IDLE
        if v.tick - self.last_move < 10:
            return IDLE
        x, y = body((dx, dy), v.yaw)
        if abs(yaw) > 0.28:
            vx, vy = (min(0.1, max(-0.1, 0.8 * a)) for a in (x, y))
            w = min(0.5, max(-0.5, 1.5 * yaw))
        else:
            speed = min(0.26, max(0.145, 1.6 * lateral))
            vx, vy = (
                (
                    min(limit, max(-limit, speed * (a / lateral)))
                    for a, limit in ((x, 0.24), (y, 0.26))
                )
                if lateral > dist_tol
                else (0.0, 0.0)
            )
            w = min(0.45, max(-0.45, 1.5 * yaw))
            if abs(yaw) > yaw_tol and abs(w) < 0.24:
                w = math.copysign(0.24, w)
        return self.issue(v, 5, (vx, vy, w, 0.28))

    def step(self, v, goal):
        t = v.tick
        if t >= 4200 or self.phase == "DONE":
            check(self.phase == "DONE", "unexpected deadline branch")
            return IDLE
        if goal != self.goal:
            check(
                self.phase == "WALK_EXEC"
                and self.walk_next == "CHECK_ALIGN_B"
                and v.base[0] <= -0.005,
                "unmodelled goal change",
            )
            self.goal = goal
            self.waypoints = ((-0.075, goal[1]), dock(goal))
        if self.phase == "INIT_CHECK_A":
            if not arm_reachable(v, v.position, True):
                return self.start_walk(v, v.position, "OPEN_GRIP")
            self.enter("OPEN_GRIP", t)
        if self.phase == "WALK_EXEC":
            return self.walk(v)
        if self.phase == "CHECK_ALIGN_B":
            if v.settled < 55:
                return IDLE
            check(
                v.pads and v.position[2] >= 0.555 and arm_reachable(v, goal), "unexpected B align"
            )
            self.enter("PRE_PLACE", t)
        phase = self.phase
        elapsed = t - self.entered
        if phase in ("OPEN_GRIP", "REGRASP_B_OPEN"):
            if v.settled < 55:
                return IDLE
            if not self.grip_sent:
                self.grip_sent = True
                _, x, y, _ = v.q_wxyz
                long_axis = abs(1 - 2 * (x * x + y * y))
                z = v.position[2] + (0.009 if long_axis >= 0.55 else 0.011)
                self.grasp = (*v.position[:2], min(0.538, max(0.530, z)))
                return self.issue(v, 3, width=0.044)
            if v.grip >= 0.04 or elapsed >= 35:
                self.enter("PRE_GRASP" if phase == "OPEN_GRIP" else "REGRASP_B_PRE", t)
            return IDLE
        if phase in ("CLOSE_GRIP", "REGRASP_B_CLOSE", "RELEASE"):
            opening = phase == "RELEASE"
            if not self.grip_sent:
                self.grip_sent = True
                return self.issue(v, 3, width=0.044 if opening else 0.0)
            if elapsed >= (35 if opening else 42):
                self.enter(
                    {
                        "RELEASE": "RETRACT",
                        "CLOSE_GRIP": "LIFT",
                        "REGRASP_B_CLOSE": "REGRASP_B_LIFT",
                    }[phase],
                    t,
                )
            return IDLE
        if phase == "VERIFY_TERMINAL":
            speed = math.hypot(*v.velocity)
            if elapsed < 35 or (speed > 0.015 and elapsed < 85):
                return IDLE
            x, y, z = v.position
            check(
                v.support == 4 and 0.37 <= x <= 0.77 and 0.66 <= y <= 1.28 and 0.49 <= z <= 0.56,
                "unexpected support",
            )
            if not v.pads and math.dist(v.position[:2], goal) <= 0.015 and speed < 0.015:
                return self.enter("DONE", t)
            check(
                self.recoveries < 3 and 4200 - t >= 1080 and arm_reachable(v, v.position),
                "unmodelled recovery path",
            )
            self.recoveries += 1
            return self.enter("REGRASP_B_OPEN", t)
        if v.busy or t - self.last_move < 7:
            return IDLE
        if phase == PLACE:
            if self.count >= 8 or (
                math.dist(v.position[:2], goal) <= 0.009 and abs(v.tcp[2] - 0.53) <= 0.0065
            ):
                return self.enter("RELEASE", t)
            destination = (
                v.tcp[0] + (goal[0] - v.position[0]),
                v.tcp[1] + (goal[1] - v.position[1]),
                0.53,
            )
            return self.issue(v, 1, g1(v, destination))
        xy = self.grasp[:2]
        destination, tol, limit, next_phase = {
            "PRE_GRASP": ((*xy, 0.61), 0.008, 6, "DESCEND_GRASP"),
            "REGRASP_B_PRE": ((*xy, 0.61), 0.008, 6, "REGRASP_B_DESCEND"),
            "DESCEND_GRASP": (self.grasp, 0.006, 6, "CLOSE_GRIP"),
            "REGRASP_B_DESCEND": (self.grasp, 0.006, 6, "REGRASP_B_CLOSE"),
            "LIFT": ((*xy, 0.625), 0.014, 5, "WALK_EXEC"),
            "REGRASP_B_LIFT": ((*xy, 0.625), 0.014, 5, "CHECK_ALIGN_B"),
            "PRE_PLACE": ((*goal, 0.61), 0.008, 6, PLACE),
            "RETRACT": ((goal[0] - 0.045, goal[1], 0.625), 0.015, 4, "VERIFY_TERMINAL"),
        }[phase]
        if self.count < limit and math.dist(v.tcp, destination) > tol:
            return self.issue(v, 1, g1(v, destination))
        if phase == "LIFT":
            check(v.pads and v.position[2] >= 0.56, "unexpected initial lift")
            return self.start_walk(v, goal, "CHECK_ALIGN_B")
        return self.enter(next_phase, t)


def wrist_mm(v):
    """31 points on the 90 mm capsule. Deduct its radius and 1.5 mm sample error."""
    x, y, z, w = v.q_xyzw
    check(abs(math.hypot(x, y, z, w) - 1) < 1e-8, "TCP quaternion")
    a = (1 - 2 * (y * y + z * z), 2 * (x * y + w * z), 2 * (x * z - w * y))
    b = (2 * (x * z + w * y), 2 * (y * z - w * x), 1 - 2 * (x * x + y * y))
    half = (180, 290, 250)
    center = (570, 970, 250)
    gaps = []
    for offset in range(0, 91, 3):
        coords = [
            1000 * p + (offset - 142.4) * u - 0.1057 * k
            for p, u, k in zip(v.tcp, a, b, strict=True)
        ]
        gaps.append(
            math.hypot(
                *(max(0, abs(d - c) - h) for d, c, h in zip(coords, center, half, strict=True))
            )
        )
    return min(gaps) - 31.5


def bottom_mm(v):
    """Noisy oriented cube extent along world Z."""
    w, x, y, z = v.q_wxyz
    radius = 18 * (abs(2 * (x * z - w * y)) + abs(2 * (y * z + w * x))) + 22 * abs(
        1 - 2 * (x * x + y * y)
    )
    return 1000 * v.position[2] - 500 - radius


@dataclass(frozen=True)
class Down:
    cid: int
    tick: int
    start_mm: float
    dz_mm: float
    active: int
    written: int


def proposals(v, goal, memory, baseline, packet, live):
    """Only the first changed proposal is identifiable, so prior extra waits are zero.

    All other quantities for the original trajectory are computed as diagnostics even
    after an alternate has left the prefix. No new choice is assigned to that arm.
    """
    history = memory.confirmed
    count = baseline.count
    delta = 1000 * packet[5]
    ready = not v.busy and v.standing and v.tick < 4200 and v.tick - baseline.last_move >= 7
    complete = bool(
        history
        and len(history) == count
        and memory.pending is None
        and history[-1].cid == v.active
        and history[-1].dz_mm < 0
        and all(baseline.entered <= d.tick < d.active <= v.tick for d in history)
    )
    trusted = ready and complete and v.fresh and 0 <= v.age_ms <= 30.000001
    xy = 1000 * math.dist(v.position[:2], goal)
    residual = 1000 * (v.tcp[2] - 0.53)
    steps = [(x.cid, x.written, x.active) for x in history]
    if memory.pending:
        cid, _, _, _, cut, _ = memory.pending
        steps.append((cid, cut, None))
    progress = history[-1].start_mm - 1000 * v.tcp[2] if complete else None
    now = dict(
        xy=xy,
        z=residual,
        progress=progress,
        usable=trusted,
        dual_proxy=v.pads,
        support_proxy=v.support == 4,
        consecutive=memory.stable,
        wait_age=0,
    )
    estimate = None
    if complete:
        wrist = wrist_mm(v)
        bottom = bottom_mm(v)
        retract = 1000 * g1(v, (goal[0] - 0.045, goal[1], 0.625))[2]
        signed = sum(x.dz_mm for x in history)
        reference_z = history[0].start_mm + signed
        lost = 1000 * v.tcp[2] - reference_z
        margin = reference_z + delta + retract - 1000 * v.tcp[2]
        estimate = dict(
            wrist=wrist,
            bottom=bottom,
            retreat=retract,
            old_increment=-history[-1].dz_mm,
            accumulated=-signed,
            accumulated_loss=lost,
            projected=margin,
            lower=margin - 20,
            upper=margin + 5,
        )
    default = "MOVE" if packet[0] else "NATIVE_RELEASE"
    values = {arm: default for arm in ARMS if arm in live}
    if default == "MOVE" and ready:
        if "C1" in values and count >= 5:
            values["C1"] = "RELEASE"
        if delta < 0 and trusted and v.pads and v.support == 4 and abs(residual) <= 15 and xy <= 15:
            response = "RELEASE" if xy <= 9 and memory.stable >= 6 else "WAIT"
            if "C2" in values and progress <= 2:
                values["C2"] = response
            if (
                "C3" in values
                and estimate["bottom"] <= 5
                and estimate["lower"] < 0
                and (estimate["wrist"] + estimate["lower"] <= 20)
            ):
                values["C3"] = response
    data = dict(
        tick=v.tick,
        source=v.source,
        sub_iters=count,
        ready=ready,
        activity=steps,
        now=now,
        estimate=estimate,
        packet=packet,
        default=default,
    )
    return values, data


class Writer:
    """Reconstruct R1 on the actual availability clock, separately from proposal time."""

    def __init__(self, feed, gate, saved, events):
        self.feed = feed
        self.gate = gate
        self.visible = gate["visibility_ns"]
        self.saved = saved
        self.ledger = {e["request"]: e for e in saved["ledger"]}
        self.events = {int(e["id"]): e for e in events if int(e["id"]) > 0}
        self.prior = None
        self.end = -1
        self.count = Counter()
        check(len(self.ledger) == len(gate["checks"]) == len(saved["ledger"]), "ledger coverage")
        check(
            len(self.events) == len(saved["sent"]) == sum(int(e["id"]) > 0 for e in events),
            "receiver event coverage",
        )
        check(
            len(self.visible) == len(feed)
            and all(x[52] <= t for x, t in zip(feed, self.visible, strict=True))
            and all(a < b for a, b in itertools.pairwise(self.visible)),
            "feedback publication",
        )
        check(self.visible == [x["visible_ns"] for x in saved["vision"]], "vision availability")
        check(
            gate["scheduler"] == "R1"
            and gate["async_rt"]
            and not gate["fences"]
            and not saved["revocation"],
            "unexpected transaction path",
        )

    def vote(self, packet, tick, decision_ns):
        op, cid, epoch = map(int, packet[:3])
        key = str(cid)
        g = self.gate["checks"][key]
        e = self.ledger[cid]
        check(cid == 1001 + sum(self.count.values()), "request sequence")
        k = bisect.bisect_right(self.visible, g["gate_ns"]) - 1
        r = self.feed[k]
        check(
            self.end
            < decision_ns
            <= e["pending_ns"]
            <= g["permit_ns"]
            <= g["wait_start_ns"]
            <= g["wait_end_ns"]
            <= g["gate_ns"]
            <= e["terminal_ns"]
            and g["wait_end_ns"] - g["wait_start_ns"] >= self.gate["delay_ms"] * 1_000_000,
            "writer timeline",
        )
        self.end = e["terminal_ns"]
        check(
            k == g["latest_tick"] >= tick == g["proposal_tick"] == e["tick"]
            and g["arrival_ns"] == r[52]
            and g["visible_ns"] == self.visible[k]
            and epoch == r[5] == e["epoch"] == g["current_epoch"]
            and op == g["op"]
            and sha(PACKET.pack(*packet)) == g["packet_sha256"]
            and g["owner"]
            == g["active_owner"]
            == g["host_owner"]
            == self.gate["initial_owner"]
            == e["owner"]
            and g["session_id"] == self.gate["session_id"] == e["session"]
            and g["task_id"] == self.gate["task_id"]
            and g["cid"] == cid
            and g["stage"] == "writer"
            and g["epoch"] == epoch
            and e["digest"] == sha(json.dumps(list(packet), allow_nan=False).encode())
            and g["authorized"]
            and g["locked"]
            and not r[29]
            and r[4] == 2,
            "writer identity",
        )
        if self.prior and self.prior[0] != epoch:
            self.prior = None
        seen = None
        if self.prior:
            _, last, latest, sent_ns = self.prior
            seen = next(
                (
                    i
                    for i in range(latest + 1, k + 1)
                    if self.feed[i][6] == last
                    and self.feed[i][5] == epoch
                    and self.feed[i][52] >= sent_ns
                ),
                None,
            )
        check(
            g["prior_id"] == (self.prior[1] if self.prior else None)
            and g["seen_tick"] == seen
            and g["prior_seen"] == ((seen is not None) if self.prior else None),
            "writer prior",
        )
        check(
            op == 2
            or (
                k < 4200
                and 0 <= r[1] - r[2] <= 0.025
                and 0 <= g["gate_ns"] - r[52] <= 100_000_000
                and (op == 5 or standing(r))
            ),
            "unsupported admission failure",
        )
        check(op != 1 or r[7] or not self.prior or seen is not None, "unobserved previous ID")
        busy = op == 1 and r[7]
        disposition = "withdrawn" if busy else "sent"
        check(
            e["state"] == g["state"] == disposition
            and g["r1"] == g["reason"] == ("arm_busy" if busy else "allow"),
            "R1 mismatch",
        )
        self.count[disposition] += 1
        if busy:
            check(
                key not in self.saved["sent"]
                and cid not in self.events
                and self.saved["withdrawn"][key]["reason"] == "arm_busy",
                "veto dispatch",
            )
            return None
        sent = self.saved["sent"][key]
        event = self.events[cid]
        check(
            g["gate_ns"] <= sent["send_ns"] <= sent["end_ns"] <= self.end
            and sent["latest_tick"] == k
            and int(event["mono_ns"]) >= sent["send_ns"]
            and int(event["epoch"]) == epoch + (op == 2)
            and event["event"] == e["op"] == {1: "submit", 2: "cancel", 3: "grip", 5: "walk"}[op],
            "receiver counterpart",
        )
        if op in (1, 5):
            check(
                all(
                    math.isclose(float(event[name]), value, rel_tol=1e-10, abs_tol=1e-12)
                    for name, value in zip(("dx", "dy", "dz", "dur"), packet[3:7], strict=True)
                ),
                "receiver displacement",
            )
        elif op == 3:
            check(float(event["grip"]) == packet[7], "receiver aperture")
        if op == 1:
            self.prior = epoch, cid, k, sent["send_ns"]
        return sent


@dataclass
class History:
    """Track only accepted evidence visible on the prefix leading to this decision."""

    scope: tuple | None = None
    published: int = -1
    stable: int = 0
    pending: tuple | None = None
    confirmed: tuple = ()
    last_source: int = -1

    def observe(self, v, version, attempt, row):
        scope = v.epoch, version, attempt
        if self.scope != scope:
            self.scope = scope
            self.stable = 0
            self.pending = None
            self.confirmed = ()
        if v.fresh:
            self.published = v.tick
        if v.fresh and v.support == 4 and math.hypot(*v.velocity) < 0.025:
            self.stable = self.stable + 1 if self.last_source == v.source - 1 else 1
        else:
            self.stable = 0
        self.last_source = v.source
        if self.pending:
            cid, tick, start, dz, cut, ns = self.pending
            if v.active == cid and v.tick > cut >= tick and row[52] >= ns and row[3] >= ns:
                self.confirmed += (Down(cid, tick, start, dz, v.tick, cut),)
                self.pending = None
        return (v.tick, v.source, self.published, self.stable)

    def issued(self, v, packet, written):
        check(self.pending is None, "unbound predecessor")
        self.pending = (
            int(packet[1]),
            v.tick,
            1000 * v.tcp[2],
            1000 * packet[5],
            written["latest_tick"],
            written["send_ns"],
        )


def replay(cell, read):
    run = cell["run_id"]

    def load(name):
        return read(f"{run}/{name}")

    feed = list(FEED.iter_unpack(load("feed.bin")))
    gate = json.loads(load("gate_evidence.json"))
    saved = json.loads(load("record.json"))
    decisions = csv_rows(load("decisions.csv"))
    packets = PACKET.iter_unpack(load("policy.bin"))
    events = csv_rows(load("events.csv"))
    inputs = json.loads(load("inputs.json"))
    policy = saved["binding"]["policy"]
    check(
        inputs["cell"] == cell
        and gate["task_id"] == run == policy["task_id"]
        and gate["session_id"] == saved["binding"]["session_id"]
        and gate["delay_ms"] == cell["delay_ms"]
        and policy["common_sha256"] == COMMON
        and policy["policy_sha256"] == H1
        and policy["kind"] == "H1"
        and policy["skill"] == "G1"
        and policy["max_recoveries"] == 3
        and policy["selector"] is None,
        "H1 binding",
    )
    writer = Writer(feed, gate, saved, events)
    selected = gate["observed"]
    protected = bool(feed[-1][29])
    check(len(selected) == len(decisions) + protected, "selection count")
    if protected:
        check(
            selected[-1][:2] == [feed[-1][0], feed[-1][52]]
            and feed[-1][0] == feed[-2][0]
            and feed[-1][52] > feed[-2][52],
            "distinct protection packet",
        )
    template = cell["template"]
    state = Baseline(target(template, 0)[0])
    memory = History()
    live = set(ARMS)
    witnesses = []
    prefix_hash = hashlib.sha256()
    snapshots = {}
    last_h1 = None
    history = []
    movement = []
    changes = []
    attempt = total_h1 = drop_count = 0
    last_write = None
    prior_decision = -1
    projections = project(feed, cell["vision_seed"], saved["vision"])
    rows = zip(decisions, selected[: len(decisions)], packets, saved["proposals"], strict=True)
    for decision, observed, original, archived in rows:
        t, arrival, observed_ns = observed
        decision_ns = int(decision["decision_ns"])
        check(
            t == int(decision["tick"]) == archived["tick"]
            and arrival == int(decision["arrival_ns"]) == feed[t][52]
            and bisect.bisect_right(writer.visible, observed_ns) == t + 1
            and max(writer.end, prior_decision) < observed_ns <= decision_ns,
            "selection schedule",
        )
        prior_decision = decision_ns
        for v in projections:
            goal, version = target(template, v.tick)
            drop_count += int(v.dropped)
            prefix_hash.update(bytes.fromhex(saved["vision"][v.tick]["row_sha256"]))
            history.append(memory.observe(v, version, attempt, feed[v.tick]))
            if v.tick == t:
                break
        else:
            raise ValueError("decision without a fresh schedule entry")
        staged = copy(state)
        packet = staged.step(v, goal)
        check(
            PACKET.pack(*packet) == PACKET.pack(*original) == PACKET.pack(*archived["packet"])
            and staged.phase == archived["phase"] == decision["phase"],
            f"H1 action order {cell['order']} tick {t}",
        )
        check(archived["source_tick"] == v.source, "proposal camera")
        if t < 4200:
            total_h1 += 1
            last_h1 = t
            p = archived["proposal"]
            check(
                p["tick"] == t
                and p["epoch"] == v.epoch
                and p["phase"] == staged.phase
                and tuple(p["goal_xy"]) == goal
                and p["goal_version"] == version
                and tuple(p["packet"]) == packet
                and p["cid"] == (packet[1] or None),
                "proposal metadata",
            )
        else:
            check(archived["proposal"] is None and not packet[0], "late active proposal")
        if staged.phase != state.phase:
            changes.append((t, staged.phase))
            if staged.phase == PLACE:
                attempt += 1
        evaluated = None
        if state.phase == PLACE and (packet[0] == 1 or staged.phase == "RELEASE"):
            choices, details = proposals(v, goal, memory, state, packet, live)
            evaluated = dict(
                attempt=attempt,
                cid=int(packet[1]),
                epoch=v.epoch,
                goal_version=version,
                last_common_write=last_write,
                choices=choices,
                **details,
            )
            movement.append(evaluated)
            for arm, action in choices.items():
                if action != details["default"]:
                    check(packet[0] == 1, "cannot displace native release")
                    witnesses.append(
                        dict(arm=arm, action=action, attempt=attempt, cid=staged.cid, tick=t)
                    )
                    snapshots[arm] = dict(
                        through=t,
                        matched=total_h1 - 1,
                        examined=total_h1,
                        sent=writer.count["sent"],
                        withdrawals=writer.count["withdrawn"],
                        last_common_packet=last_write,
                        visible_sha256=prefix_hash.hexdigest(),
                    )
                    live.remove(arm)
        if t < 4200:
            prefix_hash.update(canonical(archived))
        if packet[0]:
            written = writer.vote(packet, t, decision_ns)
            outcome = "sent" if written else "withdrawn"
            check(
                archived["state"] == outcome
                and archived["reason"] == (None if written else "arm_busy"),
                "disposition",
            )
            if evaluated is not None:
                evaluated.update(
                    original_disposition=outcome,
                    original_write_tick=written["latest_tick"] if written else None,
                )
            if written:
                prefix_hash.update(canonical(written))
                last_write = staged.cid
                if evaluated and packet[5] < 0:
                    memory.issued(v, packet, written)
                state = staged
            else:
                check(state.phase == staged.phase and packet[0] == 1, "unexpected rollback")
                state.cid = staged.cid
        else:
            check(archived["state"] == "idle", "missing writer")
            state = staged
    check(next(projections, None) is None, "unexamined FEED")
    check(list(map(tuple, saved["policy"]["trace"][1:])) == changes, "H1 phase chronology")
    check(saved["clock_hash"] == fingerprint(history), "J1 stable clock")
    check(
        sum(writer.count.values()) == len(writer.ledger)
        and writer.count["withdrawn"] == len(saved["withdrawn"]),
        "transaction coverage",
    )
    for arm in sorted(live):
        snapshots[arm] = dict(
            through=last_h1,
            matched=total_h1,
            examined=total_h1,
            sent=writer.count["sent"],
            withdrawals=writer.count["withdrawn"],
            last_common_packet=last_write,
            visible_sha256=prefix_hash.hexdigest(),
        )
    terminal = completion(cell, feed, gate, events, saved, load, movement)
    pairs = {}
    for control in ARMS[:3]:
        first = next(
            (
                m
                for m in movement
                if control in m["choices"]
                and "C3" in m["choices"]
                and m["choices"]["C3"] != m["choices"][control]
            ),
            None,
        )
        if first:
            pairs[control] = dict(
                tick=first["tick"],
                original_cid=first["cid"],
                c3=first["choices"]["C3"],
                control=first["choices"][control],
            )
        else:
            pairs[control] = None
    return dict(
        order=cell["order"],
        block=cell["block_id"],
        selected=len(decisions),
        c3_vs_control_on_common_prefix=pairs,
        boundary=snapshots,
        terminal=terminal,
        h1=total_h1,
        final_selected_tick=int(decisions[-1]["tick"]),
        public_frames=len(history),
        camera_drops=drop_count,
        protected_extra=int(protected),
        clock_sha256=fingerprint(history),
        phase_changes_sha256=fingerprint(changes),
        sent=writer.count["sent"],
        withdrawn=writer.count["withdrawn"],
        placements=attempt,
        first=witnesses,
        unchanged=sorted(live),
        moves=movement,
    )


def audit(j1, repo):
    permit = json.loads(pinned(repo / "reports/audit_r37/CONDITIONAL.json", PERMIT))
    pinned(repo / "reports/r37/CANDIDATES.md", CANDIDATES)
    pinned(repo / "research/r34/scenes/scene_two_station.xml", SCENE)
    pinned(repo / "research/r34/policies34.py", H1)
    pinned(repo / "research/r34/common34.py", COMMON)
    source = csv_rows(pinned(repo / "reports/r36_joint/results/evidence/raw_index.csv", INDEX))
    index = {r["path"]: r["sha256"] for r in source}
    check(len(source) == len(index) == 1362, "J1 index")
    used = {}

    def read(relative):
        data = pinned(j1 / relative, index[relative])
        used[relative] = index[relative]
        return data

    seal = json.loads(read("batch-seal.json"))
    check(
        permit["r36_seal_sha256"] == index["batch-seal.json"]
        and seal["assigned.json"] == index["assigned.json"],
        "batch seal",
    )
    assigned = json.loads(read("assigned.json"))
    design = matrix(repo, permit, assigned)
    actual = [x for x in assigned if f"{x['run_id']}/feed.bin" in index]
    check([x["order"] for x in actual] == list(range(1, 23)), "launched J1 prefix")
    historical = [x for x in actual if x["arm"] == "01"]
    check(
        len(historical) == 5
        and all((x["scheduler"], x["policy"]) == ("R1", "H1") for x in historical),
        "01 identity",
    )
    estimates = [replay(x, read) for x in historical]
    totals = {
        field: sum(run[field] for run in estimates)
        for field in (
            "public_frames",
            "camera_drops",
            "selected",
            "h1",
            "placements",
            "sent",
            "withdrawn",
            "protected_extra",
        )
    }
    totals["candidate_moves"] = sum(
        m["default"] == "MOVE" for run in estimates for m in run["moves"]
    )
    totals["original_move_drives"] = sum(
        run["terminal"]["original_placement_drives"]["confirmed"] for run in estimates
    )
    return dict(
        schema="rua.r37.j1_prefix_review.v1",
        totals=totals,
        permit_sha256=PERMIT,
        definitions_sha256=CANDIDATES,
        raw_index_sha256=INDEX,
        batch_seal_sha256=index["batch-seal.json"],
        raw_inputs=len(used),
        raw_subset_sha256=fingerprint(used),
        matrix=design,
        counterfactual_boundary="Stop each alternate arm at its first changed proposal. "
        "Dispositions refer only to the original recorded H1 proposal.",
        runs=estimates,
    )


def inspect_surface(repo):
    """Static source inventory for the reviewed projection. No module imports.

    Literal subscript coverage is an aid to manual review. It cannot establish
    semantic non-interference by itself. Record source digests for the reader.
    """
    names = (
        "research/r37/choice.py",
        "research/r37/provider.py",
        "research/r37/prefix.py",
        "research/r36b/vision.py",
        "research/r36b/policy.py",
        "research/r36b/g1/port.py",
        "research/r36b/g1/interface.py",
        "research/r36b/g1/provider.py",
        "research/r36b/runtime.py",
        "src/rua/harness/mobile.py",
        "src/rua/backends/admission.py",
    )
    hashes = {k: sha((repo / k).read_bytes()) for k in names}
    choice, provider = (ast.parse((repo / name).read_bytes()) for name in names[:2])
    imported = set()
    for n in ast.walk(choice):
        if isinstance(n, ast.Import):
            imported.update(x.name for x in n.names)
        if isinstance(n, ast.ImportFrom):
            imported.add(n.module)
    check(imported == {"math", "dataclasses"}, "changed pure selector imports")
    forbidden = {
        "task_id",
        "run_id",
        "vision_seed",
        "template",
        "block_id",
        "states",
        "disturbances",
        "open",
        "eval",
        "exec",
        "__import__",
        "raw",
        "score",
        "future",
        "script",
    }
    for module in (choice, provider):
        symbols = {n.id for n in ast.walk(module) if isinstance(n, ast.Name)}
        symbols.update(n.attr for n in ast.walk(module) if isinstance(n, ast.Attribute))
        check(not (symbols & forbidden), "unexpected selector dependency")

    def reads(fn):
        cols = set()
        for n in ast.walk(fn):
            if not isinstance(n, ast.Subscript):
                continue
            key = n.value
            if not (
                (isinstance(key, ast.Name) and key.id in ("r", "row"))
                or (isinstance(key, ast.Attribute) and key.attr == "row")
            ):
                continue
            if isinstance(n.slice, ast.Slice):
                cols.update(range(ast.literal_eval(n.slice.lower), ast.literal_eval(n.slice.upper)))
            else:
                cols.add(ast.literal_eval(n.slice))
        return sorted(cols)

    seen = {
        n.name: reads(n) for n in ast.walk(provider) if isinstance(n, ast.FunctionDef) and reads(n)
    }
    check(
        seen
        == {
            "ingest": [1, 2, 3, 4, 5, 6],
            "sent": [10],
            "_choose": [*range(15), 29, 30, 31, 32, 36, 37, 42, 46, 48, 49, 50, 51],
        },
        "literal input drift",
    )
    return dict(
        literal_provider_indices=seen,
        suppressed_before_choice=[3, 46],
        derived_pad_support=[36, 37],
        noisy_delayed=[30, 31, 32, 33, 34, 35, 48, 49, 50, 51],
        stance_helper=[28, 38, 41, 43, 45],
        sources_sha256=hashes,
    )


def original_drives(load, events, feed, markers, movement):
    """Post-hoc only. Bind sent C0 placements to original logged receiver and drive rows.

    Verify the six recorded arm efforts using the float targets and frozen PD
    parameters. These records describe one observed trajectory, never a prediction.
    """
    states = np.frombuffer(load("states.bin"), dtype="<f8").reshape(-1, 64)
    drives = np.frombuffer(load("ticks.bin"), dtype="<f8").reshape(-1, 24)
    index = {int(e["id"]): e for e in events if e["event"] == "submit"}
    intents = {int(x["step"]) for x in markers if x["event"] == "intent"}
    peak = 0.0
    count = 0
    for m in movement:
        cid = m["cid"]
        if not cid or m["original_disposition"] != "sent":
            continue
        e = index[cid]
        k = int(e["step"])
        j = (2 * k + 4) // 5
        x = states[k]
        drive = drives[j]
        check(
            k in intents
            and x[0] == k == drive[0]
            and x[2] == 2
            and x[3] == drive[2]
            and drive[3] > 0
            and drive[6] == 51
            and drive[5] == drive[7] == x[1]
            and abs(drive[8] - x[1] - float(e["dur"])) < 1e-8,
            "arm timing",
        )
        positions, velocities = drive[12:24].astype(np.float32).astype(np.float64).reshape(2, 6)
        effort = (positions - x[27:33]) * [40, 70, 70, 25, 25, 25] + (velocities - x[33:39]) * [
            3,
            15,
            15,
            2,
            2,
            2,
        ]
        limit = np.array([27, 27, 27, 7, 7, 7])
        err = float(np.max(np.abs(np.clip(effort, -limit, limit) - x[39:45])))
        check(err < 1e-8, "effort mismatch")
        peak = max(err, peak)
        count += 1
        rx = int(e["tick"])
        active = next(
            int(r[0]) for r in feed[rx + 1 :] if not r[29] and r[6] == cid and r[5] == m["epoch"]
        )
        check(active > rx >= m["original_write_tick"] >= m["tick"], "activation order")
        m["original_effect"] = dict(receive_tick=rx, drive_step=k, active_tick=active)
    return dict(
        confirmed=count,
        max_abs_effort_residual_Nm=peak,
        state_rows=len(states),
        drive_rows=len(drives),
    )


def completion(cell, feed, gate, events, saved, load, movement):
    """Offline receiver-side check after all choices. Never repair the old record."""
    meta = saved["binding"]
    origin = cell["origin_step"]
    online = saved["online"]
    check(
        meta["origin_step"] == origin
        and meta["session_id"] == gate["session_id"]
        and meta["task_id"] == gate["task_id"] == online["task_id"]
        and online["effect_verified"] is None
        and "terminal" not in saved,
        "legacy binding",
    )
    markers = csv_rows(load("markers.csv"))
    check(markers[-1]["event"] == "simulation_end" and markers[-1]["step"] == "END", "marker EOF")
    check([int(x["step"]) for x in markers if x["event"] == "origin"] == [origin], "origin")
    alarms = [e for e in events if e["event"].startswith("safety_stop:")]
    marks = [e for e in markers if e["event"].startswith("SAFETY_STOP:")]
    check(
        max(
            gate["observed"][-1][-1],
            gate["visibility_ns"][-1],
            max(e["terminal_ns"] for e in saved["ledger"]),
        )
        <= saved["export_ns"],
        "event after export",
    )
    check(
        all(a[3] < b[3] and a[52] < b[52] and a[1] < b[1] for a, b in itertools.pairwise(feed)),
        "noncausal tape",
    )
    # The frozen plant sends a regular FEED before draining commands at the same tick.
    # Neither GRIP nor RELEASE overwrites active_cmd_id.
    active = 0
    epoch = 1
    commands = [e for e in events if int(e["id"]) > 0]
    i = 0
    for t, r in enumerate(feed):
        if r[29]:
            break
        check(
            r[6] == active and r[5] == epoch and abs(r[1] * 500 - origin - 5 * t) < 1e-6,
            "native active ID or tick",
        )
        while i < len(commands) and int(commands[i]["tick"]) == t:
            e = commands[i]
            check(int(e["step"]) == origin + 5 * t and r[3] <= int(e["mono_ns"]), "command phase")
            if e["event"] in ("cancel", "release"):
                epoch += 1
            if e["event"] in ("submit", "cancel", "walk"):
                active = int(e["id"])
            check(int(e["epoch"]) == epoch, "receiver epoch")
            i += 1
    check(i == len(commands), "trailing command")
    placement_drives = original_drives(load, events, feed, markers, movement)
    if not feed[-1][29]:
        check(
            not alarms
            and not marks
            and len(feed) == 4260
            and placement_drives["state_rows"] == origin + 4260 * 5
            and placement_drives["drive_rows"] == int(markers[-1]["cycle"])
            and gate["terminal_cause"] == "EOFError"
            and gate["visibility_ns"][-1] <= gate["terminal_ns"] <= saved["export_ns"]
            and online["status"] == "unknown"
            and online["reason"] == "eof_pending_evidence",
            "unexpected EOF",
        )
        return dict(kind="normal_eof", original_placement_drives=placement_drives)
    check(
        len(alarms) == len(marks) == 1 and alarms[0] == events[-1] and marks[0] == markers[-2],
        "missing or duplicate alarm",
    )
    a, m = alarms[0], marks[0]
    alarm_ns = int(a["mono_ns"])
    r = feed[-1]
    check(
        gate["observed"][-1][:2] == [r[0], r[52]] and gate["observed"][-2][1] == feed[-2][52],
        "alarm selection",
    )
    step = int(a["step"])
    cause = a["event"].split(":", 1)[1]
    drives = (step * 2 + 4) // 5
    check(
        m["event"] == "SAFETY_STOP:" + cause
        and m["cycle"] == markers[-1]["cycle"]
        and int(m["cycle"]) == drives
        and step == int(m["step"]) == round(r[1] * 500)
        and abs(float(a["sim_time"]) - r[1]) < 1e-8
        and r[1] == r[2]
        and placement_drives["state_rows"] == step
        and placement_drives["drive_rows"] == drives
        and r[0] == int(a["tick"]) == (step - origin) // 5
        and r[5] == int(a["epoch"]) == epoch
        and r[6] == active
        and int(a["id"]) == 0
        and r[29] == 1,
        "alarm and final state",
    )
    check(
        max(s["end_ns"] for s in saved["sent"].values()) < alarm_ns
        and all(int(e["mono_ns"]) < alarm_ns and int(e["step"]) < step for e in commands)
        and alarm_ns <= r[3] <= r[52] <= gate["visibility_ns"][-1] <= gate["observed"][-1][-1]
        and online["status"] == "safety"
        and online["reason"] == "plant_stop"
        and online["claim_tick"] is None,
        "safety clock or claim",
    )
    bound = gate["terminal_ns"] is not None and saved["export_ns"] >= gate["terminal_ns"]
    check(not bound and gate["terminal_cause"] is None, "expected historical unbound termination")
    return dict(
        kind="historical_alarm",
        original_placement_drives=placement_drives,
        cause=cause,
        step=step,
        relative_step=step - origin,
        tick=int(r[0]),
        epoch=epoch,
        active_id=active,
        normal_ticks=len(feed) - 1,
        last_state_step=step - 1,
        legacy_termination_bound=bound,
        physics_rows=step,
        drive_rows=drives,
        writes_after_alarm=0,
        alternative_outcome=None,
    )


RULES = {"original": "C0", "limit": "C1", "stall": "C2", "budget": "C3"}


def compare(repo, runs):
    """Read the authors' frozen screen only after finishing the independent run.

    Match the public observations numerically, the effective packets byte for byte,
    and the complete ordered common prefix including every writer disposition.
    """
    location = repo / "reports/r37/screen"
    raw = (location / "witnesses.json").read_bytes()
    table = (location / "first.csv").read_bytes()

    def selected(rows):
        result = {}
        for item in rows:
            if item["arm"] == "01" and item["rule"] in RULES:
                key = (int(item["order"]), RULES[item["rule"]])
                check(key not in result, "duplicate frozen prefix")
                result[key] = item
        return result

    originals = selected(json.loads(raw))
    first = selected(csv_rows(table))
    check(
        set(originals) == set(first) == {(run["order"], arm) for run in runs for arm in ARMS},
        "missing 01 comparison",
    )
    differences = observations = 0
    residuals = []

    def measured(a, b):
        if type(a) is float:
            check(type(b) in (int, float) and abs(a - b) <= 1e-9, "numeric witness")
            residuals.append(abs(a - b))
        else:
            check(type(a) is type(b) and a == b, "categorical witness")

    for run in runs:
        for arm in ARMS:
            key = run["order"], arm
            item, row = originals[key], first[key]
            check(
                fingerprint(item) == row["hash"]
                and row["score_alternative"] == "NA"
                and item["block"] == row["block"] == run["block"],
                "screen record",
            )
            for name, value in run["boundary"][arm].items():
                check(item[name] == value, "common prefix " + name)
                field = "last_id" if name == "last_common_packet" else name
                if field in row:
                    check(str(value) == row[field], "compact boundary")
            comparable = [m for m in run["moves"] if arm in m["choices"]]
            for m, w in zip(comparable, item["witnesses"], strict=True):
                observations += 1
                action = m["choices"][arm]
                actual_action = "KEEP" if action == m["default"] else action
                check(
                    m["tick"] == w["tick"]
                    and m["attempt"] == w["placement"]
                    and m["source"] == w["source"]
                    and m["epoch"] == w["epoch"]
                    and m["goal_version"] == w["goal"]
                    and m["sub_iters"] == w["iters"]
                    and m["ready"] == w["ready"]
                    and w["action"] == actual_action
                    and w["wait_count"] == 0
                    and w["wait_start"] is None
                    and w["default"] == ("RELEASE" if m["default"] == "NATIVE_RELEASE" else PLACE)
                    and PACKET.pack(*m["packet"]) == PACKET.pack(*w["candidate"]),
                    "D2 action",
                )
                check(
                    len(m["activity"]) == w["sent"]
                    and sum(a is not None for _, _, a in m["activity"]) == w["confirmed"]
                    and [(z["cid"], z["sent"], z["active"]) for z in w["activity"]]
                    == m["activity"],
                    "active ID clocks",
                )
                for field in ("now", "estimate"):
                    h, g = m[field], w[field]
                    if h is None:
                        check(g is None, "missing estimate")
                    else:
                        check(h.keys() == g.keys(), "projection fields")
                        for k, z in h.items():
                            measured(z, g[k])
            changed = [m for m in comparable if m["choices"][arm] != m["default"]]
            if not changed:
                check(
                    item["difference"] is None
                    and all(
                        row[k] == "NA"
                        for k in (
                            "first",
                            "orig",
                            "new",
                            "progress_mm",
                            "stable",
                            "xy_mm",
                            "low_mm",
                            "wrist_mm",
                            "bottom_mm",
                        )
                    ),
                    "spurious departure",
                )
                continue
            differences += 1
            check(len(changed) == 1 and changed[0] is comparable[-1], "continued alternative")
            m = changed[0]
            d = item["difference"]
            action = m["choices"][arm]
            tick = m["tick"]
            check(
                tick
                == d["tick"]
                == d["observed_only_through"]
                == int(row["first"])
                == item["through"]
                and m["cid"] == d["original_cid"] == int(row["orig"])
                and m["original_disposition"] == d["original_disposition"]
                and d["original_phase"] == PLACE
                and d["new_op"] == 0
                and d["new_phase"] == ("RELEASE" if action == "RELEASE" else PLACE)
                and action == d["choice"] == row["new"]
                and d["alternative_outcome"] is None,
                "invalid departure or outcome",
            )
            measured(1000 * m["packet"][5], d["original_dz_mm"])
            for column, quantity in (
                ("progress_mm", "progress"),
                ("xy_mm", "xy"),
                ("stable", "consecutive"),
                ("low_mm", "lower"),
                ("wrist_mm", "wrist"),
                ("bottom_mm", "bottom"),
            ):
                value = (m["now"] | m["estimate"])[quantity]
                measured(value, type(value)(row[column]))
    return dict(
        visible_input_review=inspect_surface(repo),
        arms=len(ARMS),
        prefixes=len(originals),
        opportunities=observations,
        differences=differences,
        measurements=len(residuals),
        maximum_absolute_error_mm=max(residuals),
        csv_sha256=sha(table),
        witnesses_sha256=sha(raw),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("j1", nargs="?", type=Path, default=os.environ.get("RAW"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument(
        "--compare", action="store_true", help="After calculating, verify frozen screen evidence."
    )
    parser.add_argument(
        "--details", action="store_true", help="Include every original H1 placement observation."
    )
    args = parser.parse_args()
    if args.j1 is None:
        parser.error("supply the sealed J1 directory or set RAW")
    report = audit(args.j1, args.repo)
    if args.compare:
        report["comparison"] = compare(args.repo, report["runs"])
    if not args.details:
        for run in report["runs"]:
            moves = run.pop("moves")
            run["observations_sha256"] = fingerprint(moves)
            run["original_candidates"] = sum(m["default"] == "MOVE" for m in moves)
            run["original_releases"] = len(moves) - run["original_candidates"]
            run["observations_at_first_difference"] = [
                m for m in moves if any(m["tick"] == d["tick"] for d in run["first"])
            ]
    print(json.dumps(report, allow_nan=False, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
