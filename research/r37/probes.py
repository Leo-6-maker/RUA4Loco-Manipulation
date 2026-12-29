"""Pure policy/writer/receipt counterexamples. Synthetic time never enters the launcher."""

from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

from research.r36b.g1.probes import commit, state, step
from research.r36b.policy import borderline_frames
from research.r36b.runtime import effective
from rua.backends.admission import before_write, in_flight
from rua.backends.go2x5_wire import FrameError, parse_frame
from rua.harness.mobile import IDLE, primitive
from rua.harness.receipts import Journal, Unresolved, Withdrawn

from .design import matrix, request_for
from .provider import Placement
from .records import check, digest


def example(rule, *, x=0.421):
    m = Placement(request_for(matrix("D")[0]), rule)
    m._last = (99, 1.0, 1)
    m._model._go("DESCEND_PLACE", 100)
    r = list(borderline_frames()[0])
    r[8:11] = [0.425, 0.9, 0.5448]
    r[30:33] = [x, 0.9, 0.524]
    r[36:38] = 3, 4
    return m, r


def plateaus(rule, blocked=False):
    m, r = example(rule)
    previous = m.identity()
    actions = []
    for t in range(100, 200):
        r[7] = float(101 <= t <= 145 and blocked)
        p = step(m, r, t)
        if p.cid:
            check(not r[7] and p.packet[0] == 1, "busy command")
            r[6] = p.cid
            actions.append([t, p.cid, p.packet[5]])
        commit(m, p)
        if m.phase != "DESCEND_PLACE":
            break
    check(
        m.phase == "RELEASE" and p.packet == IDLE and m.identity() == previous,
        "release or identity drift",
    )
    q = step(m, r, t + 1)
    check(q.packet[0] == 3 and q.packet[7] >= 0.035, "no independent release")
    return dict(
        accepted_by_sink=actions,
        transition=t,
        open=t + 1,
        actions_digest=digest(m.choices),
        first_confirmed_tick=m.choices[1]["activity"][0]["active"],
        busy=int(blocked) * 45,
    )


def waiting(rule):
    # Objective is just outside the release gate. A stall or exhausted
    # hypothetical budget must expire after 18 elapsed input ticks.
    m, r = example(rule, x=0.413)
    for t in range(100, 215):
        p = step(m, r, t)
        commit(m, p)
        if p.cid:
            r[6] = p.cid
        if m.phase != "DESCEND_PLACE":
            break
    delays = [c["tick"] for c in m.choices if c["action"] == "WAIT"]
    check(
        len(delays) == 18 and delays[-1] - delays[0] == 17 and m._model.cid == 1008,
        "wait replenished",
    )
    m, r = example(rule, x=0.413)
    for t in range(100, 200):
        p = step(m, r, t)
        commit(m, p)
        if p.cid:
            r[6] = p.cid
        if p.reason == "R37_WAIT":
            break
    check(m._wait_start == t and m._waits == 1, "missed start")
    first = t
    r[5] = 2
    r[6] = 0
    q = step(m, r, t + 6)
    check(not m.steps and m._wait_start == first and m._waits == 1, "old epoch or free wait")
    commit(m, q)
    next_p = step(m, r, t + 12, version=2, goal=(0.425, 0.74))
    check(not m.steps and m._wait_start == first and m._waits == 1, "goal change freed budget")
    commit(m, next_p)
    return dict(
        wait_ticks=delays, epoch_change=t + 6, goal_change=t + 12, retained_start=m._wait_start
    )


def rollback():
    m, r = example("limit")
    p = step(m, r, 100)
    check(p.cid == 1001 and not m.steps and not m._model.sub_iters, "speculative commit")
    m.withdraw(p, "arm_busy")
    before = state(m._model)
    check(
        before["cid"] == 1001 and before["sub_iters"] == 0 and m.steps == (), "veto consumed action"
    )
    q = step(m, r, 101)
    check(q.cid == 1002, "ID reused")
    commit(m, q)
    r[6] = 1001
    u = step(m, r, 109)
    check(m.steps[-1].active is None and m.choices[-1]["confirmed"] == 0, "foreign activity")
    m.unresolved(u)
    try:
        step(m, r, 110)
    except (ValueError, Unresolved) as e:
        return dict(
            veto=p.cid, next=q.cid, unresolved=u.cid, blocked=type(e).__name__, snapshot=before
        )
    raise ValueError("continued unresolved")


def writer():
    f = list(borderline_frames()[0])
    move = primitive(1, 7, 1, (0.0, 0.0, -0.02), 0.45)
    outcomes = {}
    for name, t, age, silent, why in (
        ("4199", 4199, 0.025, 100000000, "allowed"),
        ("4200", 4200, 0.0, 0, "deadline"),
        ("4201", 4201, 0.0, 0, "deadline"),
        ("stale", 200, 0.025001, 0, "stale_capture"),
        ("silence", 200, 0.0, 100000001, "feedback_stalled"),
        ("stance", 210, 0.0, 0, "stance"),
        ("busy", 200, 0.0, 0, "arm_busy"),
        ("old", 200, 0.0, 0, "invalid_epoch"),
    ):
        row = f[:]
        row[0] = float(t)
        row[1:3] = age, 0.0
        row[5] = 2.0 if name == "old" else 1.0
        row[7] = float(name == "busy")
        row[28] = 0.0 if name == "stance" else 15.0
        result = "allowed"
        try:
            before_write(row, move, scheduler="R1", prior=None, async_rt=True, frame_age_ns=silent)
        except (Unresolved, Withdrawn) as e:
            result = str(e)
        check(why == result, f"wrong gate {name}")
        outcomes[name] = result
    row = f[:]
    row[0] = 4200
    before_write(
        row, primitive(2, 8, 1), scheduler="R1", prior=None, async_rt=True, frame_age_ns=100000001
    )
    try:
        parse_frame(bytes(8 * 51), 34)
    except FrameError:
        outcomes["partial"] = "rejected"
    check("partial" in outcomes, "partial frame")
    a = in_flight({7: dict(send_ns=5), 8: dict(send_ns=6)}, 10, {7: 12, 8: 7}, {8: 13})
    check(a == {7: "sent_unreceived", 8: "received_unapplied"}, "wrong flight")
    return dict(votes=outcomes, in_flight=a)


def receipts():
    wire = []
    p = primitive(1, 1, 1, (0.0, 0.0, -0.02), 0.45)
    q = primitive(1, 2, 1, (0.0, 0.0, -0.02), 0.45)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "journal.db"
        j = Journal(path, "synthetic")

        def lose():
            wire.append(1)
            raise TimeoutError

        try:
            j.issue(p, owner="one", epoch=1, tick=0, send=lose)
        except TimeoutError:
            pass
        j.close()
        j = Journal(path, "synthetic")
        blocked = []
        for k in (p, q):
            try:
                j.issue(k, owner="one", epoch=1, tick=1, send=lose)
            except Unresolved:
                blocked.append(k[1])
        wrong, _ = j.reconcile([dict(id=1, event="submit", epoch=2, accepted=True)])
        check(
            wrong[0]["disposition"] == "mismatch" and blocked == [1, 2] and wire == [1], "ACK retry"
        )
        j.close()
        k = Journal(path, "fresh")

        def once():
            wire.append(2)
            return True

        calls = [k.issue(q, owner="two", epoch=1, tick=2, send=once) for _ in range(2)]
        check(calls == ["sent", "duplicate"] and wire == [1, 2], "duplicate wire")
        k.close()
        return dict(physical_starts=0, unresolved_fence=blocked, calls=calls, wire=wire)


def switched():
    cell = next(c for c in matrix("D") if c["template"] == "F4")
    m = Placement(request_for(cell), cell["rule"])
    raw = list(borderline_frames()[0])
    out = []
    for t in (1059, 1060, 1061):
        goal, v = effective(cell, t)
        p = step(m, raw, t, version=v, goal=goal)
        commit(m, p)
        check(p.goal_version == v and tuple(m._model.active_slot_b_xy) == goal, "incorrect slot")
        out.append((t, v, goal, digest(asdict(p))))
    check([x[1] for x in out] == [1, 2, 2], "shift clock")
    return out


def exercise():
    results = {
        k: [plateaus(k, b) for b in (False, True)] for k in ("original", "limit", "stall", "budget")
    }
    for k, n in (("original", 8), ("limit", 5), ("stall", 1), ("budget", 4)):
        for j, a in enumerate(results[k]):
            check(
                a["first_confirmed_tick"] == 101
                and len(a["accepted_by_sink"]) == n
                and (not j or a["transition"] >= 146),
                "wrong cap or busy history",
            )
    return dict(
        plateaus=results,
        wait={k: waiting(k) for k in ("stall", "budget")},
        withdraw=rollback(),
        gate=writer(),
        receipts=receipts(),
        slot=switched(),
    )
