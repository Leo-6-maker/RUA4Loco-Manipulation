"""Independent causal reconstruction for a recorded public session, no physics."""

import hashlib
import json
from dataclasses import asdict
from pathlib import Path

from research.r35b import xr
from research.r35b.async31.judge import _xr_check
from research.r35b.b2.intake import require, same
from research.r35b.b13_gates import verify_gates
from research.r35b.b13_policy import _select
from rua.harness.mobile import IDLE
from rua.harness.receipts import OPS

from . import runtime
from .policy import provider
from .runtime import effective, fingerprint, request_for
from .vision import VisionStream


def journal(s, gates):
    """Every non-idle decision, including a pre-send withdrawal, consumes one ID."""
    upstream = s.host.evidence["upstream"]
    require(
        upstream["revision_claim"] == xr.REVISION
        and upstream["sparse_sha256"] == xr.ARCHIVE
        and upstream["descriptors"] == xr.DESCRIPTORS
        and all(upstream["modules"][k] == v for k, v in xr.PINNED.items()),
        "foreign XR",
    )
    ev = s.host.evidence
    rev = s.revocation
    require(
        ev["child_rc"] == 0
        and ev["owners"] == [s.initial_owner] + ([rev["new_owner"]] if rev else []),
        "XR owner or child",
    )
    if rev:
        denial = [r for r in ev["requests"] if r["cid"] == rev["denied_id"]]
        require(
            rev["old_owner"] == s.initial_owner != rev["new_owner"]
            and rev["denied_id"] not in s.sent
            and len(denial) == 1
            and denial[0]["err_code"] == "PERMISSION_DENIED"
            and not denial[0]["sent"]
            and not denial[0]["attempted"]
            and denial[0]["owner"] == s.initial_owner,
            "revocation probe",
        )
    requests = [r for r in s.host.evidence["requests"] if r["cid"] != s.revocation.get("denied_id")]
    rpcs = {x["cid"]: x for x in requests}
    require(
        len(rpcs) == len(requests)
        and list(rpcs) == [v["cid"] for v in gates["votes"] if v["cid"] in rpcs],
        "extra or duplicate RPC",
    )
    active = [d for d in s.decisions if d[4][0]]
    for v, d, e in zip(gates["votes"], active, s.journal.entries(), strict=True):
        t, _, at, _, packet = d
        cid = v["cid"]
        require(
            e["session"] == s.session_id
            and e["tick"] == t
            and e["request"] == cid
            and e["op"] == OPS[v["op"]]
            and e["owner"] == v["owner"]
            and e["epoch"] == v["epoch"]
            and e["state"] == v["state"]
            and e["digest"]
            == hashlib.sha256(
                json.dumps(list(map(float, packet)), allow_nan=False).encode()
            ).hexdigest()
            and at <= e["pending_ns"] <= (v["permit_ns"] or v["gate_ns"]) <= v["gate_ns"],
            "journal binding",
        )
        send = s.sent.get(cid, {})
        if e["state"] != "unknown":
            require(
                v["gate_ns"] <= send.get("end_ns", v["gate_ns"]) <= e["terminal_ns"], "journal time"
            )
        _xr_check(s, rpcs.get(cid, {}), v, send)


def replay(cell, s, record, *, h2=None):
    """Compare every perception, phase, primitive, rollback and terminal claim."""
    req = request_for(cell)
    model = provider(req, cell["policy"], h2=h2)
    b = record["binding"]
    require(
        record["source"] == hashlib.sha256(Path(runtime.__file__).read_bytes()).hexdigest()
        and b["contract"] == "R36-B/G0"
        and b["task_id"] == req.task_id == s.task_id == record["online"]["task_id"]
        and same(b["request"], asdict(req))
        and same(b["policy"], model.identity())
        and b["assignment_sha256"] == fingerprint(cell)
        and b["session_id"] == s.session_id
        and b["owner"] == s.initial_owner == s.host.evidence["owners"][0]
        and b["xr_session"] == s.host.evidence["session"]
        and b["transport"] == "xr"
        and b["scheduler"] == s.scheduler == cell["scheduler"]
        and b["delay_ms"] == s.delay_ms == cell["delay_ms"]
        and b["origin_step"] == cell["origin_step"]
        and s.async_rt
        and same(s.host.evidence, record["xr"]),
        "trial mismatch",
    )
    if record["online"]["reason"] == "eof_pending_evidence":
        require(
            s.terminal_cause == "EOFError"
            and record["online"]["status"] == "unknown"
            and record["online"]["effect_verified"] is None,
            "invalid EOF terminal",
        )
        _select(s)
    gates = verify_gates(s)
    require(fingerprint(gates) == record["gate_sha256"], "gate evidence")
    journal(s, gates)
    sensor = VisionStream(cell["vision_seed"])
    frames = {}
    for (row, ns), visible, obs in zip(s.rows, s.visibility_ns, record["vision"], strict=True):
        v = sensor.push(row, ns, visible)
        require(same(v.audit(), obs), "perception mismatch")
        if not v.protected:
            frames[v.tick] = v
    rolled = []
    verify = []
    releases = []
    opens = []
    stages = []
    frozen = released = False
    prev = None
    for saved, (t, arrival, decision_ns, phase, pkt) in zip(
        record["proposals"], s.decisions, strict=True
    ):
        v = frames[t]
        require(
            v.row is not None
            and arrival == v.arrival_ns
            and saved["source_tick"] == v.source_tick
            and t == saved["tick"]
            and phase == saved["phase"]
            and same(saved["packet"], pkt),
            "selection mismatch",
        )
        cid = int(pkt[1])
        state = "idle" if not pkt[0] else s.checks[cid]["state"]
        require(saved["state"] == state, "outcome mismatch")
        if released:
            require(
                saved["proposal"] is None and pkt == IDLE and phase in ("release", model.phase),
                "action after release",
            )
            continue
        if saved["proposal"] is None:
            # Only explicit external stop and the shared inactive clock may bypass H1/B1.
            cancel = bool(
                s.revocation
                and any(f["kind"] == "fence" and f["ns"] <= decision_ns for f in s.fences)
            )
            require(
                (cancel and pkt[0] in (0, 2, 4))
                or (
                    pkt == IDLE
                    and (
                        v.row[4] != 2
                        or t > 4200
                        or t == 4200
                        and (v.proprio_age_ms > 25 or model.summary()["claimed_success"])
                    )
                ),
                "missing decision",
            )
            released = state == "sent" and pkt[0] == 4
            continue
        require(not frozen, "policy resumed after unresolved")
        xy, version = effective(cell, t)
        p = model.propose(
            v.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        require(
            p.packet == pkt and phase == p.phase and same(saved["proposal"], asdict(p)),
            f"decision mismatch at {t}",
        )
        if state == "withdrawn":
            reason = s.withdrawn[cid]["reason"]
            require(reason == saved["reason"] == s.checks[cid]["reason"], "withdrawal mismatch")
            model.withdraw(p, reason)
            rolled.append(cid)
        elif state in ("idle", "sent"):
            require(saved["reason"] is None, "unexpected reason")
            model.commit(p)
        else:
            model.unresolved(p)
            frozen = True
        released = state == "sent" and pkt[0] == 4
        if prev == "RETRACT" and model.phase == "VERIFY_TERMINAL":
            verify.append(t)
        if pkt[0] == 3 and pkt[7] >= 0.035 and state == "sent":
            opens.append(t)
            if phase == "RELEASE" or prev == "RELEASE":
                releases.append(t)
        if prev != model.phase:
            stages.append([t, model.phase])
        prev = model.phase
    require(same(record["policy"], model.summary()), "terminal FSM")
    claim = model.summary()["done_tick"] if model.summary()["claimed_success"] else None
    require(
        record["online"]["claim_tick"] == claim
        and not record["online"]["effect_verified"]
        and record["online"]["status"] != "verified",
        "online false success or claim mismatch",
    )
    return dict(
        source_frames=len(record["vision"]),
        decisions=len(s.decisions),
        commands=gates["count"],
        rollbacks=rolled,
        claim_tick=claim,
        open_command_proposals=opens,
        release_proposals=releases,
        verify_ticks=verify,
        stages=stages,
        unresolved=frozen,
        terminal=s.terminal_cause,
    )
