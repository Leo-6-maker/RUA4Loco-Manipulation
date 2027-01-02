"""Causal CPU split at an uncommitted WALK. No sockets, workers or actuation."""

import json
from bisect import bisect_right
from collections import deque
from copy import deepcopy
from dataclasses import asdict, dataclass, is_dataclass, replace
from pathlib import Path
from struct import Struct
from types import ModuleType, SimpleNamespace

from research.r46c.archives import digest, load, require

from .choice import Opportunity
from .sources import sha

PACK = Struct("<12d")


def plain(value):
    """Deterministic private-state comparison. Only digests leave the audit."""
    if isinstance(value, ModuleType):
        return value.__name__
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, deque)):
        return [plain(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((plain(v) for v in value), key=str)
    if hasattr(value, "tolist"):
        return value.tolist()
    if is_dataclass(value):
        return plain(asdict(value))
    if hasattr(value, "__dict__"):
        return plain(vars(value))
    return value


def stamp(obj):
    return sha(
        json.dumps(plain(obj), sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    )


@dataclass
class Boundary:
    model: object
    sensor: object
    window: tuple
    # Raw publications received under R1 after the decision are queued, not ingested.
    queued: tuple
    clock: tuple
    prior: tuple
    authority: tuple
    pending: tuple

    def snapshot(self):
        stream = {name: value for name, value in vars(self.sensor).items() if name != "_noise"}
        return stamp(
            (
                self.model,
                stream,
                self.window,
                self.queued,
                self.clock,
                self.prior,
                self.authority,
                self.pending,
            )
        )

    def clone(self):
        m = self.model
        tape = self.sensor._noise
        require(not tape.flags.writeable and sha(tape.tobytes()) == self.sensor.tape_sha256, "tape")
        copy = deepcopy(self, {id(mod): mod for mod in (m._code, m._common, tape)})
        require(
            copy.model is not m
            and copy.model._model is not m._model
            and copy.model.sources is not m.sources
            and copy.model.current is copy.window[-1]
            and copy.sensor._buf is not self.sensor._buf,
            "alias or stale observation",
        )
        return copy


def cut(rt, c, s, rec):
    """Replay only through first tagged proposal. Never commit/ack the proposed fork."""
    req = rt.request_for(c)
    m = rt.select(req, "V")
    b = rec["binding"]
    require(
        b["task_id"] == req.task_id == s.task_id == c["run_id"]
        and b["transport"] == "xr"
        and c["stage"] == "G2"
        and c["arm"] == "V"
        and b["contract"] == rt.CONTRACT
        and rt.same(b["policy"], m.identity())
        and rt.same(b["request"], asdict(req))
        and not b["policy"]["fixture"]
        and b["assignment_sha256"] == rt.fingerprint(c)
        and b["session_id"] == s.session_id
        and b["owner"] == s.initial_owner == rec["xr"]["owners"][0]
        and b["xr_session"] == rec["xr"]["session"]
        and b["scheduler"] == s.scheduler == c["scheduler"] == "R1"
        and s.async_rt
        and b["delay_ms"] == s.delay_ms == c["delay_ms"]
        and b["origin_step"] == c["origin_step"],
        "origin",
    )
    sensor = rt.VisionStream(c["vision_seed"])
    detector = Opportunity()
    last = deque(maxlen=6)
    i = 0
    history = []
    for j, (tick, arrival, ns, phase, pkt) in enumerate(s.decisions):
        saved = rec["proposals"][j]
        while True:
            row, arr = s.rows[i]
            visible = s.visibility_ns[i]
            require(row[0] <= tick and arr <= visible <= ns, "future row")
            v = sensor.push(row, arr, visible)
            require(
                not v.protected and rt.same(v.audit(), rec["vision"][i]), "published observation"
            )
            i += 1
            last.append(v)
            m.ingest(v, rt.effective(c, v.tick)[1])
            if v.tick == tick:
                break
        require(
            v.row is not None
            and v.arrival_ns == arrival
            and v.source_tick == saved["source_tick"]
            and tick == saved["tick"]
            and phase == saved["phase"]
            and tuple(saved["packet"]) == pkt,
            "selection",
        )
        if saved["proposal"] is None:
            require(not pkt[0] and v.row[4] != 2, "unexpected idle")
            continue
        xy, version = rt.effective(c, tick)
        p = m.propose(
            v.row,
            goal_xy=xy,
            goal_version=version,
            vision_tick=v.source_tick,
            vision_age_ms=v.vision_age_ms,
        )
        require(
            p.packet == pkt and p.phase == phase and rt.same(saved["proposal"], asdict(p)),
            "proposal",
        )
        vote = detector.offer(p, tuple(last), ns)
        if vote is not None:
            require(vote.status == "candidate", "first proposal consumed without evidence")
            require(
                m._pending[0] is p and m._writing is None and not m._unresolved and not m._halted,
                "pending",
            )
            return m, sensor, tuple(last), tuple(history), vote, i, j, detector.tag_tick
        if not p.cid:
            require(saved["state"] == "idle", "idle")
            m.commit(p)
            continue
        g = s.checks[p.cid]
        require(g["state"] == saved["state"], "state")
        if saved["state"] == "withdrawn":
            reason = s.withdrawn[p.cid]["reason"]
            require(reason == saved["reason"] == g["reason"], "withdraw")
            m.withdraw(p, reason)
            end = s.withdrawn[p.cid]["ns"]
        else:
            require(saved["state"] == "sent" and saved["reason"] is None, "unresolved")
            m.commit(p)
            m.sent(p, s.sent[p.cid])
            end = s.sent[p.cid]["end_ns"]
        require(end <= s.decisions[j + 1][2], "unsettled")
        history.append((p.cid, p.epoch, p.tick, tuple(p.packet), g["state"], end))


def before_write(s, i, j, history):
    from research.r35b.b13_gates import _common, verify_gates

    tick, _, decision, _, p = s.decisions[j]
    cid = int(p[1])
    g = s.checks[cid]
    gate = g["gate_ns"]
    limit = bisect_right(s.visibility_ns, gate)
    latest, arr = s.rows[limit - 1]
    prior = {x[0] for x in history}
    require(
        i <= limit
        and g["latest_tick"] == latest[0]
        and g["proposal_tick"] == tick
        and g["arrival_ns"] == arr
        and g["visible_ns"] == s.visibility_ns[limit - 1]
        and g["packet_sha256"] == sha(PACK.pack(*p)),
        "gate",
    )
    require(
        g["stage"] == "writer"
        and decision <= g["permit_ns"] <= g["wait_start_ns"] <= g["wait_end_ns"] <= gate
        and g["wait_end_ns"] - g["wait_start_ns"] >= s.delay_ms * 10**6
        and g["session_id"] == s.session_id
        and g["task_id"] == s.task_id
        and g["owner"] == s.initial_owner == g["active_owner"]
        and g["host_owner"] == s.initial_owner
        and g["epoch"] == g["current_epoch"] == p[2]
        and g["authorized"]
        and g["locked"]
        and not g["stop_only"]
        and not latest[29]
        and g["reason"] == g["r1"] == "allow"
        and _common(latest, p, gate - arr, True) == "allow",
        "authorization",
    )
    require(
        not any(f["ns"] <= gate for f in s.fences)
        and (not s.revocation or s.revocation["fence_ns"] > gate)
        and (s.terminal_ns is None or gate < s.terminal_ns),
        "fenced",
    )
    pending = [x for x in s.journal.entries() if x["pending_ns"] <= gate]
    require(
        [x["request"] for x in pending] == [x[0] for x in history] + [cid]
        and all(x["terminal_ns"] <= gate for x in pending[:-1]),
        "in flight",
    )
    x = pending[-1]
    require(
        x["session"] == s.session_id
        and x["epoch"] == p[2]
        and x["owner"] == s.initial_owner
        and (x["terminal_ns"] is None or x["terminal_ns"] > gate)
        and x["tick"] == tick
        and x["op"] == "walk"
        and decision <= x["pending_ns"] <= g["permit_ns"]
        and x["digest"] == sha(json.dumps(list(p), allow_nan=False).encode()),
        "pending journal",
    )
    # Reconstruct R1 gates for the *past* only. Session w/o a current send or terminal.
    prev = SimpleNamespace(
        rows=s.rows[:limit],
        visibility_ns=s.visibility_ns[:limit],
        observed=s.observed[: j + 1],
        decisions=s.decisions[: j + 1],
        terminal_ns=None,
        terminal_cause=None,
        revocation={},
        fences=[],
        async_rt=True,
        delay_ms=s.delay_ms,
        initial_owner=s.initial_owner,
        task_id=s.task_id,
        session_id=s.session_id,
        scheduler=s.scheduler,
    )
    for key in ("checks", "sent", "withdrawn"):
        setattr(prev, key, {cid: item for cid, item in getattr(s, key).items() if cid in prior})
    # No target disposition is supplied to the auditor. "unknown" is local,
    # never written to a journal. All the original R1 prerequisites still apply.
    prev.checks[cid] = dict(g, state="unknown")
    audited = verify_gates(prev)
    require(audited["unknown"] == 1, "pending gate")
    from research.r35b.async31.judge import _xr_check
    from rua.harness.receipts import OPS

    host = s.host.evidence
    rpcs = [v for v in host["requests"] if v["start_ns"] <= gate]
    require([v["cid"] for v in rpcs] == [v["request"] for v in pending], "XR ordering")
    active = [v for v in prev.decisions if v[4][0]]
    for rpc, e, v, d in zip(
        rpcs[:-1], pending[:-1], audited["votes"][:-1], active[:-1], strict=True
    ):
        send = prev.sent.get(v["cid"], {})
        require(
            e["owner"] == s.initial_owner
            and e["epoch"] == v["epoch"]
            and e["session"] == s.session_id
            and e["tick"] == d[0]
            and e["op"] == OPS[v["op"]]
            and v["state"] == e["state"]
            and d[2] <= e["pending_ns"] <= (v["permit_ns"] or v["gate_ns"]) <= v["gate_ns"]
            and v["gate_ns"] <= send.get("end_ns", v["gate_ns"]) <= e["terminal_ns"]
            and e["digest"] == sha(json.dumps(list(map(float, d[4])), allow_nan=False).encode())
            and rpc["end_ns"] <= gate,
            "prior binding",
        )
        _xr_check(s, rpc, v, send)
    rpc = rpcs[-1]
    require(
        rpc["request_id"] == f"r35b-{host['session']}-{cid}"
        and rpc["owner"] == s.initial_owner
        and rpc["epoch"] == p[2]
        and rpc["tool"] == "walk"
        and rpc["payload_sha256"] == g["packet_sha256"]
        and rpc["attempted"]
        and g["permit_ns"] <= rpc["start_ns"] <= rpc["dispatch_ns"] <= g["wait_start_ns"],
        "XR pending",
    )
    queue = tuple((s.rows[q], s.visibility_ns[q]) for q in range(i, limit))
    return (
        queue,
        (decision, x["pending_ns"], g["permit_ns"], g["wait_start_ns"], g["wait_end_ns"], gate),
        (
            s.task_id,
            s.session_id,
            s.initial_owner,
            g["epoch"],
            g["latest_tick"],
            g["prior_id"],
            g["seen_tick"],
        ),
        (cid, p[2], tick),
    )


def split(boundary, vote):
    """Clone the complete pending state. No use of the original XR receipt for F."""
    digest0 = boundary.snapshot()
    v, f = boundary.clone(), boundary.clone()
    require(v.snapshot() == f.snapshot() == digest0, "split")
    original, stage, waits = f.model._pending
    require(
        original.packet == vote.v and original.cid == boundary.pending[0] and vote.f != vote.v,
        "witness",
    )
    alternative = replace(original, packet=vote.f)
    f.model._pending = (alternative, stage, waits)
    require(
        v.model._pending[0].packet == vote.v
        and v.model._pending[1] is not stage
        and f.model._writing is None,
        "contamination",
    )
    require(
        vote.f[:3] == vote.v[:3]
        and vote.f[5:] == vote.v[5:]
        and vote.f[3:5] == tuple(0.75 * x for x in vote.v[3:5]),
        "not a velocity-only split",
    )
    require(
        vote.action("S1") == (alternative.packet if vote.s1 == "soft_start" else original.packet),
        "mapping",
    )
    f.model._pending = (original, stage, waits)
    require(f.snapshot() == digest0 == v.snapshot() == boundary.snapshot(), "clone drift")
    f.model._pending = (alternative, stage, waits)
    return v, f, digest0


def checkpoint(folder, c):
    from research.r44 import runtime as rt

    rec = load(folder / "record.json")
    require(
        rec["source"] == digest(Path(rt.__file__))
        and load(folder / "binding.json")["session_id"] == rec["binding"]["session_id"],
        "version",
    )
    s = rt.b13_evidence.restore(folder, rec)
    m, sensor, last, history, vote, i, j, tag = cut(rt, c, s, rec)
    queue, clock, authority, pending = before_write(s, i, j, history)
    b = Boundary(m, sensor, last, queue, clock, history, authority, pending)
    left, right, stamp0 = split(b, vote)
    return s, rec, left, right, vote, stamp0, i, j, tag
