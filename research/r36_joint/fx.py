"""J1 CPU-only handoff. Stop at the first nonempty staged packet, never send.

Use live Common with the pinned selector. Compare to the A fixture only after
collecting every candidate. No simulation, receipt injection or target shifts.
"""

import json
import math
import struct
from copy import deepcopy
from types import SimpleNamespace

from research.r35b.b2.intake import load, require, same
from research.r35b.b2.provider import PINS, _pinned
from research.r35b.b13_policy import _state
from research.r36b.allocation import ROOT, allocations
from research.r36b.g1.interface import Descent
from research.r36b.g1.probes import state
from research.r36b.g1.provider import Common
from rua.harness.mobile import MobileRequest

from .lock import plugin, sources

FILES = ROOT / "reports/r36a/g1"
POLICIES = ("B1", "H1", "H2_full")
NAMES = {0: "NOOP", 1: "MOVE_ARM", 3: "GRIP", 4: "OP_RELEASE", 5: "WALK"}


def _clock(case):
    # A v2 omits shift and origin in each case. Reconstruct both from the
    # first recorded frame; the same origin must then explain all frames.
    first = case["frames"][0]
    origin = round(first["row"][1] / 0.002) - 5 * first["tick"]
    shift = 2 * origin // 5 - 2300
    require(
        abs(shift) <= 40 and shift % 2 == 0 and (2300 + shift) * 5 // 2 == origin, "clock origin"
    )
    return dict(case, origin_step=origin, shift=shift)


def _prime(case, policy, h2, *, active=True):
    """Only the fixture supplies prior state. No live system receives this bootstrap."""
    init = case["initial_state"]
    first = case["frames"][0]
    t = first["tick"]
    epoch = init["epoch"]
    goal = tuple(case["goal_xy"])
    require(
        case["origin_step"] == (2300 + case["shift"]) * 5 // 2
        and case["goal_version"] == 1
        and case["station_b_yaw_rad"] == 0
        and init["last_cmd_tick"] < t,
        "fixture binding",
    )
    # The allocation selects the real implementation only. Use the fixture's
    # own target, clock and observations instead of the pilot cell's F4 task.
    use_h2 = policy == "H2_full"
    common = Common(
        MobileRequest("fx", goal_xy=goal), "H2" if use_h2 else policy, h2=h2 if use_h2 else None
    )
    ref = _pinned("policies34").EqualSkillDecisionController(
        dict(arm="H1" if use_h2 else policy, slot_b_xy=goal, duration_ticks=4200), 0
    )
    ref.max_recoveries = 3
    for m in (common._model, ref):
        m._go(init["phase"], init["phase_enter_tick"])
        m.last_cmd_tick = init["last_cmd_tick"]
        m.cid = init["cid"]
        m.sub_iters = init["sub_iters"]
        m.recovery_attempts = init["attempts"]
    require(_state(common._model) == _state(ref), "initial state drift")
    cid = init["cid"]
    active_id, active_epoch, observed = init["last_observed_active"]
    require(
        init["previous"] == [cid, 1, epoch, "applied"]
        and (active_id, active_epoch) == (cid, epoch)
        and first["row"][6] == cid
        and init["last_cmd_tick"] < observed < t,
        "prior event",
    )
    common._previous = (cid, 1, epoch, "sent")
    common._selected = (cid, epoch, observed) if active else None
    common._last = (init["last_cmd_tick"], 0.0, epoch)
    common._selected_at = init["last_cmd_tick"]
    common.scope = (epoch, case["goal_version"], 0)
    d = init["last_applied_descent"]
    if d:
        require(
            d["cmd_id"] == cid
            and d["epoch"] == epoch
            and d["goal_version"] == case["goal_version"]
            and d["status"] == "applied"
            and d["sent_tick"] < d["ack_tick"] < t
            and d["sent_tick"] == init["last_cmd_tick"]
            and init["phase_enter_tick"] <= d["sent_tick"] < observed < t
            and d["target_ref_dz_m"] < 0,
            "invalid descent",
        )
        # The public wire uses Z only. XY are absent, never backfilled from
        # the endpoint. No application, precise ACK, or wall timestamp is asserted.
        common.descent = Descent(
            cid,
            epoch,
            d["goal_version"],
            d["sent_tick"],
            (None, None, d["start_ee_z_m"]),
            (None, None, d["target_ref_dz_m"]),
            active_tick=observed if active else None,
        )
        if active:
            common.last_active_descent = common.descent
            common.sent_bound = (d["sent_tick"], None)
    history = init["initial_d2_history"]
    for item in history:
        require(
            item["vision_usable"]
            and item["vision_last_update_tick"] == item["tick"] < t
            and item["last_cmd_tick"] == init["last_cmd_tick"],
            "history clock",
        )
        row = [None] * 38
        row[33:36] = item["obj_vel_ms"]
        row[37] = item["obj_support_est"]
        common.sources.push(
            SimpleNamespace(
                tick=item["tick"],
                source_tick=item["vision_source_tick"],
                row=row,
                dropped=False,
                missing=False,
                gap=0,
            ),
            common.scope,
        )
    common.samples = tuple(deepcopy(history))
    if not history and not first["vision_usable"]:
        # FX04 begins on a held publication. Seed only its two known clocks.
        common.sources._last = first["vision_source_tick"]
        common.sources._published = first["vision_last_update_tick"]
    return common, ref


def _ingest(common, case, frame, active):
    t = frame["tick"]
    s, u = frame["vision_source_tick"], frame["vision_last_update_tick"]
    row = tuple(frame["row"])
    require(
        len(row) == 52
        and row[0] == t
        and row[1] == row[2]
        and math.isclose(row[1], (case["origin_step"] + 5 * t) * 0.002, rel_tol=0, abs_tol=1e-12)
        and row[5] == case["initial_state"]["epoch"]
        and row[4] == 2
        and not row[29]
        and 0 <= s == u - 3 <= u <= t < 4200
        and frame["vision_usable"] is (t == u),
        "fixture observation",
    )
    if not active:
        row = (*row[:6], 0.0, *row[7:])
    gap = t - common.sources.history[-1].tick - 1 if common.sources.history else 0
    visible = SimpleNamespace(
        tick=t,
        source_tick=s,
        row=row,
        vision_age_ms=10.0 * (t - s),
        dropped=t != u,
        missing=False,
        gap=gap,
        protected=False,
        arrival_ns=0,
    )
    sample = common.ingest(visible, case["goal_version"])
    require(sample.published == u, "publication age")
    return visible, sample


def _diagnose(common, initial, choice):
    """Contrast the wire with the synthetic applied assumption, outside the FSM."""
    from research.r36a.g1.contract_v2 import choice_view_from_dict
    from research.r36a.g1.selector_h2_v2 import diagnose_h2_full

    wire = choice["wire"]
    diag = diagnose_h2_full(choice_view_from_dict(wire))
    require(diag.action == choice["action"], "diagnostic disagreement")
    d = wire["last_applied_descent"]
    require(d is None or d["ack_tick"] is None and d["status"] == "accepted", "unexpected ACK")
    synthetic = dict(
        wire, previous=initial["previous"], last_applied_descent=initial["last_applied_descent"]
    )
    return dict(
        action=choice["action"],
        reason=diag.reason,
        release_class=diag.release_class,
        applied_assumption_action=common._h2.select(choice_view_from_dict(synthetic)),
        accepted_basis=choice["accepted_basis"],
        prior=d,
        first_drive_step=None,
        options=wire["available"],
        wait_elapsed_ticks=wire["wait_elapsed_ticks"],
        wait_count=wire["wait_count"],
        stale_wait_count=wire["stale_wait_count"],
    )


def _params(packet):
    op, _, _, x, y, z, duration, width, *_ = packet
    if op == 1:
        return dict(ref_xyz=[x, y, z], dur_s=duration)
    if op == 3:
        return dict(grip_m=width)
    if op == 5:
        return dict(vx=x, vy=y, wyaw=z, dur_s=duration)
    return {}


def _branch(case, policy, h2, *, active=True):
    m, ref = _prime(case, policy, h2, active=active)
    trace = []
    for item in case["frames"]:
        v, sample = _ingest(m, case, item, active)
        before = state(m._model)
        n = len(m.choices)
        p = m.propose(
            v.row,
            goal_xy=tuple(case["goal_xy"]),
            goal_version=case["goal_version"],
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        stage = m._pending[1]
        selected = None
        if len(m.choices) > n:
            if active:
                selected = _diagnose(m, case["initial_state"], m.choices[-1])
            else:
                selected = dict(
                    action=m.choices[-1]["action"], options=m.choices[-1]["wire"]["available"]
                )
        frozen_equal = None
        if policy != "H2_full":
            pkt = ref.step(v.row)
            frozen_equal = (
                struct.pack("<12d", *p.packet) == struct.pack("<12d", *pkt)
                and _state(ref) == _state(stage)
                and p.cid == (int(pkt[1]) if pkt[0] else None)
            )
        action = selected["action"] if selected else "H1"
        inherited = before["phase"] == "DESCEND_PLACE" and stage.phase == "RELEASE"
        rounded = [round(x, 12) for x in p.packet]
        record = dict(
            tick=p.tick,
            phase_before=before["phase"],
            phase_after=p.phase,
            selector_action=action,
            selector_reason=selected.get("reason") if selected else "frozen_baseline",
            release_class=selected.get("release_class")
            if selected
            else ("inherited_h1_release" if inherited else "none"),
            primitive=NAMES[int(p.packet[0])],
            cid=p.cid,
            epoch=p.epoch,
            packet_12d=rounded,
            params=_params(rounded),
        )
        trace.append(
            dict(
                step=record,
                raw_packet=p.packet,
                before=before,
                after=state(stage),
                controller_sha256=_state(stage),
                frozen_equal=frozen_equal,
                selection=selected,
                clocks=dict(
                    origin_step=case["origin_step"],
                    shift=case["shift"],
                    step=case["origin_step"] + 5 * p.tick,
                    sim_time_s=v.row[1],
                    source=sample.source,
                    publication=sample.published,
                    held_age=p.tick - sample.published,
                    source_age=p.tick - sample.source,
                    stable_count=sample.streak,
                ),
                goal_xy=p.goal_xy,
                goal_version=p.goal_version,
            )
        )
        if p.packet[0] or p.phase in ("DONE", "ABORTED"):
            break
        m.commit(p)  # NOOP only
    return trace


def _diff(trace, expected):
    errors = []
    if len(trace) != expected["steps_to_first_packet"] or len(trace) != len(expected["trace"]):
        errors.append(dict(field="steps", actual=len(trace), expected=len(expected["trace"])))
    for row, want in zip(trace, expected["trace"], strict=False):
        step = row["step"]
        for key, val in step.items():
            if not same(val, want[key]):
                errors.append(dict(tick=step["tick"], field=key, actual=val, expected=want[key]))
        if row["frozen_equal"] is False:
            errors.append(dict(tick=step["tick"], field="raw_frozen_state_or_packet"))
        s = row["selection"]
        if s and s["action"] != s["applied_assumption_action"]:
            errors.append(
                dict(
                    tick=step["tick"],
                    field="applied_vs_observed",
                    actual=s["action"],
                    expected=s["applied_assumption_action"],
                )
            )
    for key, idx in (("initial_tick_step", 0), ("first_nonempty_packet", -1)):
        if not same(trace[idx]["step"], expected[key]):
            errors.append(dict(field=key, actual=trace[idx]["step"], expected=expected[key]))
    if not trace[-1]["raw_packet"][0]:
        errors.append(dict(field="no_packet"))
    return errors


def proof():
    meta = sources()
    cell = next(c for c in allocations() if c["arm"] == "10")
    h2 = plugin(cell)
    data = load(FILES / "inputs.json")
    require(
        not h2.fixture
        and data["contract_version"] == 2
        and data["label_free"]
        and data["physical_authorized"] == 0,
        "unreviewed fixture",
    )
    rows = []
    for raw in data["fixtures"]:
        case = _clock(raw)
        traces = {policy: _branch(case, policy, h2) for policy in POLICIES}
        absent = (
            _branch(case, "H2_full", h2, active=False)
            if case["initial_state"]["last_applied_descent"]
            else None
        )
        rows.append(dict(fixture_id=case["fixture_id"], traces=traces, without_active_id=absent))
    # Never expose an expected choice to any policy or selector.
    expected = load(FILES / "expected.json")
    require(
        expected["inputs_sha256"] == meta["imports"]["reports/r36a/g1/inputs.json"]["sha256"]
        and expected["selector_h2_v2_sha256"] == h2.source_sha256
        and expected["frozen_policies34_sha256"] == PINS["policies34"]
        and expected["frozen_common34_sha256"] == PINS["common34"],
        "expected binding",
    )
    passed = dict.fromkeys(POLICIES, 0)
    for row, case in zip(rows, expected["cases"], strict=True):
        require(row["fixture_id"] == case["fixture_id"], "case order")
        errors = {}
        for k, trace in row["traces"].items():
            errors[k] = _diff(trace, case["by_policy"][k])
            passed[k] += int(not errors[k])
        row["differences"] = errors
        h1, h2_trace = [row["traces"][k][-1] for k in ("H1", "H2_full")]
        row["h2_changes_packet_or_tick"] = (
            h1["raw_packet"] != h2_trace["raw_packet"]
            or h1["step"]["tick"] != h2_trace["step"]["tick"]
        )
    return dict(
        a_commit=meta["A"],
        inputs_sha256=expected["inputs_sha256"],
        expected_sha256=meta["imports"]["reports/r36a/g1/expected.json"]["sha256"],
        selector_sha256=h2.source_sha256,
        plugin_cell=cell["run_id"],
        matches=passed,
        clock_basis="Origin and shift inferred from each first frame. The pilot cell binds code only.",
        history_basis="A supplies prior Z only. Missing XY remain null. Synthetic applied is checked separately.",
        precision="A exports 12 decimal places. Frozen B1/H1 byte comparisons are unrounded.",
        scope="Synthetic prefixes only. Visible active ID is an acceptance proxy. No measured ACK or drive.",
        physical_starts=0,
        dispatches=0,
        cases=rows,
    )


if __name__ == "__main__":
    print(json.dumps(proof(), allow_nan=False, sort_keys=True, indent=2))
