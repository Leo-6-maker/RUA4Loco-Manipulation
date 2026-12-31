"""R38 NR03 pre-grasp evidence only. The first new output never reaches a writer."""

from dataclasses import asdict
from types import SimpleNamespace

from research.r36b.runtime import _Bridge
from research.r37.design import request_for
from research.r37.records import check, digest
from research.r38.camera import Camera, StudyPort
from research.r38.incident import load
from rua.harness.mobile import IDLE, MobileTask, standing

from .stance import select


def case(arm, proposed_at):
    c, _, record, s = load()
    req = request_for(c)
    policy = select(req, arm)
    n = 0

    def compare(raw, packet, phase):
        nonlocal n
        if n < 61:
            t, a, _, name, pkt = s.decisions[n]
            check(
                (t, a, name, pkt) == (raw[0], s.rows[t][1], phase, tuple(packet)), "prior mismatch"
            )
        else:
            check(tuple(packet) == IDLE, "unexpected writer")
        n += 1

    peer = SimpleNamespace(rows=s.rows, visibility_ns=s.visibility_ns, sent=s.sent, propose=compare)
    port = StudyPort(c, peer, policy)
    port.vision = Camera(c["vision_seed"])
    task = MobileTask(req, port, lambda _: _Bridge(port))

    def feed(t):
        raw = port.raw = s.rows[t][0]
        frame = port.frame = port.advance(raw)
        check(frame.audit() == record["vision"][t], "changed sensor")
        return frame.row

    for i, (t, _, _) in enumerate(s.observed[:-1]):
        check(
            task._advance(feed(t)) is None
            and n == i + 1
            and digest(port.proposals[i]) == digest(record["proposals"][i]),
            "prior changed",
        )

    def counts():
        m = policy._model
        return m.cid, m.sub_iters, m.last_cmd_tick

    before = counts()
    check(n == 61 and s.observed[-1][0] == 404 and before[0] == 1022, "wrong point")
    for t in range(404, 421) if proposed_at == 421 else (404,):
        r = feed(t)
        check(
            not standing(r)
            and task._advance(r) is None
            and counts() == before
            and not port.pending,
            "candidate consumed",
        )
        check(policy._model.aborted == (arm == "S0"), "logical refusal")
    row = feed(proposed_at)
    check(standing(row), "recovered stance not recorded")
    pkt = task.policy.step(row)
    check(
        int(pkt[0]) == (4 if arm == "S0" or proposed_at > 434 else 1)
        and pkt[1] == 1023
        and counts() == before,
        "expiry",
    )
    original = policy.shadow[0]["candidate"]
    check(list(pkt) != original and port.pending.tick == proposed_at, "reused original command")
    return dict(
        arm=arm,
        prior=61,
        invalid=404,
        suppressed=original,
        unchanged=before,
        next=asdict(port.pending),
        writes=0,
        at42=None,
    )


if __name__ == "__main__":
    import json

    print(
        json.dumps(
            [case(arm, t) for arm, t in (("S0", 421), ("S30", 421), ("S30", 434), ("S30", 435))],
            indent=2,
        )
    )
