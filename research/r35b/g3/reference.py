"""Single-reader synchronous G3 research baseline, with no Runtime, XR or plant launcher.

Only the trusted driver may supply a bound channel. H1 sees one frame at a time.
EOF is a transport fact. The driver separately checks the child, the physical trace
and attribution. This module cannot grant task credit or restart a failed run.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from time import monotonic_ns

from rua.backends.admission import SYNC_FEED_TIMEOUT_NS, before_write
from rua.backends.go2x5_wire import SafetyStop, receive_frame
from rua.harness.mobile import IDLE, MobileRequest, decision_step
from rua.harness.receipts import OPS, Unresolved, Withdrawn, check_proposal

from .. import b13_policy, judge
from ..b1_timing import FEED, POLICY
from ..b2.provider import PINS, provider, require


@dataclass
class _Reference:
    policy: object
    rows: list = field(default_factory=list)
    decisions: list = field(default_factory=list)
    sent: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    revocation: dict = field(default_factory=dict)
    withdrawn: dict = field(default_factory=dict)


def _digest(obj):
    return hashlib.sha256(b13_policy._canonical(obj)).hexdigest()


def _proof(s, req, initial, gates, terminal, cause, failure):
    # Hash the uncredentialed inputs and output stream. Do not retain either
    # the credential or a digest of a credentialed (low-entropy) packet.
    feed = hashlib.sha256()
    for row, ns in s.rows:
        feed.update(FEED.pack(*row, ns))
    result = dict(
        schema="g3-synchronous-reference-v1",
        owner="reference",
        task_id=req.task_id,
        request_sha256=_digest(asdict(req)),
        scheduler="R0",
        provider=PINS.copy(),
        initial_sha256=initial,
        final_sha256=b13_policy._state(s.policy),
        feed_sha256=feed.hexdigest(),
        decisions_sha256=_digest(s.decisions),
        sent_sha256=_digest(s.sent),
        gate_ns=gates,
        terminal_ns=terminal,
        terminal_cause=cause,
        failure=failure,
    )
    result["commitment"] = _digest(result)
    return result


def _frame(r, tick, arrival, prior, epoch, released):
    require(
        len(r) == 52
        and all(map(math.isfinite, r))
        and r[0] == tick
        and abs(r[1] - (11.5 + tick * 0.01)) <= 1e-8
        and 0 <= r[2] <= r[1]
        and 0 < r[3] <= arrival
        and r[3].is_integer()
        and r[4] == (3 if released else 2)
        and r[5] == epoch
        and r[29] == 0
        and arrival >= prior,
        "reference_frame",
    )


def run(sock, key, req, folder):
    """Use only after process binding. No task labels, prior traces or result files."""
    require(
        type(req) is MobileRequest
        and folder.name == req.task_id
        and type(key) is int
        and 0 < key <= 2**53,
        "reference_binding",
    )
    s = _Reference(provider(req))
    initial = b13_policy.initial_digest(s.policy, req)
    epoch, released, last = 1, False, 0
    gates = {}
    failure = ""
    try:
        sock.settimeout(60.0)
        while True:
            try:
                row = receive_frame(sock, 34)
            except EOFError:
                cause = "EOFError"
                if len(s.rows) != _length(s.decisions):
                    failure = "incomplete_feed"
                break
            arrival = monotonic_ns()
            tick = len(s.rows)
            if not tick:
                sock.settimeout(8.0)
            s.rows.append((row, arrival))
            _frame(row, tick, arrival, last, epoch, released)
            staged, packet = decision_step(s.policy, row)
            phase = (staged if staged is not None else s.policy).phase
            decided = monotonic_ns()
            require(decided >= arrival, "decision_clock")
            packet = tuple(packet)
            require(len(packet) == 12 and packet[8] == 0, "invalid_policy_packet")
            s.decisions.append((tick, arrival, decided, phase, packet))
            raw = POLICY.pack(*packet[:8], key, *packet[9:])
            op = packet[0]
            if op:
                cid = check_proposal(packet, epoch)
                require(cid == len(s.sent) + 1001 and not released, "invalid_sequence")
                # No background drain, votes, RPC or other writer. In lockstep
                # this frame remains the sole visible sample until the reply.
                gate = gates[str(cid)] = monotonic_ns()
                require(decided <= gate, "vote_clock")
                try:
                    before_write(
                        row, packet, scheduler="R0", prior=None, frame_age_ns=gate - arrival
                    )
                except Withdrawn as exc:
                    # This baseline stops on a local veto. Do not confuse a
                    # proven non-write with an uncertain socket operation.
                    s.withdrawn[cid] = dict(
                        tick=tick, owner="reference", epoch=epoch, reason=str(exc), ns=gate
                    )
                    raise
                start = monotonic_ns()
                require(gate <= start, "send_clock")
            else:
                require(packet == IDLE, "nonempty_idle")
            if sock.send(raw) != POLICY.size:
                raise OSError("incomplete_send")
            if op:
                last = monotonic_ns()
                s.sent[cid] = dict(send_ns=start, end_ns=last, latest_tick=tick)
                require(last >= start, "send_clock")
                epoch += int(op in (2, 4))
                released = op == 4
            else:
                last = decided
            if staged is not None:
                s.policy = staged
    except SafetyStop as stop:
        s.rows.append((stop.row, monotonic_ns()))
        s.policy.on_safety_stop(stop.row)
        cause = failure = "SafetyStop"
    except (OSError, RuntimeError, ValueError) as exc:
        # Unknown sends stop here. Preserve partial evidence and never retry.
        cause = type(exc).__name__
        failure = str(exc) if isinstance(exc, (ValueError, Unresolved)) else cause
    s.evidence = _proof(s, req, initial, gates, monotonic_ns(), cause, failure)
    return s


def _length(decisions):
    # 42.6 s total, or 120 physics steps of HOLD including the release frame.
    return next((d[0] + 24 for d in decisions if d[-1][0] == 4), 4260)


def receipts(s, apps):
    """Join unique command IDs only. Never turn an unknown attempted send into a receipt."""
    ledger = []
    by_id = {a["id"]: a for a in apps}
    require(len(by_id) == len(apps), "duplicate_application")
    for tick, _, _, _, p in s.decisions:
        if not p[0]:
            continue
        cid = int(p[1])
        op = OPS[int(p[0])]
        app = by_id.pop(cid, None)
        sent = s.sent.get(cid)
        matched = bool(
            sent
            and app
            and app["accepted"] is True
            and app["event"] == op
            and app["epoch"] == int(p[2]) + int(op in ("cancel", "release"))
            and app["tick"] == tick == sent["latest_tick"]
            and app["mono_ns"] >= sent["send_ns"]
        )
        ledger.append(
            dict(
                request=cid,
                op=op,
                tick=tick,
                epoch=int(p[2]),
                owner="reference",
                received=matched,
                state="sent" if sent else ("withdrawn" if cid in s.withdrawn else "unknown"),
                digest=hashlib.sha256(
                    json.dumps(list(map(float, p)), allow_nan=False).encode()
                ).hexdigest(),
                application=app,
            )
        )
    return ledger, list(by_id)


def _audit_trace(req, s, agent, proof):
    """Rebuild H1 independently of decision_step and R0 independently of before_write."""
    gates = proof["gate_ns"]
    require(
        len(s.rows) == len(s.decisions) == _length(s.decisions)
        and s.sent
        and set(gates) == {str(cid) for cid in s.sent},
        "reference_coverage",
    )
    model, stream, replay = b13_policy._predict(req, [r for r, _ in s.rows], {})
    diff = b13_policy._first_diff(stream, s.decisions)
    require(diff is None, "reference_replay:" + str(diff))
    require(_digest(agent) == replay["agent_sha256"], "reference_agent")
    epoch, released, prior, cid = 1, False, 0, 1000
    for i, ((r, arrival), (t, seen, decided, _, p)) in enumerate(
        zip(s.rows, s.decisions, strict=True)
    ):
        _frame(r, i, arrival, prior, epoch, released)
        require(
            i == t
            and seen == arrival <= decided
            and r[1] == r[2]
            and all(math.isclose(math.hypot(*q), 1.0, abs_tol=1e-5) for q in (r[11:15], r[48:52])),
            "reference_capture",
        )
        prior = decided
        if not p[0]:
            continue
        cid += 1
        require(
            not released
            and check_proposal(p, epoch) == cid
            and cid in s.sent
            and all(r[k] == int(r[k]) and r[k] >= 0 for k in (6, 28, 45))
            and r[7] in (0, 1)
            and r[38] in (0, 1)
            and r[28] <= 15
            and r[43] >= 0,
            "reference_command",
        )
        gate, sent = gates[str(cid)], s.sent[cid]
        require(
            set(sent) == {"latest_tick", "send_ns", "end_ns"}
            and type(gate) is int
            and all(type(v) is int for v in sent.values())
            and sent["latest_tick"] == t
            and decided <= gate <= sent["send_ns"] <= sent["end_ns"]
            and (p[0] == 2 or (t < 4200 and gate - arrival <= SYNC_FEED_TIMEOUT_NS))
            and (
                p[0] not in (1, 3, 4)
                or (
                    r[28] == 15
                    and not r[38]
                    and r[45] >= 55
                    and r[43] < 0.035
                    and abs(r[41]) < 0.08
                )
            ),
            "reference_write_gate",
        )
        prior = sent["end_ns"]
        epoch += int(p[0] in (2, 4))
        released = p[0] == 4
    terminal = proof["terminal_ns"]
    require(
        type(terminal) is int and terminal >= prior and len(s.sent) == cid - 1000, "reference_eof"
    )
    s.policy = model
    expected = _proof(s, req, replay["initial_sha256"], gates, terminal, "EOFError", "")
    require(_digest(proof) == _digest(expected), "reference_commitment")
    return replay


def verify(folder, data):
    """Check saved evidence before the separate B2 join to states, events and physical scoring."""
    require(
        data["run_id"] == folder.name
        and not data["xr"]
        and not data["revocation"]
        and data["withdrawn"] == {}
        and not data["errors"]
        and data["exit_code"] == 0
        and data["started"] is True
        and data["receipts_ok"] is True,
        "reference_identity",
    )
    req = MobileRequest(folder.name)
    s = _Reference(None)
    s.rows = [(r[:52], r[52]) for r in judge._rows(folder, "feed.bin", FEED)]
    meta = judge._read_csv(folder, "decisions.csv", ("tick", "arrival_ns", "decision_ns", "phase"))
    packets = judge._rows(folder, "policy.bin", POLICY)
    s.decisions = [
        (int(d["tick"]), int(d["arrival_ns"]), int(d["decision_ns"]), d["phase"], p)
        for d, p in zip(meta, packets, strict=True)
    ]
    require(
        len(s.rows) == data["feed"] and len(s.decisions) == data["decisions"], "reference_lengths"
    )
    require(all(k == str(int(k)) for k in data["sent"]), "reference_ids")
    s.sent = {int(k): v for k, v in data["sent"].items()}
    report = _audit_trace(req, s, data["agent"], data["reference"])
    ledger, extra = receipts(s, data["score"]["applications"])
    require(
        not extra
        and not data["extra"]
        and all(r["received"] for r in ledger)
        and _digest(ledger) == _digest(data["ledger"]),
        "reference_receipts",
    )
    return report
