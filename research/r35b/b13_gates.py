"""Independent offline audit of the atomic visibility and write timeline.

No imports from the online gates, SDK, simulator or policy. Both votes use the
same factual prefix of actual writes, including writes with an uncertain ACK.
"""

import hashlib
import json
import math
import struct
from bisect import bisect_right
from collections import Counter

FIELDS = (
    "task_id session_id scheduler async_rt delay_ms initial_owner visibility_ns "
    "observed terminal_ns terminal_cause fences checks"
).split()


def gate_evidence(session):
    """Sidecar for the original feed, decisions, sent, withdrawn and revocation records."""
    return json.loads(json.dumps({k: getattr(session, k) for k in FIELDS}, allow_nan=False))


def _check(ok, label):
    if not ok:
        raise ValueError(label)


def _equal_fields(actual, expected, cid):
    for key, value in expected.items():
        _check(
            key in actual
            and actual[key] == value
            and (not isinstance(value, bool) or actual[key] is value),
            f"gate {cid}: {key}",
        )


def _ids(rows):
    cast = {int(k): v for k, v in rows.items()}
    _check(len(rows) == len(cast) and all(str(k) == str(int(k)) for k in rows), "duplicate ID")
    return cast


def _stance(r):
    return [
        name
        for name, passed in (
            ("feet", r[28] == 15),
            ("walking", not r[38]),
            ("settled", r[45] >= 55),
            ("speed", r[43] < 0.035),
            ("yaw_rate", abs(r[41]) < 0.08),
        )
        if not passed
    ]


def _common(row, packet, age, async_rt):
    if (
        not all(row[i] >= 0 and int(row[i]) == row[i] for i in (0, 5, 6, 28, 45))
        or not (row[1] >= 0 and 0 <= row[2] <= row[1] + 1e-9)
        or row[7] not in (0, 1)
        or row[38] not in (0, 1)
        or row[28] > 15
        or row[43] < 0
        or any(abs(math.hypot(*q) - 1) > 1e-5 for q in (row[11:15], row[48:52]))
    ):
        return "invalid_feed"
    if row[4] != 2:
        return "invalid_mode"
    if row[5] != packet[2]:
        return "invalid_epoch"
    op = packet[0]
    if op == 2:
        return "allow"
    if row[0] >= 4200:
        return "deadline"
    if row[1] - row[2] > 0.025:
        return "stale_capture"
    if age > (100_000_000 if async_rt else 8_000_000_000):
        return "feedback_stalled"
    if op in (1, 3, 4) and _stance(row):
        return "stance"
    return "allow"


def _frames(s):
    _check(len(s.visibility_ns) == len(s.rows), "missing frame visibility")
    previous, clock, epoch, arrival, visible = -1, -1.0, -1, -1, -1
    gaps = 0
    for i, ((r, a), v) in enumerate(zip(s.rows, s.visibility_ns, strict=True)):
        _check(
            type(v) is int and type(a) is int and visible < v and arrival <= a <= v,
            "arrival or visibility regression",
        )
        _check(len(r) == 52 and all(map(math.isfinite, r)), "bad feedback")
        if r[29]:
            _check(i + 1 == len(s.rows), "after protection")
            break
        _check(
            int(r[0]) == r[0] > previous and r[1] > clock and r[5] >= epoch,
            "plant clock or epoch regression",
        )
        gaps += int(r[0]) - previous - 1
        previous, clock, epoch, arrival, visible = int(r[0]), r[1], r[5], a, v
    _check(s.async_rt or gaps == 0, "sync gaps")
    _check((s.terminal_ns is None) == (s.terminal_cause is None), "missing terminal event")
    if s.terminal_ns is not None:
        _check(s.terminal_ns >= visible, "terminal before final feed")
    cursor = -1
    for tick, received, at in s.observed:
        index = bisect_right(s.visibility_ns, at) - 1
        _check(
            index > cursor and (tick, received) == (s.rows[index][0][0], s.rows[index][1]),
            "not latest observation",
        )
        cursor = index
    _check(0 <= len(s.observed) - len(s.decisions) <= 1, "missing observed decisions")
    return gaps


def _authority(s, sent):
    rev = s.revocation
    _check(s.initial_owner and s.task_id and s.session_id, "unbound gate")
    if not rev:
        _check(not s.fences, "unbound fence")
        return
    t = rev["fence_ns"]
    _check(rev["requested_ns"] <= t and rev["old_owner"] == s.initial_owner, "unbound revocation")
    prior = sorted(cid for cid, w in sent.items() if w["send_ns"] < t)
    _check(
        prior == rev["prior_ids"]
        and rev["last_possible"] == max(prior, default=None)
        and all(sent[c]["end_ns"] <= t for c in prior),
        "fence order",
    )
    timeline = [dict(kind="fence", owner=s.initial_owner, ns=t)]
    if "new_owner" in rev:
        _check(
            rev["new_owner"] != s.initial_owner
            and rev["reauthorized_ns"] >= t
            and rev["denied_id"] not in sent,
            "invalid reauthorization",
        )
        timeline.append(dict(kind="stop_only", owner=rev["new_owner"], ns=rev["reauthorized_ns"]))
    _check(s.fences == timeline, "wrong fence record")


def _audit(s):
    _check(s.scheduler in ("R0", "R1") and (s.async_rt or s.scheduler == "R0"), "scheduler")
    checks, sent, withdrawn = map(_ids, (s.checks, s.sent, s.withdrawn))
    gaps = _frames(s)
    _authority(s, sent)
    rev = s.revocation
    prior = None
    seen_tick = None
    previous_id = 0
    prior_index = -1
    last_time = -1
    stop_epoch = None
    released = False
    unresolved_owner = None
    votes = []
    for n, (tick, arrival, decided, phase, p) in enumerate(s.decisions):
        t, a, at = s.observed[n]
        _check(
            tick == t and a == arrival and last_time <= at <= decided and phase,
            "decision chronology",
        )
        _check(len(p) == 12 and not p[8] and all(map(math.isfinite, p)), "invalid packet")
        last_time = decided
        if p[0] == 0:
            continue
        op, cid, epoch = map(int, p[:3])
        _check(
            (op, cid, epoch) == tuple(p[:3])
            and op in range(1, 6)
            and previous_id < cid
            and cid in checks,
            "missing or unordered gate",
        )
        previous_id = cid
        g = checks[cid]
        now = g["gate_ns"]
        _check(decided <= now, "pre-decision vote")
        idx = bisect_right(s.visibility_ns, now) - 1
        _check(idx >= 0 and s.rows[idx][0][0] >= tick, "vote before proposal")
        row, latest_arrival = s.rows[idx]
        for j in range(prior_index + 1, idx + 1):
            frame, frame_arrival = s.rows[j]
            if prior is None:
                continue
            old_id, old_epoch, written, written_ns = prior
            if frame[5] != old_epoch:
                prior = seen_tick = None
            elif (
                seen_tick is None
                and not frame[29]
                and frame[4] == 2
                and frame[6] == old_id
                and frame[0] > written
                and frame_arrival >= written_ns
                and 0 <= frame[1] - frame[2] <= 0.025
            ):
                seen_tick = int(frame[0])
        prior_index = idx
        fenced = rev.get("fence_ns", math.inf) <= now
        stop_only = rev.get("reauthorized_ns", math.inf) <= now
        current = rev["new_owner"] if stop_only else s.initial_owner
        owner = (
            rev["new_owner"] if rev.get("reauthorized_ns", math.inf) <= decided else s.initial_owner
        )
        host = g["host_owner"]
        authorized = (
            (not fenced or stop_only) and owner == current and (host is None or host == owner)
        )
        ended = s.terminal_ns is not None and s.terminal_ns <= now
        stage = g["stage"]
        if stage == "writer":
            _check(
                decided <= g["permit_ns"] <= g["wait_start_ns"] <= g["wait_end_ns"] <= now,
                "write clock regression",
            )
            if s.delay_ms and not fenced:
                _check(
                    g["wait_end_ns"] - g["wait_start_ns"] >= s.delay_ms * 1_000_000,
                    "missing injected wait",
                )
        else:
            _check(
                stage == "no_callback" or (stage == "before_permit" and not authorized),
                "invalid permit",
            )
            _check(
                all(g[k] is None for k in ("wait_start_ns", "wait_end_ns", "permit_ns")),
                "phantom permit",
            )
        if row[29]:
            r0 = "protected"
        elif (fenced and not stop_only) or owner != current:
            r0 = "owner_fenced"
        elif host is not None and host != owner:
            r0 = "host_owner_changed"
        elif ended:
            r0 = "terminal_before_send"
        elif stage == "no_callback":
            r0 = "no_callback"
        elif stop_only and released:
            r0 = "already_released"
        elif stop_only and op != (2 if stop_epoch is None else 4):
            r0 = "stop_only"
        elif stop_only and op == 4 and epoch != stop_epoch + 1:
            r0 = "release_epoch"
        else:
            r0 = _common(row, p, now - latest_arrival, s.async_rt)
        r1 = r0
        if op == 1 and r0 == "allow":
            if row[7]:
                r1 = "arm_busy"
            elif prior is not None and prior[1] == epoch and seen_tick is None:
                r1 = "selection_unobserved"
        reason = r1 if s.scheduler == "R1" else r0
        expected = dict(
            cid=cid,
            op=op,
            task_id=s.task_id,
            session_id=s.session_id,
            proposal_tick=tick,
            latest_tick=int(row[0]),
            owner=owner,
            epoch=epoch,
            active_owner=current,
            authorized=authorized,
            locked=True,
            current_epoch=int(row[5]),
            stop_only=stop_only,
            fence_ns=rev["fence_ns"] if fenced else None,
            terminal_ns=s.terminal_ns if ended else None,
            terminal_cause=s.terminal_cause if ended else None,
            packet_sha256=hashlib.sha256(struct.pack("<12d", *p)).hexdigest(),
            prior_id=prior[0] if prior else None,
            prior_seen=seen_tick is not None if prior else None,
            seen_tick=seen_tick,
            arrival_ns=latest_arrival,
            visible_ns=s.visibility_ns[idx],
            sim_s=row[1],
            capture_s=row[2],
            control_mode=row[4],
            active_cmd=row[6],
            arm_busy=row[7],
            protection=row[29],
            feet=row[28],
            walk_busy=row[38],
            speed=row[43],
            yaw_rate=row[41],
            settled=row[45],
            stance_failed=_stance(row),
            sensor_age_ms=(row[1] - row[2]) * 1000,
            latest_wall_age_ms=(now - latest_arrival) / 1e6,
            frame_advance_ms=(row[0] - tick) * 10,
            r0=r0,
            r1=r1,
            reason=reason,
        )
        _equal_fields(g, expected, cid)
        state = g["state"]
        _check(
            state in ("withdrawn", "unknown", "sent")
            and (cid in withdrawn) == (state == "withdrawn"),
            "wrong gate disposition",
        )
        _check(
            (state != "sent" or cid in sent)
            and (
                cid not in sent
                or (state != "withdrawn" and reason == "allow" and authorized and stage == "writer")
            ),
            "unauthorized write or unproven send",
        )
        last_time = now
        if cid in withdrawn:
            item = withdrawn[cid]
            _equal_fields(item, dict(tick=tick, reason=reason, owner=owner, epoch=epoch), cid)
            _check(reason != "allow" and item["ns"] >= now, "invalid withdrawal")
            last_time = item["ns"]
        if cid in sent:
            w = sent[cid]
            _check(
                unresolved_owner is None
                or (stop_only and owner != unresolved_owner and op in (2, 4)),
                "resend after unresolved",
            )
            _check(
                w["latest_tick"] == row[0]
                and now <= w["send_ns"] <= w["end_ns"]
                and (idx + 1 >= len(s.rows) or s.visibility_ns[idx + 1] >= w["end_ns"]),
                "non-atomic write",
            )
            if op == 1:
                prior = (cid, epoch, int(row[0]), w["send_ns"])
                seen_tick = None
            if stop_only and op == 2:
                stop_epoch = epoch
            if stop_only and op == 4:
                released = True
            last_time = w["end_ns"]
        if state == "unknown":
            unresolved_owner = owner
        votes.append({**g, **expected})
    _check(
        {v["cid"] for v in votes} == set(checks) and set(sent) | set(withdrawn) <= set(checks),
        "extra or missing gate",
    )
    _check(
        rev.get("stop_epoch") == stop_epoch and bool(rev.get("released")) == released,
        "stop authority mismatch",
    )
    counts = Counter(v["state"] for v in votes)
    return dict(
        count=len(votes),
        sent=len(sent),
        withdrawn=len(withdrawn),
        unknown=counts["unknown"],
        gaps=gaps,
        votes=votes,
    )


def verify_gates(session):
    """Recompute every non-idle vote, or raise ValueError on the first contradiction."""
    try:
        return _audit(session)
    except (KeyError, IndexError, TypeError, AttributeError, OverflowError, struct.error) as exc:
        raise ValueError(f"incomplete gate evidence ({type(exc).__name__})") from exc
