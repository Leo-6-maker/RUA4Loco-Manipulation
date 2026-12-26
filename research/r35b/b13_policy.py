"""Frozen H1 configuration and independent decision replay, with no simulator.

The trusted supervisor owns the selected-frame, transaction and owner clocks.
The policy sees a single selected row at a time, never a journal or oracle.
For the old G2 fixed-input diagnostic only, run
python -B -m research.r35b.b13_policy RAW_V2
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from bisect import bisect_right
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from rua.harness.mobile import IDLE, MobileRequest, primitive
from rua.harness.receipts import OPS

from .b1_timing import BASE, EVIDENCE, FEED, digest, pins, read, require
from .b1_timing import POLICY as PACKET
from .b2.provider import PINS, provider

POLICY = PINS["policies34"]
STATIC = """arm decision skill token duration_ticks layout station_b_yaw slot_b_xy active_slot_b_xy
slot_shift_tick slot_shift_xy slot_shifted table_a_bounds table_b_bounds max_recoveries place_xy""".split()
RETAIN = ("cid", "carry_lost_ticks", "stale_wait_ticks")


def _sha(value):
    return hashlib.sha256(value).hexdigest()


def _canonical(value):
    return json.dumps(
        value, allow_nan=False, sort_keys=True, separators=(",", ":"), default=lambda v: v.item()
    ).encode()


def _typed(x):
    """Distinguish tuples, lists, booleans, scalars and array layout."""
    if type(x) is np.ndarray:
        require(x.dtype == np.float64 and np.isfinite(x).all(), "policy_array")
        return ["array", x.dtype.str, x.shape, x.strides, x.flags.writeable, x.tobytes().hex()]
    if isinstance(x, np.generic):
        return [x.dtype.str, x.item()]
    if type(x) in (tuple, list):
        return [type(x).__name__, [_typed(v) for v in x]]
    if type(x) is dict:
        return {k: _typed(v) for k, v in x.items()}
    require(type(x) in (int, float, bool, str, type(None)), "policy_field_type")
    return x


def _state(p):
    return _sha(_canonical(_typed(vars(p))))


def _check(policy, request):
    pristine = provider(request)
    require(
        type(policy) is type(pristine) and vars(policy).keys() == vars(pristine).keys(),
        "policy_version",
    )
    require(
        (pristine.decision, pristine.arm, pristine.skill) == ("H", "H1", "G1"), "policy_factory"
    )
    for key in STATIC:
        require(
            _canonical(_typed(vars(policy)[key])) == _canonical(_typed(vars(pristine)[key])),
            "policy_configuration:" + key,
        )
    return pristine


def policy_digest(policy, request):
    """Retain the old source SHA only after validating *effective* static fields."""
    _check(policy, request)
    return POLICY


def initial_digest(policy, request):
    pristine = _check(policy, request)
    actual = _state(policy)
    require(actual == _state(pristine), "policy_initial_state")
    return actual


def _select(session):
    """Check the recorded observation against what was visible under the lock."""
    rows = session.rows
    times = session.visibility_ns
    require(rows and len(rows) == len(times) and session.decisions, "policy_missing_visibility")
    previous = -1
    for i, ((r, arrival), visible) in enumerate(zip(rows, times, strict=True)):
        require(
            len(r) == 52
            and not r[29]
            and all(map(math.isfinite, r))
            and r[0] == int(r[0])
            and r[0] > previous
            and (session.async_rt or r[0] == i)
            and r[3] <= arrival <= visible
            and (
                i == 0
                or (
                    times[i - 1] < visible
                    and rows[i - 1][0][1] < r[1]
                    and rows[i - 1][1] <= arrival
                )
            ),
            "policy_feed",
        )
        previous = r[0]
    out = []
    last = -1
    decision_ns = -1
    for j, ((tick, arrival, selected), d) in enumerate(
        zip(session.observed, session.decisions, strict=True)
    ):
        index = bisect_right(times, selected) - 1
        require(
            index > last
            and (session.async_rt or index == j)
            and rows[index][0][0] == tick == d[0]
            and rows[index][1] == arrival == d[1]
            and decision_ns <= selected <= d[2],
            "policy_observation:" + str(tick),
        )
        out.append(rows[index][0])
        last, decision_ns = index, d[2]
    require(last == len(rows) - 1, "policy_missing_final_observation")
    return out


def _decision(policy, frame):
    tick = int(frame[0])
    if frame[29] or frame[4] != 2:
        return policy, IDLE
    if tick < 4200:
        return policy, policy.step(frame)
    if (
        tick == 4200
        and frame[1] - frame[2] <= 0.025
        and policy.phase == "VERIFY_TERMINAL"
        and not policy.claimed_success
    ):
        probe = deepcopy(policy)
        p = probe.step(frame)
        if (
            p == IDLE
            and probe.claimed_success
            and not probe.aborted
            and probe.done_tick == 4200
            and all(
                getattr(probe, k) == getattr(policy, k)
                for k in (
                    "cid",
                    "last_cmd_tick",
                    "sub_iters",
                    "recovery_attempts",
                    "recovery_actions",
                    "cancel_count",
                    "base_reposition_count",
                    "inhand_polish_count",
                    "walk_wp_idx",
                )
            )
        ):
            return probe, p
    return policy, IDLE


def _predict(request, frames, veto, cancel_tick=None, *, revoke_carry=False):
    """Generate without using any expected proposal, ID, phase or task verdict."""
    policy = provider(request)
    initial = initial_digest(policy, request)
    mode = ""
    released = False
    stop_epoch = None
    last = policy.cid
    stream = []
    rollback = []
    for row in frames:
        t, epoch = int(row[0]), int(row[5])
        observed = policy
        p = IDLE
        if released or row[4] == 3:
            pass
        elif t == cancel_tick or (
            not mode
            and revoke_carry
            and t >= 1050
            and policy.phase == "WALK_EXEC"
            and policy.walk_is_carry
        ):
            mode = "settling"
            stop_epoch = epoch
            # The old-owner denial probe consumes its own ID but is not a write.
            p = primitive(2, last + 2, epoch)
        elif mode:
            if (
                epoch == stop_epoch + 1
                and row[28] == 15
                and not row[38]
                and row[45] >= 55
                and row[43] < 0.035
                and abs(row[41]) < 0.08
                and row[1] - row[2] <= 0.025
            ):
                mode = "release"
                p = primitive(4, last + 1, epoch)
        else:
            # Snapshot only potential veto ticks. On all other ticks no
            # proposal can be rolled back, so step the local clone in place.
            candidate = deepcopy(policy) if t in veto else policy
            observed, p = _decision(candidate, row)
        stream.append((t, mode or observed.phase, PACKET.pack(*p)))
        if p[0]:
            require(p[1] > last, "policy_id_reuse")
            last = int(p[1])
        if t in veto:
            withdraw = veto[t]
            require(
                p[0] and withdraw["request"] == last and withdraw["epoch"] == epoch,
                "policy_veto_tick",
            )
            if mode:
                require(mode == "release", "policy_cancel_veto")
                mode = "settling"
            else:
                for k in RETAIN:
                    setattr(policy, k, getattr(observed, k))
            rollback.append(dict(tick=t, request=last, reason=withdraw["reason"]))
        else:
            policy = observed
            released |= p[0] == 4
    require(len(rollback) == len(veto), "policy_veto_coverage")
    return (
        policy,
        stream,
        dict(
            initial_sha256=initial,
            final_sha256=_state(policy),
            agent_sha256=_sha(_canonical(policy.summary())),
            policy_sha256=_sha(b"".join(x[2] for x in stream)),
            phase_sha256=_sha(_canonical([x[:2] for x in stream])),
            claim_tick=policy.done_tick if policy.claimed_success else None,
            phase=policy.phase,
            replayed=len(stream),
            proposals=sum(PACKET.unpack(x[2])[0] != 0 for x in stream),
            rollbacks=rollback,
            first_diff=None,
        ),
    )


def _first_diff(stream, actual):
    for i, ((t, phase, pkt), (tick, _, _, stored, packet)) in enumerate(
        zip(stream, actual, strict=False)
    ):
        col = None
        if t != tick:
            col = "tick"
        elif phase != stored:
            col = "phase"
        else:
            other = PACKET.pack(*packet)
            if pkt != other:
                j = next(j for j, (x, y) in enumerate(zip(pkt, other, strict=True)) if x != y)
                col = f"packet[{j // 8}]"
        if col is not None:
            return dict(index=i, tick=t, field=col)
    if len(stream) != len(actual):
        return dict(index=min(len(stream), len(actual)), field="length")
    return None


def _int_keys(values):
    index = {int(k): v for k, v in values.items()}
    require(len(index) == len(values), "policy_key_collision")
    return index


def _transactions(session):
    """Journal outcomes determine commit/rollback, never the proposed action."""
    ledger = session.journal.entries()
    sent = _int_keys(session.sent)
    withdrawn = _int_keys(session.withdrawn)
    veto = {}
    actions = [d for d in session.decisions if d[-1][0]]
    require(actions and len(actions) == len(ledger), "policy_ledger_count")
    prior = 1000
    cancel = None
    denied = session.revocation.get("denied_id")
    for entry, (tick, _, _, phase, p) in zip(ledger, actions, strict=True):
        cid = int(p[1])
        if denied is not None and cid == denied + 1:
            require(prior + 1 == denied and p[0] == 2 and phase == "settling", "policy_cancel_id")
            prior = denied
            cancel = tick
        require(
            cid == prior + 1
            and p[1] == cid == entry["request"]
            and p[2] == entry["epoch"]
            and OPS[int(p[0])] == entry["op"]
            and tick == entry["tick"]
            and entry["digest"] == _sha(json.dumps(list(map(float, p)), allow_nan=False).encode()),
            "policy_ledger:" + str(tick),
        )
        prior = cid
        if entry["state"] == "withdrawn":
            require(cid not in sent and cid in withdrawn, "policy_veto_write")
            w = withdrawn.pop(cid)
            require(
                w["tick"] == tick
                and w["epoch"] == p[2]
                and w["owner"] == entry["owner"]
                and w["reason"]
                in (
                    "arm_busy",
                    "selection_unobserved",
                    "stance",
                    "stale_capture",
                    "deadline",
                    "owner_fenced",
                ),
                "policy_veto_identity",
            )
            veto[tick] = dict(w, request=cid)
        else:
            require(entry["state"] == "sent" and cid in sent, "policy_uncommitted")
            del sent[cid]
    require(
        not withdrawn and not sent and ((denied is None) == (cancel is None)),
        "policy_journal_coverage",
    )
    return veto, cancel


def replay_stored(request, session, agent):
    """Rebuild the full model from stored receipts, then cross-check its public summary."""
    frames = _select(session)
    veto, cancel = _transactions(session)
    model, stream, report = _predict(request, frames, veto, cancel)
    diff = _first_diff(stream, session.decisions)
    require(diff is None, "policy_replay:" + str(diff))
    require(_canonical(agent) == _canonical(model.summary()), "policy_summary")
    return dict(report, frames=len(session.rows))


def replay(request, session, policy):
    """Fail closed before any settlement credit. No action dispatch is performed."""
    policy_digest(policy, request)
    report = replay_stored(request, session, policy.summary())
    require(report["final_sha256"] == _state(policy), "policy_final_state")
    return report


def archive(root):
    """G2 lacks observation-lock timestamps. Use the recorded input selection only."""
    outputs = []
    for name, pin in pins().items():
        p = root / name
        for file in ("feed.bin", "decisions.csv", "policy.bin", "result.json"):
            require(digest(p / file) == pin[file], name + " " + file)
        feed = list(FEED.iter_unpack((p / "feed.bin").read_bytes()))
        require(
            all(r[0] == i and r[3] <= r[-1] and not r[29] for i, r in enumerate(feed)),
            name + " frames",
        )
        schedule = read(p / "decisions.csv")
        inputs = []
        for d in schedule:
            t = int(d["tick"])
            r = feed[t]
            require(
                (not inputs or inputs[-1][0] < t)
                and r[52] == int(d["arrival_ns"]) <= int(d["decision_ns"]),
                name + " clock",
            )
            inputs.append(r[:52])
        # No action, phase, claim, receipt, or future observation goes into H1.
        _, stream, rec = _predict(
            MobileRequest(name), inputs, {}, revoke_carry=name.startswith("revoke_")
        )
        actual = [
            (int(d["tick"]), None, None, d["phase"], pkt)
            for d, pkt in zip(
                schedule, PACKET.iter_unpack((p / "policy.bin").read_bytes()), strict=True
            )
        ]
        data = json.loads((p / "result.json").read_bytes())
        report = data["agent"]
        require(data["run_id"] == name, name + " identity")
        diff = _first_diff(stream, actual)
        if diff is None:
            legacy = SimpleNamespace(
                journal=SimpleNamespace(entries=lambda source=data: source["ledger"]),
                decisions=actual,
                sent=data["sent"],
                withdrawn={},
                revocation=data["revocation"],
            )
            try:
                _transactions(legacy)
            except ValueError as exc:
                diff = dict(field="journal", reason=str(exc))
        if diff is None and rec["agent_sha256"] != _sha(_canonical(report)):
            diff = dict(field="agent_summary")
        rec["first_diff"] = diff
        outputs.append(
            dict(
                run_id=name,
                frames=len(feed),
                archived_policy_sha256=pin["policy.bin"],
                feed_sha256=pin["feed.bin"],
                decisions_sha256=pin["decisions.csv"],
                archived_agent_sha256=_sha(_canonical(report)),
                **rec,
            )
        )
    return dict(
        kind="CPU fixed-input diagnostic only",
        g2=BASE,
        evidence=EVIDENCE,
        frozen_h1=POLICY,
        matched=all(r["first_diff"] is None for r in outputs),
        runs=outputs,
    )


if __name__ == "__main__":
    output = archive(Path(sys.argv[1]))
    print(json.dumps(output, indent=2, allow_nan=False))
    sys.exit(0 if output["matched"] else 1)
