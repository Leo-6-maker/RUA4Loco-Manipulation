"""Trusted, one-shot System0 supervisor. Never accepts an agent-supplied verdict.

The trusted computing base includes the local supervisor, Python process, locked
testbed, private run directory and OS. This is not a sandbox for hostile Python.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import struct
import subprocess
import threading
from dataclasses import asdict
from pathlib import Path

from rua.backends.admission import in_flight
from rua.backends.system0 import COMMAND, System0Session
from rua.harness.mobile import TaskResult
from rua.harness.receipts import OPS, Unresolved, check_proposal

from . import b13_terminal, judge
from .payload import agrees

POLICY = "79240c9e577fc33687b3334f12a983740edb2716b88a8fe653df0ceab436f854"
COMMON = "7c596c54fde214dd531349b2cfa06715e1966eaf42e2a21ef2e633e56b0a88ca"
PLANT = "0d555f7018d9fa3fbcfabefd4835b76a63a52766384650cc385eaa91c26a7464"
ORIGIN = 5750
LIMIT = 21000
BASE = Path(__file__).resolve().parents[1]
RAW = ("states.bin", "ticks.bin", "markers.csv", "events.csv")
FEED = struct.Struct("<52dQ")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()


def checksum(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing_or_linked_source")
    return digest(path.read_bytes())


def require(value, why):
    if not value:
        raise ValueError(why)


def policy_digest(policy, request):
    from .b13_policy import policy_digest as validate

    return validate(policy, request)


def verify_runtime(request, session, policy, bind, claim):
    from .b13_gates import verify_gates
    from .b13_policy import replay

    gates = verify_gates(session)
    policy_proof = replay(request, session, policy)
    require(
        policy_proof["initial_sha256"] == bind["initial_sha256"]
        and policy_proof["claim_tick"] == claim,
        "unbound decision stream",
    )
    return dict(policy=policy_proof, gates=gates)


def initial_digest(policy, request):
    from .b13_policy import initial_digest as validate

    return validate(policy, request)


def binding(task, process):
    session = task.session
    req = task.request
    folder = session.folder
    require(
        type(session) is System0Session and type(process) is subprocess.Popen, "untrusted_endpoint"
    )
    require(folder.resolve() == folder and folder.name == req.task_id, "run_id")
    local = Path("/proc") / str(process.pid)
    require(process.poll() is None and (local / "cwd").resolve() == folder, "wrong_process")
    require(checksum((local / "exe").resolve()) == PLANT, "wrong_plant")
    require(
        not session._bound and not session.rows and not session.sent and not session.decisions,
        "late_binding",
    )
    require(not (folder / "receipts.sqlite").exists(), "old_ledger")
    host = session.host
    session_key = host.evidence["session"] if host else session.session_id
    return dict(
        task_id=req.task_id,
        run_id=folder.name,
        session_id=session.session_id,
        transport_id=session_key,
        transport="xr" if host else "direct",
        owner=host.owner if host else "direct",
        pid=process.pid,
        request_sha256=digest(canonical(asdict(req))),
        goal_sha256=digest(struct.pack("<2d", *req.goal_xy)),
        origin_step=ORIGIN,
        policy="H1+G1",
        policy_sha256=policy_digest(task.policy, req),
        initial_sha256=initial_digest(task.policy, req),
        common_sha256=COMMON,
        plant_sha256=PLANT,
        protocol="B1.3-v1/R34",
        judge_sha256=checksum(Path(judge.__file__)),
        scheduler=session.scheduler,
        async_rt=session.async_rt,
        delay_ms=session.delay_ms,
    )


def match_rows(states, rows, origin):
    by_tick = {}
    previous = -1
    for r, arrival in rows:
        tick = int(r[0])
        require(
            tick > previous and tick == r[0] and r[3] <= arrival and not r[29], "feedback_clock"
        )
        previous = tick
        s = states[origin + 5 * tick]
        require(s[1] == r[1] and s[1] == r[2], "oracle_capture")
        require(
            r[8:11] + r[15:24] + r[30:38] + r[48:52]
            == s[15:18] + s[8:11] + s[27:33] + s[49:52] + s[56:59] + (s[59], s[61]) + s[52:56],
            "foreign_trajectory",
        )
        by_tick[tick] = (r, arrival)
    require(bool(by_tick) and 0 in by_tick, "missing_feedback")
    return by_tick


def window(states, goal, end):
    start = end - 100
    require(start >= ORIGIN and end <= len(states), "window_missing")
    tail = states[start:end]
    require(len(tail) == 100 and all(x[0] == start + i for i, x in enumerate(tail)), "window_gap")
    return all(
        int(r[61]) & 4
        and not r[59]
        and math.dist(r[49:51], goal) <= 0.015
        and math.hypot(*r[56:59]) < 0.015
        for r in tail
    )


def chain(session, bind, physical, events, frames):
    """Validate actual on-wire order, not an ID-indexed subset."""
    ledger = session.journal.entries()
    require(ledger and session.journal.session == bind["session_id"], "missing_journal")
    proposals = []
    previous = -1
    for tick, arrival, ns, _phase, p in session.decisions:
        require(tick > previous and frames[tick][1] == arrival and arrival <= ns, "decision_clock")
        previous = tick
        if p[0]:
            proposals.append((tick, ns, p))
    require(len(ledger) == len(proposals), "incomplete_ledger")
    rev = session.revocation
    xr = session.host.evidence if session.host else {}
    if bind["transport"] == "xr":
        require(
            xr["session"] == bind["transport_id"]
            and xr["owners"] == [bind["owner"]] + ([rev["new_owner"]] if rev else [])
            and xr["child_rc"] == 0,
            "xr_binding",
        )
    owner = bind["owner"]
    if rev:
        require(
            rev["old_owner"] == owner
            and rev["new_owner"] != owner
            and rev["denied_id"] not in session.sent,
            "revoked_write",
        )
        if xr:
            den = [r for r in xr["requests"] if r["cid"] == rev["denied_id"]]
            require(
                len(den) == 1
                and den[0]["err_code"] == "PERMISSION_DENIED"
                and not den[0]["sent"]
                and not den[0]["attempted"]
                and den[0]["owner"] == owner,
                "missing_denial",
            )
    ids = []
    epoch = 1
    last = 0
    writes = []
    last_ns = -1
    for entry, (tick, ns, p) in zip(ledger, proposals, strict=True):
        cid = check_proposal(p, epoch)
        require(
            cid > last
            and entry["request"] == cid
            and entry["tick"] == tick
            and entry["op"] == OPS[int(p[0])]
            and entry["epoch"] == epoch
            and entry["session"] == bind["session_id"]
            and frames[tick][0][5] == epoch,
            "id_order_or_epoch",
        )
        last = cid
        require(
            entry["digest"] == digest(json.dumps(list(map(float, p)), allow_nan=False).encode()),
            "payload_digest",
        )
        if entry["state"] == "withdrawn":
            require(cid not in session.sent and cid in session.withdrawn, "withdrawn_was_sent")
            veto = session.withdrawn[cid]
            require(
                veto["tick"] == tick
                and veto["owner"] == entry["owner"] == owner
                and veto["epoch"] == epoch
                and entry["terminal_ns"] <= veto["ns"],
                "withdrawal_mismatch",
            )
            if xr:
                attempts = [r for r in xr["requests"] if r["cid"] == cid]
                require(
                    (len(attempts) == 1 or (not attempts and veto["reason"] == "owner_fenced"))
                    and all(
                        not r["sent"]
                        and r["attempted"]
                        and r["request_id"] == f"r35b-{xr['session']}-{cid}"
                        and r["owner"] == owner
                        and r["epoch"] == epoch
                        and r["payload_sha256"] == digest(COMMAND.pack(*p))
                        and r.get("local_veto") == veto["reason"]
                        and r["terminal"] == "succeeded"
                        and r["correlated"]
                        and r["completion"] == "withdrawn"
                        and not r["err_code"]
                        for r in attempts
                    ),
                    "withdrawn_rpc",
                )
            continue
        require(entry["state"] == "sent", "unresolved_ack")
        send = session.sent[cid]
        latest = send["latest_tick"]
        require(
            last_ns
            <= ns
            <= entry["pending_ns"]
            <= send["send_ns"]
            <= send["end_ns"]
            <= entry["terminal_ns"]
            and tick <= latest
            and frames[latest][1] <= send["send_ns"],
            "write_clock",
        )
        last_ns = send["send_ns"]
        if rev and send["send_ns"] >= rev["fence_ns"]:
            owner = rev["new_owner"]
        require(entry["owner"] == owner, "wrong_owner")
        if rev and owner == rev["new_owner"]:
            require(p[0] in (2, 4), "post_fence_motion")
        if p[0] in (1, 3, 4, 5):
            require(tick < 4200 and latest < 4200, "late_write")
        ids.append(cid)
        writes.append((p, send, owner))
        epoch += int(p[0] in (2, 4))
    require(
        set(getattr(session, "withdrawn", {}))
        == {e["request"] for e in ledger if e["state"] == "withdrawn"},
        "withdrawal_set",
    )
    if rev and "requested_ns" in rev:
        prior = [i for i, w in session.sent.items() if w["send_ns"] < rev["fence_ns"]]
        require(
            rev["requested_ns"] <= rev["fence_ns"]
            and rev["prior_ids"] == prior == rev["awaiting_reconciliation"]
            and rev["last_possible"] == max(prior, default=None)
            and all(session.sent[i]["end_ns"] <= rev["fence_ns"] for i in prior),
            "fence_partition",
        )
    apps = physical["applications"]
    require(
        ids and ids == list(session.sent) == [x["id"] for x in apps] and len(events) == len(ids),
        "duplicate_or_unmatched",
    )
    if xr:
        rpc = [
            r
            for r in xr["requests"]
            if r["cid"] not in getattr(session, "withdrawn", {})
            and r["cid"] != rev.get("denied_id")
        ]
        require([r["cid"] for r in rpc] == ids, "rpc_order")
        for x, (p, _, owner) in zip(rpc, writes, strict=True):
            require(
                x["request_id"] == f"r35b-{xr['session']}-{x['cid']}"
                and x["owner"] == owner
                and x["epoch"] == p[2]
                and x["payload_sha256"] == digest(COMMAND.pack(*p))
                and x["sent"]
                and x["correlated"]
                and not x["err_code"]
                and x["terminal"] == "succeeded"
                and x["completion"] == "commands_sent",
                "unconfirmed_rpc",
            )
    rejected = []
    for (p, send, _), a, event in zip(writes, apps, events, strict=True):
        require(
            a["mono_ns"] >= send["send_ns"]
            and a["tick"] >= send["latest_tick"]
            and a["step"] == ORIGIN + 5 * a["tick"],
            "receive_clock",
        )
        if not a["accepted"]:
            rejected.append((a["id"], a["event"]))
            continue
        require(
            agrees(p, event)
            and a["event"] == OPS[int(p[0])]
            and a["epoch"] == p[2] + int(p[0] in (2, 4)),
            "plant_mismatch",
        )
        require(
            a["level"] in ("drive", "inferred")
            and a["apply_step"] is not None
            and a["apply_step"] >= a["step"],
            "missing_application",
        )
        if p[0] in (1, 3, 4, 5):
            require(a["step"] < ORIGIN + LIMIT, "late_receipt")
            require(a["apply_step"] < ORIGIN + LIMIT, "late_application")
    require(not rejected, "explicit_rejection:" + str(rejected))
    return digest(canonical([ledger, session.sent, rev, xr, apps]))


def classify(task, physical, states, observed_ticks):
    proof = task.policy.summary()
    claim = task.query().claim_tick
    hold = physical["hold_step"]
    if (
        task.released
        and hold is not None
        and physical["hold_frames"] > 0
        and not proof["claimed_success"]
    ):
        if task.stop_stage == "release":
            require(
                physical["cancel_step"] is not None
                and (physical["pre_hold_settled_steps"] or 0) >= 55,
                "unguarded_hold",
            )
            return "cancelled", "stance_gated_hold"
        if proof["aborted"]:
            return "refused", proof["abort_reason"]
    require(physical["at42"] is not None, "missing_window")
    if not proof["claimed_success"] or not physical["at42"]:
        return "failed", "unverified_delivery"
    require(
        claim == proof["done_tick"] == task._observed_claim
        and type(claim) is int
        and claim in observed_ticks,
        "unbound_claim",
    )
    if not 20 <= claim <= 4200:
        return "failed", "claim_time"
    end = ORIGIN + 5 * claim
    if (
        not task.airborne
        or physical["dual_lift_step"] is None
        or physical["dual_lift_step"] >= end - 100
    ):
        return "failed", "missing_prior_lift"
    if not window(states, task.request.goal_xy, end):
        return "failed", "premature_claim"
    if not window(states, task.request.goal_xy, ORIGIN + LIMIT):
        return "failed", "missed_deadline"
    return "verified", "delivery"


class SupervisedRun:
    """Enrol before dispatch, finish after child exit and XR closure. No external scores."""

    def __init__(self, task, process):
        self._lock = threading.Lock()
        self._done = None
        self.task = task
        self.session = task.session
        self._policy = task.policy
        self._host = self.session.host
        self.process = self._child = process
        self.root = self.session.folder
        self._directory = self.root.stat()
        self._binding = canonical(binding(task, process))
        task._enrol(self)
        with (self.root / "binding.json").open("xb") as f:
            f.write(self._binding)
        self.sources = {}
        self.receipt_digest = None
        self.fence_evidence = {}
        self.runtime_evidence = {}
        self.applications = []

    def _source(self, bind):
        t, s = self.task, self.session
        require(
            (self.root / "binding.json").read_bytes() == self._binding
            and not (self.root / "binding.json").is_symlink(),
            "binding_changed",
        )
        require(
            os.path.samestat(self._directory, self.root.stat())
            and self.root == s.folder
            and self.root.name == bind["run_id"],
            "foreign_directory",
        )
        require(
            t.session is s
            and t.policy is self._policy
            and self._host is s.host
            and self.process is self._child
            and s.scheduler == bind["scheduler"]
            and s.async_rt == bind["async_rt"]
            and s.delay_ms == bind["delay_ms"]
            and bind["pid"] == self.process.pid,
            "foreign_session",
        )
        require(
            s.task_id == bind["task_id"] == t.request.task_id
            and s.session_id == bind["session_id"]
            and digest(canonical(asdict(t.request))) == bind["request_sha256"]
            and policy_digest(t.policy, t.request) == bind["policy_sha256"],
            "request_or_policy",
        )
        require(bind["judge_sha256"] == checksum(Path(judge.__file__)), "judge_changed")
        files = {name: checksum(self.root / name) for name in RAW}
        files["binding.json"] = digest(self._binding)
        files["feed"] = digest(b"".join(FEED.pack(*r, ns) for r, ns in s.rows))
        files["decisions"] = digest(canonical(s.decisions))
        return files

    def _verify(self, bind):
        t, s = self.task, self.session
        if (
            self.process.returncode == 2
            or t.query().status == "safety"
            or any(r[29] for r, _ in s.rows)
        ):
            return "safety", "protection"
        if (self.root / "markers.csv").is_file():
            try:
                if judge._markers(self.root)[2]:
                    return "safety", "plant_marker"
            except (OSError, ValueError):
                if self.process.returncode == 0:
                    raise
        if self.process.returncode != 0:
            return "failed", "plant_exit"
        require(
            s.peer_eof
            and t.query().status == "unknown"
            and t.query().reason == "eof_pending_evidence",
            "no_confirmed_eof",
        )
        require(
            not (s.thread and s.thread.is_alive())
            and (s.terminal is None or isinstance(s.terminal, EOFError)),
            "receiver_conflict",
        )
        self.sources = self._source(bind)
        physical = judge.score(self.root, t.request.goal_xy)
        self.applications = physical["applications"]
        if physical["safety_stop"] or physical.get("unsafe_step") is not None:
            return "safety", "unsafe_trajectory"
        require(
            physical["goal_sha256"] == bind["goal_sha256"] and physical["origin_step"] == ORIGIN,
            "goal_or_origin",
        )
        require(
            physical["clean_end"] and physical["safe"] and physical["control_ok"],
            "missing_terminal_or_control",
        )
        # The historical counter includes safety CANCEL. A late stop may
        # not turn an interrupted task into a successful delivery.
        late = [a for a in self.applications if a["accepted"] and a["step"] >= ORIGIN + LIMIT]
        require(
            len(late) == physical["post_cutoff_actions"]
            and all(a["event"] == "cancel" for a in late),
            "tail_action",
        )
        if late:
            require(t.cancel_requested, "unexpected_late_cancel")
        states, _, events = judge._records(self.root)
        frames = match_rows(states, s.rows, ORIGIN)
        if s.revocation:
            # Plant logs monotonic receipt, not monotonic first physical use.
            # Never compare a simulation step number with a wall-clock fence.
            self.fence_evidence = in_flight(
                s.sent,
                s.revocation["fence_ns"],
                {a["id"]: a["mono_ns"] for a in physical["applications"]},
                {},
            )
        self.runtime_evidence = verify_runtime(t.request, s, t.policy, bind, t.query().claim_tick)
        self.receipt_digest = chain(s, bind, physical, events, frames)
        result = classify(t, physical, states, frames)
        require(self.sources == self._source(bind), "source_changed")
        return result

    def finish(self):
        with self._lock:
            if self._done is not None:
                return self._done
            if self.process.poll() is None:
                raise Unresolved("plant still running")
            t = self.task
            bind = json.loads(self._binding)
            try:
                status, reason = self._verify(bind)
            except (
                ValueError,
                TypeError,
                AttributeError,
                IndexError,
                KeyError,
                OSError,
                RuntimeError,
                struct.error,
                sqlite3.Error,
            ) as exc:
                status, reason = (
                    "unknown",
                    str(exc) if type(exc) is ValueError else type(exc).__name__,
                )
            decision = TaskResult(
                bind["task_id"],
                status,
                reason,
                t.query().claim_tick,
                True if status == "verified" else False if status in ("safety", "failed") else None,
            )
            decision = b13_terminal.resolve(t.query(), decision)
            s = self.session
            try:
                ledger = s.journal.entries() if getattr(s, "journal", None) else []
                rpc = s.host.evidence if s.host else {}
                trace = dict(
                    ledger=ledger,
                    sent=getattr(s, "sent", {}),
                    withdrawn=s.withdrawn,
                    xr=rpc,
                    revocation=getattr(s, "revocation", {}),
                    applications=self.applications,
                )
                evidence = dict(
                    sha256=digest(canonical(trace)),
                    withdrawn=[r["request"] for r in ledger if r["state"] == "withdrawn"],
                    pending=[
                        r["request"] for r in ledger if r["state"] not in ("sent", "withdrawn")
                    ],
                    rejected=[
                        [r["id"], r["event"]] for r in self.applications if not r["accepted"]
                    ],
                    eof=getattr(s, "peer_eof", False),
                    online=asdict(t.query()),
                )
            except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error):
                evidence = dict(unavailable=True)
                if decision.verified:
                    decision = TaskResult(bind["task_id"], "unknown", "forensic_record_missing")
            record = dict(
                binding=bind,
                forensic=evidence,
                runtime=self.runtime_evidence,
                sources=self.sources,
                receipt_digest=self.receipt_digest,
                fence_evidence=self.fence_evidence,
                admission=self.session.checks,
                withdrawals=self.session.withdrawn,
                exit_code=self.process.returncode,
                **asdict(decision),
            )
            try:
                b13_terminal.archive(self.root, record, decision)
            except (OSError, ValueError, TypeError):
                decision = b13_terminal.fail_closed(self.root, decision)
            self._done = t._publish(self, decision)
            return self._done
