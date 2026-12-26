"""Isolated R15 macro boundary. No ROS publisher or motion implementation here."""

import json
import math
import mmap
import os
import struct
import time
from dataclasses import asdict

import r13_online
from r9_macro import event, precheck, request_deadline
from r13_trial import once, read_scene
from r14_observer import targeted
from r14_online import adapter
from r14_ready import check

from rua.harness.refresh import Permit, Snapshot, decide, reasons

now = time.monotonic
SLOTS = ("D-A", "D-B", "P1-A", "P1-B", "P2-B", "P2-A", "P3-A", "P3-B", "P4-B", "P4-A")


def condition(slot):
    pair, arm = slot.split("-")
    return dict(challenge=pair in ("D", "P2", "P3"), extra=int(arm == "B"))


def decode(row, n, scope, since, fresh):
    if row[0] < since:
        return None
    try:
        # This checks the physical fields at capture only. Age is scored separately.
        fresh(row, row[0])
        ok = not any(row[2:7]) and all(math.isfinite(x) for x in row)
    except RuntimeError:
        ok = False
    return Snapshot(scope, n, row[0], row[1], ok)


def index_at(get, n, cutoff, since):
    # Binary search over immutable committed rows. No waiting or second attempt.
    lo, hi = 1, n + 1
    while lo < hi:
        mid = (lo + hi) // 2
        if get(mid) <= cutoff:
            lo = mid + 1
        else:
            hi = mid
    return lo - 1 if lo > 1 and get(lo - 1) >= since else None


def gate(trial, provider, grant, call):
    check(
        call.__self__ is trial and call.__func__ is provider.Trial.exercise, "unexpected provider"
    )
    log = trial.out / "caller.jsonl"
    scope = trial.stream14.key + ":" + trial.spec["sys0"]["model"] + ":B_hold:1"
    cfg = condition(grant["slot"])
    check(cfg == grant["case"] and trial.stream14.child.poll() is None, "request scope")
    start = now()
    once(trial.out, grant["run_id"])
    event(log, "INTENT", run=grant["run_id"])
    reading, proof = read_scene(trial, provider.WIDTH, provider.fresh)
    trace_file = trial.out / "refresh.jsonl"
    with (
        (trial.out / "hand.map").open("rb") as f,
        mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as buf,
        trace_file.open("x", buffering=1) as journal,
    ):
        inode = os.fstat(f.fileno())

        def latest():
            n, fault, pending = struct.unpack_from("<3Q", buf)
            check(0 < n <= 65536 and not fault and not pending, "activity")
            return n

        def capture(n):
            if n is None:
                return None
            row = struct.unpack_from("<16d", buf, n * provider.WIDTH)
            return decode(row, n, scope, trial.b_start, provider.fresh)

        def clear():
            return (
                trial.stream14.key + ":" + trial.spec["sys0"]["model"] + ":B_hold:1" == scope
                and trial.stream14.child.poll() is None
                and os.path.samestat(inode, (trial.out / "hand.map").stat())
                and not trial.released
                and trial.last.get("mode") == "WBC"
                and trial.phase == "B_hold"
                and trial.sent is None
                and all(p.poll() is None for p in trial.children)
            )

        n = latest()
        at = now()
        cut = at - 0.150 if cfg["challenge"] else at
        idx = (
            index_at(
                lambda i: struct.unpack_from("<d", buf, i * provider.WIDTH)[0],
                n,
                cut,
                trial.b_start,
            )
            if cfg["challenge"]
            else n
        )
        initial = capture(idx)
        shadow = capture(n)
        deadline = request_deadline(start, initial.source if initial else reading["hand"][0], 0.5)
        expires = min(
            deadline, request_deadline(start, reading["hand"][0], 0.5), reading["stamp"] + 0.05
        )
        event(log, "OPPORTUNITY", proof=proof, deadline=expires, reading=reading)

        def note(kind, sample, t, errors, **data):
            payload = dict(
                event=kind,
                mono=t,
                observation=asdict(sample) if sample else None,
                issues=errors,
                deadline=deadline,
                remaining_ms=(deadline - t) * 1000,
                age_ms=(t - sample.source) * 1000 if sample else None,
                **data,
            )
            journal.write(json.dumps(payload, allow_nan=False) + "\n")

        def trace(kind, sample, t, errors):
            note(kind, sample, t, errors)
            if kind == "INITIAL":
                note(
                    "SHADOW",
                    shadow,
                    t,
                    reasons(shadow, scope, t, deadline, clear()),
                    head=n,
                    boundary=at,
                    cutoff=cut,
                )

        def reread():
            begin = now()
            head = latest()
            result = capture(head)
            note("READ", result, now(), [], begin=begin, head=head)
            return result

        selected, err = decide(
            initial,
            scope=scope,
            extra=cfg["extra"],
            read=reread,
            now=now,
            deadline=deadline,
            clear=clear,
            trace=trace,
        )
        if err:
            event(log, "REJECT", reasons=err)
        measured, key = read_scene(trial, provider.WIDTH, provider.fresh)
        event(log, "FINAL_CHECK", proof=key, reading=measured)
        checked = now()
        if not err:
            err = reasons(selected, scope, checked, deadline, clear())
            if checked >= expires:
                err.append("EXPIRED")

        def consume():
            event(log, "CONSUME", run=grant["run_id"])
            event(log, "SUBMIT_INTENT")

        def invoke():
            t = now()
            check(t < expires and precheck(trial, measured, t, provider.fresh) == key, "lost gate")
            latest()
            check(now() < expires and not ticket.check(now(), clear()), "late")
            call()
            event(log, "RETURN")

        if not err:
            ticket = Permit(scope, selected, checked, expires)
            note("PERMIT", selected, checked, [], expires=ticket.expires)
            err = ticket.submit(now, clear, consume, invoke)
            if ticket.consumed and err:
                raise RuntimeError("consumed without release")
        if err:
            event(log, "DENY", reasons=err)
            return False
        return True


def setup(parent, ros, provider, grant):
    check(grant["version"] == "SYS0-R15" and grant["entry"] == "r15_online.py", "entry")
    check(grant["startup"] == dict(version="SYS0-R14.2", entry="r14_online.py"), "startup identity")

    class Business(parent):
        def exercise(self):
            if not gate(self, provider, grant, super().exercise):
                r13_online.observe_denial(self, provider)

    return adapter(
        Business,
        ros,
        provider,
        dict(**grant["startup"], run_id=grant["run_id"], binary=grant["binary"]),
    )


if __name__ == "__main__":
    raise SystemExit(r13_online.main(setup, targeted, external=SLOTS))
