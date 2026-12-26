"""Offline J1 stress. Synthetic local observations and command transactions only.
No SDK, plant, grant or experimental outcome. Only the pinned selector runs as H2.
"""

import json
import math
from dataclasses import asdict

from research.r35b.b2.intake import load, require
from research.r36a.g1 import selector_h2_v2 as selector
from research.r36a.g1.contract_v2 import choice_view_from_dict
from research.r36b.allocation import ROOT, allocations
from research.r36b.g1 import probes
from research.r36b.g1.provider import Common
from rua.harness.mobile import MobileRequest
from rua.harness.receipts import Unresolved

from .lock import plugin

A = ROOT / "reports/r36a/g1"


def _selector():
    return plugin(next(c for c in allocations() if c["arm"] == "10" and c["template"] == "F1"))


def _start(
    h,
    kind,
    goal,
    t,
    epoch,
    *,
    phase="VERIFY_TERMINAL",
    enter=None,
    last=None,
    iters=0,
    attempts=0,
    cid=1010,
):
    model = Common(MobileRequest("stress", goal_xy=goal), kind, h2=h if kind == "H2" else None)
    m = model._model
    m._go(phase, t - 40 if enter is None else enter)
    m.last_cmd_tick = t - 50 if last is None else last
    m.sub_iters = iters
    m.recovery_attempts = attempts
    m.cid = cid
    model._last = (t - 1, 0.0, epoch)
    model._selected_at = t - 1
    return model


def _diagnose(model):
    c = model.choices[-1]
    arg = choice_view_from_dict(c["wire"])
    d = selector.diagnose_h2_full(arg)
    other, own = (
        (selector.select_h2_d3_only, selector.select_h2_d2_only)
        if d.phase == "DESCEND_PLACE"
        else (selector.select_h2_d2_only, selector.select_h2_d3_only)
    )
    require(
        c["action"] == d.action == own(arg) and other(arg) == "H1", "ablation or diagnostic drift"
    )
    return asdict(d)


# Only the prelaunch Kinematic columns. Git blob f756769fbe0ae5e618e9ad9ad004bbaa6008bc3d
# at 18a96c3b:reports/r35a/a2_cf/prelaunch_7state_table.csv; no scores or labels.
GEOMETRY = (
    (
        "A2C_01",
        2785,
        1,
        (0.425, 0.78),
        (0.01631245883331004, 0.7605623900321168, -0.025552116254886428),
        (0.4234636222334247, 0.9185734377658061, 0.5219208833641437),
    ),
    (
        "A2C_03",
        2666,
        0,
        (0.425, 0.86),
        (0.0007284746594862883, 0.8522616620415536, -0.01623207288882632),
        (0.4353035594676392, 0.9410182492068563, 0.5179208833641639),
    ),
    (
        "A2C_04",
        2668,
        0,
        (0.425, 0.86),
        (0.0005160502562571376, 0.8543796573836672, -0.015544246532899104),
        (0.4109616568726915, 0.9983903613540724, 0.5179328275975199),
    ),
    (
        "A2C_07",
        2839,
        1,
        (0.425, 0.8),
        (0.006064997503577592, 0.7950358693109718, -0.019510578091620514),
        (0.4634953497980009, 0.9786095251162423, 0.5179208833639921),
    ),
    (
        "A2C_13",
        2817,
        1,
        (0.425, 0.82),
        (0.013433470191831864, 0.8025871405255113, -0.017677966023567266),
        (0.40920580129631673, 0.9487531313245661, 0.5179356794395282),
    ),
    (
        "A2C_21",
        2878,
        1,
        (0.425, 0.86),
        (0.0110962389663465, 0.8535323214077226, -0.005457421897148941),
        (0.4286321226430509, 0.9205579492742333, 0.5179208833641353),
    ),
    (
        "A2C_22",
        2861,
        1,
        (0.425, 0.86),
        (0.008443717689949982, 0.8556694508314394, -0.01818366810003155),
        (0.42209738079957687, 1.1117106093820974, 0.5179208833605273),
    ),
)


def _budget(t, goal, base, obj, repeat):
    # Independent calculation in integer 100 Hz ticks; rotate world offsets with complex arithmetic.
    x, y, a = base
    dx = complex(obj[0] - x, obj[1] - y) * complex(math.cos(a), -math.sin(a))
    shrink = min(repeat, 5) * 0.004
    dock = complex(min(0.01, obj[0] - 0.415), obj[1])
    delta = complex(*goal) - dock
    arm_ok = (
        abs(a) <= 0.35
        and abs(dx.imag) <= 0.165 - shrink
        and 0.36 + shrink / 2 <= dx.real <= 0.46 - shrink / 2
    )
    base_ok = -0.250 <= dock.real <= 0.015 and 0.25 <= dock.imag <= 1.35
    n3 = abs(dock.imag - y) > 0.08 or x > 0.03
    second = abs(delta.imag) > 0.165 or not 0.36 <= delta.real <= 0.46
    extra = 10 * min(repeat, 6)
    costs = [1020 + extra, (1500 if n3 else 1120) + 250 * second + extra]
    left = 4200 - t
    allowed = [arm_ok and left >= costs[0], base_ok and left >= costs[1]]
    return dict(
        body_xy=[dx.real, dx.imag],
        dock=[dock.real, dock.imag],
        additional_age_ticks=repeat,
        three_waypoints=n3,
        second_walk=second,
        phys_ticks=costs,
        available=allowed,
        action="ARM" if allowed[0] else "BASE" if allowed[1] else "HOLD",
    )


def _pair(h, g, repeat, t=None):
    key, base_t, attempts, goal, base, obj = g
    if t is None:
        t = base_t
    raw = list(load(A / "inputs.json")["fixtures"][3]["frames"][0]["row"])
    raw[15:17] = base[:2]
    raw[42] = base[2]
    raw[30:33] = obj
    paths = {}
    for kind in ("H1", "H2"):
        model = _start(h, kind, goal, t, 2, attempts=attempts)
        for j in range(t - repeat - 1, t):
            probes.publish(model, raw, j, dropped=j > t - repeat)
        path = []
        for j in (t, t + 1):
            p = probes.step(model, raw, j, goal=goal, dropped=(j == t and repeat > 0))
            probes.commit(model, p)
            path.append(
                dict(
                    tick=j, phase=p.phase, packet=p.packet, attempts=model._model.recovery_attempts
                )
            )
            if p.cid:
                break
        require(path[-1]["packet"][0] != 0, "D3 no actual packet")
        paths[kind] = path
    diag = _diagnose(model)
    check = _budget(t, goal, base, obj, repeat)
    require(
        diag["action"] == check["action"]
        and diag["vision_repeat_age_ticks"] == repeat
        and diag["vision_total_age_ticks"] == 3 + repeat,
        "age or decision drift",
    )
    for a, i in zip(diag["d3_action_diags"][:2], range(2), strict=True):
        cost = check["phys_ticks"][i]
        require(
            a["eligible"] is check["available"][i]
            and a["claim_budget_role"] == "diagnostic_only"
            and a["action"] == ("ARM", "BASE")[i]
            and a["phys_budget_s"] == cost / 100
            and a["claim_budget_s"] == (cost + 215) / 100
            and a["phys_margin_s"] == (4200 - t - cost) / 100
            and a["claim_margin_s"] == (4200 - t - cost - 215) / 100,
            "budget drift",
        )
    expected = {"HOLD": 4, "ARM": 3, "BASE": 5}
    require(paths["H2"][-1]["packet"][0] == expected[diag["action"]], "reason-only D3 branch")
    x, y = [paths[k][-1] for k in ("H1", "H2")]
    changed = (x["packet"], x["tick"]) != (y["packet"], y["tick"])
    require(changed or paths["H1"] == paths["H2"], "no-intervention drift")
    return dict(state_id=key, diagnostic=diag, check=check, paths=paths, changed=changed)


def geometry(h):
    from research.r36b.policy import _sha

    # At a614740b:reports/r36a/g1/age_sweep.csv, blob 34f0074c931d151e926aa812c846b713df485923.
    # Compare after decisions only. Filter A2-CF v2_static_geometry_probe in file order.
    sweep = [_pair(h, g, r) for g in GEOMETRY for r in (0, 1, 2, 5)]
    projection = []
    for item in sweep:
        d = item["diagnostic"]
        projection.append(
            [
                item["state_id"],
                d["vision_repeat_age_ticks"],
                d["action"],
                *(
                    a[k]
                    for a in d["d3_action_diags"][:2]
                    for k in ("phys_budget_s", "phys_margin_s", "claim_margin_s")
                ),
            ]
        )
    sha = _sha(projection)
    require(
        sha == "c3e40dea8b574d69a9e0ff42bd48c1d470f431c258668935f4124ba73e8d1843",
        "A sweep disagreement",
    )
    boundary = [
        _pair(h, GEOMETRY[i], 0, t) for i, t in ((0, 2700), (0, 2701), (1, 3180), (1, 3181))
    ]
    require(
        [x["diagnostic"]["action"] for x in boundary] == ["BASE", "HOLD", "ARM", "HOLD"],
        "budget edge",
    )
    return dict(static=sweep, projection_sha256=sha, synthetic_boundary=boundary)


def busy(h, progress_mm=0.45, selected=True):
    paths = {}
    for kind in ("H1", "H2"):
        m, r, t = probes.setup(0, kind, plugin=h if kind == "H2" else None)
        start = list(r)
        trace = []
        cid = None
        for j in range(48):
            if j:
                r[6:8] = [cid if selected else 0, int(j <= 45)]
                r[10] = start[10] - min(j, 45) * progress_mm / 45000
            p = probes.step(m, r, t + j)
            if j == 0:
                require(p.packet[0] == 1 and p.packet[5] < 0, "descent packet")
                cid = p.cid
            elif j <= 45:
                require(not p.cid, "write while arm busy")
            probes.commit(m, p)
            trace.append(dict(tick=p.tick, phase=p.phase, packet=p.packet))
            if j > 45 and p.cid:
                break
        paths[kind] = trace
    require(paths["H1"][:46] == paths["H2"][:46], "pre-intervention divergence")
    d = _diagnose(m)
    lad = m.choices[-1]["wire"]["last_applied_descent"]
    require(
        lad["cmd_id"] == cid
        and lad["sent_tick"] == t
        and lad["start_ee_z_m"] == start[10]
        and lad["ack_tick"] is None
        and d["descent_progress_known"] is selected
        and not m.choices[-1]["drive_known"],
        "invented drive or stale start",
    )
    if selected:
        require(abs(d["descent_dz_mm"] - progress_mm) < 1e-9, "progress reconstruction")
    change = selected and progress_mm < 2
    require(
        paths["H1"][-1]["packet"][0] == 1
        and paths["H2"][-1]["packet"][0] == (3 if change else 1)
        and (paths["H2"] != paths["H1"]) == change,
        "wrong post-busy branch",
    )
    return dict(
        raw_start=start,
        progress_mm=progress_mm,
        active_id_visible=selected,
        paths=paths,
        diagnostic=d,
        descent=lad,
        first_drive_step=None,
        changed=change,
    )


def waiting(h, scenario):
    m, r, t = probes.setup(1, "H2", plugin=h)
    if scenario == "airborne":
        r[37] = 0
        m._model.sub_iters = 8
    elif scenario in ("skip", "fast"):
        r[33] = 0.040
    clocks = []
    for j in range(21):
        if scenario == "skip" and 0 < j < 18:
            continue
        p = probes.step(m, r, t + j, dropped=scenario == "stale")
        probes.commit(m, p)
        c = m.sources.history[-1]
        clocks.append([p.tick, c.source, c.published, c.streak, p.reason, p.packet])
        if p.cid:
            break
    d = _diagnose(m)
    budget = 8 if scenario == "stale" else 18
    require(
        d["tick"] == t + budget
        and d["action"] == "H1"
        and d["release_class"] == "inherited_h1_release"
        and all(x[4] == "H2_WAIT" and not x[5][0] for x in clocks[:-2])
        and p.packet[0] == 3
        and p.tick == t + budget + 1,
        "WAIT cap or release boundary",
    )
    return dict(rows=clocks, last_choice=d, opened_via="frozen H1 fallback")


def _rejected(call):
    try:
        call()
    except (ValueError, Unresolved) as exc:
        return str(exc)
    raise AssertionError("retired transaction accepted")


def stale(h):
    model, r, t = probes.setup(0, "H2", plugin=h)
    old = probes.step(model, r, t)
    model.withdraw(old, "arm_busy")
    require(model.descent is None, "withdrawn descent credited")
    r[5] = 2
    new = probes.step(model, r, t + 1)
    require(new.epoch == 2 and new.cid == old.cid + 1, "recycled withdrawn token")
    errors = dict(
        old_commit=_rejected(lambda: model.commit(old)),
        old_busy=_rejected(lambda: model.withdraw(old, "arm_busy")),
        late_send=_rejected(lambda: model.sent(old, {})),
        pending_observation=_rejected(lambda: probes.step(model, r, t + 2)),
    )
    probes.commit(model, new)
    errors["duplicate"] = _rejected(lambda: model.commit(new))
    require(
        model.descent.cid == new.cid and model.descent.epoch == 2, "foreign receipt mutated state"
    )
    blocked, raw, start = probes.setup(0, "H2", plugin=h)
    p = probes.step(blocked, raw, start)
    blocked.unresolved(p)
    errors["unknown"] = _rejected(lambda: probes.step(blocked, raw, start + 1))
    return dict(withdrawn=asdict(old), sent=asdict(new), rejections=errors)


def crossing(h):
    rows = []
    goal = (0.425, 1.18)
    f = list(load(A / "inputs.json")["fixtures"][0]["frames"][0]["row"])
    f[9] = f[31] = goal[1]
    for next_goal in ((0.425, 0.74), (0.425, 1.18)):
        raw = f.copy()
        m = _start(h, "H2", goal, 1058, 1, phase="DESCEND_PLACE", iters=4, cid=1004)
        for j in range(1049, 1058):
            probes.publish(m, raw, j)
        p = probes.step(m, raw, 1058, goal=goal)
        probes.commit(m, p)
        raw[6:8] = [p.cid, 1]
        q = probes.step(m, raw, 1059, goal=goal)
        probes.commit(m, q)
        require(m.descent.active_tick == 1059, "missing prior descent")
        switch = goal != next_goal
        final = probes.step(m, raw, 1060, goal=next_goal, version=2 if switch else 1)
        probes.commit(m, final)
        require(
            (m.descent is None) == switch
            and final.packet[0] == (2 if switch else 0)
            and tuple(m._model.active_slot_b_xy) == next_goal,
            "F4 crossover",
        )
        rows.append(
            dict(
                prior=[asdict(p), asdict(q)],
                changed_goal=switch,
                first_after=asdict(final),
                source=m.sources.history[-1].source,
                history=len(m.samples),
            )
        )
    require(rows[0]["prior"] == rows[1]["prior"] and rows[0]["history"] == 1, "leaked future")
    return rows


def drops(h, length):
    # A single repeat does not block another descent. The second repeat does.
    m, r, t = probes.setup(0, "H2", plugin=h)
    for j in range(length - 1):
        probes.publish(m, r, t + j, dropped=True)
    p = probes.step(m, r, t + length - 1, dropped=True)
    d = _diagnose(m)
    require(
        d["vision_repeat_age_ticks"] == length
        and d["vision_total_age_ticks"] == length + 3
        and d["action"] == ("H1" if length == 1 else "WAIT")
        and p.packet[0] == (1 if length == 1 else 0),
        "D2 repeated image drift",
    )
    return dict(diagnostic=d, proposal=asdict(p))


def guard(h, mode):
    raw = list(load(A / "inputs.json")["fixtures"][3]["frames"][0]["row"])
    attempts = 3 if mode == "attempts" else 0
    if mode == "contact":
        raw[36] = 3
    if mode == "floor":
        raw[37] = 2
    if mode == "unsupported":
        raw[37] = 0
    pair = {}
    for kind in ("H1", "H2"):
        m = _start(h, kind, probes.GOAL, 2740, 2, attempts=attempts)
        path = []
        for j in (2740, 2741):
            p = probes.step(m, raw, j)
            m.commit(p)
            path.append(
                dict(tick=j, phase=p.phase, packet=p.packet, attempts=m._model.recovery_attempts)
            )
            if p.cid:
                break
        pair[kind] = path
    d = _diagnose(m) if m.choices else None
    require(pair["H1"] == pair["H2"] and (not d or d["action"] == "H1"), "unsafe H2 override")
    return dict(paths=pair, last_choice=d)


def report():
    h = _selector()
    return dict(
        physical_starts=0,
        scope="local CPU inputs only; no causal rescue credit",
        selector=h.source_sha256,
        d2_drops=[drops(h, j) for j in (1, 2)],
        guard={k: guard(h, k) for k in ("floor", "contact", "attempts", "unsupported")},
        d3=geometry(h),
        d2_busy=[busy(h), busy(h, 3), busy(h, selected=False)],
        d2_signed=[busy(h, -3), busy(h, 2)],
        d2_wait={c: waiting(h, c) for c in ("airborne", "fast", "skip", "stale")},
        retired=stale(h),
        goal_update=crossing(h),
    )


if __name__ == "__main__":
    print(json.dumps(report(), sort_keys=True, allow_nan=False))
