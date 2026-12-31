"""Pure, synthetic branch probes. Never used by the writer or by a physical launcher."""

import json
from copy import deepcopy
from dataclasses import asdict
from types import SimpleNamespace

from research.r35b.b2.intake import load, require
from rua.harness.mobile import MobileRequest, decision_step

from .. import exchange
from ..policy import H2Plugin, borderline_frames
from .provider import Common, sha

GOAL = (0.425, 0.9)


def inherit(view):
    return "H1"


def probe_plugin(select=inherit):
    return H2Plugin(select, sha(__file__), 18, True)


def setup(i, kind, *, plugin=None, goal=GOAL):
    """Only recreate the old geometry/FSM as an offline state, never an expected choice."""
    old = load(exchange.DIR / "A36.json")["fixtures"][i]
    data = old["obs"]
    prior = old["session_init"]
    t = data["tick"]
    model = Common(MobileRequest("probe", goal_xy=goal), kind, h2=plugin)
    ctrl = model._model
    ctrl._go(prior["initial_phase"], prior["initial_phase_enter_tick"])
    ctrl.last_cmd_tick = prior["initial_last_cmd_tick"]
    ctrl.sub_iters = prior["initial_sub_iters"]
    ctrl.cid = old["prior"]["last_proposal_id"]
    model._last = (t - 10, 0.0, 1)
    model._selected_at = t - 10
    raw = list(borderline_frames()[0])
    raw[5] = 1
    raw[8:11] = data["ee_xyz_m"]
    raw[15:18] = data["base_xyz_m"]
    raw[30:38] = [
        *data["obj_xyz_m"],
        *data["obj_vel_ms"],
        data["pad_contacts"],
        data["obj_support"],
    ]
    raw[42] = data["base_yaw_rad"]
    raw[45] = data["loco_settled_steps"]
    for j in range(t - 9, t):
        publish(model, raw, j)
    return model, raw, t


def publish(model, raw, t, *, dropped=False, version=1):
    row = list(raw)
    row[0] = t
    row[1] = row[2] = (5750 + 5 * t) * 0.002
    row[3] = 1_000_000_000 + 10_000_000 * t
    history = model.sources.history
    source = history[-1].source if dropped else max(0, t - 3)
    frame = SimpleNamespace(
        row=tuple(row),
        source_tick=source,
        tick=t,
        arrival_ns=int(row[3]),
        vision_age_ms=10.0 * (t - source),
        dropped=dropped,
        missing=False,
        gap=t - history[-1].tick - 1 if history else 0,
        protected=False,
    )
    model.ingest(frame, version)
    return frame


def step(model, raw, t, *, dropped=False, goal=GOAL, version=1):
    v = publish(model, raw, t, dropped=dropped, version=version)
    return model.propose(
        v.row,
        goal_xy=goal,
        goal_version=version,
        vision_tick=v.source_tick,
        vision_age_ms=v.vision_age_ms,
    )


def commit(model, p):
    model.commit(p)
    if p.cid:
        ns = model.current.arrival_ns
        model.sent(p, dict(send_ns=ns + 1, end_ns=ns + 2, latest_tick=p.tick))


def state(m):
    return dict(
        phase=m.phase,
        cid=m.cid,
        attempts=m.recovery_attempts,
        sub_iters=m.sub_iters,
        phase_enter=m.phase_enter_tick,
        last_cmd=m.last_cmd_tick,
        sent=m.phase_cmd_sent,
        goal=list(m.active_slot_b_xy),
        walk=m.walk_wp_idx,
    )


def branch(i, kind):
    model, raw, start = setup(i, kind, plugin=probe_plugin() if kind == "H2" else None)
    reference = deepcopy(model._model)
    steps = []
    for t in range(start, start + 90):
        p = step(model, raw, t)
        before = state(reference)
        reference, pkt = decision_step(reference, model.current.row)
        commit(model, p)
        require(
            reference
            and state(reference) == state(model._model)
            and tuple(pkt) == p.packet
            and p.epoch == 1
            and p.goal_version == 1
            and (int(pkt[1]) if pkt[0] else None) == p.cid
            and p.phase == reference.phase,
            "baseline drift",
        )
        steps.append(
            dict(
                tick=t,
                before=before,
                after=state(reference),
                packet=p.packet,
                epoch=p.epoch,
                target=p.goal_version,
            )
        )
        if pkt[0] or reference.phase in ("DONE", "ABORTED"):
            return steps
    raise ValueError("no bounded action")


def proof():
    old = exchange.run()
    cases = {}
    for i in range(5):
        b, h, v = [branch(i, k) for k in ("B1", "H1", "H2")]
        require(h == v, "H1 fallback drift")
        cases[f"FX0{i + 1}"] = dict(B1=b, H1=h, H2_inherit_equal=True)
    model, raw, t = setup(0, "H2", plugin=probe_plugin())
    p = step(model, raw, t)
    commit(model, p)
    raw[6:8] = [p.cid, 1.0]
    for j in range(1, 46):
        raw[10] -= 0.00001
        q = step(model, raw, t + j)
        require(q.cid is None, "busy write")
        model.commit(q)
    raw[7] = 0.0
    q = step(model, raw, t + 46)
    view = model.choices[-1]["view"]
    d = view["descent"]
    require(
        d["cid"] == p.cid
        and d["tick"] == t
        and d["active_tick"] == t + 1
        and d["start_xyz_m"][-1] != raw[10]
        and d["first_drive_step"] is None
        and view["stable_count"] >= 45,
        "lost start",
    )
    model.withdraw(q, "arm_busy")
    require(model.descent.cid == p.cid and model._model.cid == q.cid, "rollback")
    return dict(
        physical_starts=0,
        synthetic=True,
        real_H2=False,
        v1=dict(
            op=sum(v["op_same"] for c in old["cases"] for v in c["probes"].values()),
            phase=sum(v["phase_same"] for c in old["cases"] for v in c["probes"].values()),
            wrong_cid=sum(c["nonmonotone"] for c in old["cases"]),
        ),
        fixed_geometries=cases,
        busy=dict(
            descent=asdict(model.descent),
            next_z=raw[10],
            withdrawn=q.cid,
            streak=view["stable_count"],
            busy_ticks=45,
        ),
    )


if __name__ == "__main__":
    print(json.dumps(proof(), sort_keys=True, indent=2, allow_nan=False))
