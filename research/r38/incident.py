"""NR03 read-only failure reproduction. Never runs a plant or a writer.

The session simply compares calls against already sealed records. Any attempt
to reach its command boundary at the missing decision is an error in this test.
"""

import sys
from dataclasses import asdict
from types import SimpleNamespace

from research.r35b.b13_evidence import restore
from research.r36b.runtime import _Bridge
from research.r37.design import request_for
from research.r37.provider import Placement
from research.r37.records import check, data, digest, save, sha
from rua.harness.mobile import MobileTask, standing

from .camera import Camera, StudyPort
from .design import STATE, matrix, target
from .recovery import Recovery


def load():
    g = "38R1"
    c = matrix(g)[5]
    root = target(g)
    proof = data(root / "batch-seal.json")
    check(
        not proof["complete"]
        and proof["collected"] == 6
        and sha(root / "checked-006.json") == proof["files"]["checked-006.json"],
        "not the terminal record",
    )
    last = data(root / "checked-006.json")
    p = root / c["run_id"]
    check(
        last["run_id"] == c["run_id"]
        and not last["proceed"]
        and all(sha(p / k) == h for k, h in last["files"].items()),
        "changed record",
    )
    record = data(p / "record.json")
    s = restore(p, record)
    check(
        len(s.rows) == 2411
        and len(s.observed) == 62
        and len(s.decisions) == 61
        and len(s.sent) == 22
        and not s.withdrawn
        and not s.revocation,
        "unexpected transcript",
    )
    return c, p, record, s


def replay(c, record, s, candidate, wait=False):
    req = request_for(c)
    policy = Recovery(req) if candidate else Placement(req, "stall")
    n = 0

    def compare(raw, packet, phase):
        nonlocal n
        check(n < len(s.decisions), "unexpected writer call")
        t, a, _, name, pkt = s.decisions[n]
        check((t, a, phase, tuple(packet)) == (raw[0], s.rows[t][1], name, pkt), "transcript")
        n += 1

    read = SimpleNamespace(rows=s.rows, visibility_ns=s.visibility_ns, sent=s.sent, propose=compare)
    port = StudyPort(c, read, policy)
    port.vision = Camera(c["vision_seed"])
    task = MobileTask(req, port, lambda _: _Bridge(port))

    def feed(t):
        raw = s.rows[t][0]
        port.raw = raw
        f = port.frame = port.advance(raw)
        check(f.audit() == record["vision"][t], "publication mismatch")
        return f.row

    for i, (t, a, _) in enumerate(s.observed[:-1]):
        check(a == s.rows[t][1] and s.decisions[i][0] == t, "no recorded observation")
        check(task._advance(feed(t)) is None and n == i + 1, "wrong prefix")
        check(
            digest(port.proposals[i]) == digest(record["proposals"][i]), "differs before rejection"
        )
    t = s.observed[-1][0]
    check(
        t == 404
        and task.cid == 1022
        and task.last_tick == 403
        and policy.phase == "PRE_GRASP"
        and not port.pending
        and not record["shadow"],
        "bad checkpoint",
    )
    if not wait:
        try:
            task._advance(feed(t))
        except ValueError as exc:
            check(
                str(exc) == "stance gate" and n == 61 and port.pending is not None,
                "not the prewrite gate",
            )
            return dict(
                tick=t,
                exception=str(exc),
                prior_matching=n,
                proposed=asdict(port.pending),
                recorded_as_sent=port.pending.cid in s.sent,
            )
        raise ValueError("expected decline")
    # Distinct offline hypothesis. Observe the exact no-motion-input prefix up
    # to the next valid stance, without advancing command counters. Stop at
    # the first alternate proposal. This has no physical outcome.
    for k in range(t, 460):
        row = feed(k)
        if standing(row):
            check(not port.pending and task.cid == 1022 and n == 61, "state consumed")
            packet = task.policy.step(row)
            check(packet[0] == 1 and packet[1] == 1023 and n == 61, "different opportunity")
            return dict(
                tick=k,
                elapsed_ms=(k - t) * 10,
                standing=True,
                proposal=asdict(port.pending),
                writes=0,
                physical_outcome=None,
            )
    raise ValueError("stance did not recover")


def main():
    c, p, record, s = load()
    a = replay(c, record, s, True)
    b = replay(c, record, s, False)
    check(a == b and not a["recorded_as_sent"], "different candidate failure")
    future = replay(c, record, s, True, True)
    check(future == replay(c, record, s, False, True), "different read-only alternate")
    return dict(
        run_id=c["run_id"],
        actual_method="REC",
        matched_reference="R37 stall",
        last_shared_reproduction=a,
        no_write_hypothesis=future,
        stop_sha=sha(STATE / "STOP"),
        stop_record=data(STATE / "STOP"),
        evidence=sequence(c, p, record, s),
    )


def partial(c, e):
    """Separate unscored prefix. No terminal substitution, no inferred acknowledgments."""
    import numpy as np

    from research.r35b.b13_gates import verify_gates
    from research.r36_j1_results import measure
    from research.r36_j1_results import mechanisms as h
    from research.r36b.runtime import fingerprint
    from research.r37 import seal

    reg, folder, r, s = load()
    seal.validate_row(target(c["stage"]), c, e)
    check(reg == c and not e["proceed"], "not this partial prefix")
    t = data(folder / "termination.json")
    info = data(folder / "inputs.json")
    p = data(folder / "physical.json")
    g = data(folder / "grade.json")
    check(
        t["exit_code"] == -9
        and t["physical"] == sha(folder / "physical.json")
        and p["at42"] is None
        and p == g["physical"]
        and g["stop_review"]
        and g["execution_missing"]
        and g["settlement_missing"],
        "interruption changed",
    )
    check(
        fingerprint(verify_gates(s)) == r["gate_sha256"]
        and info["cell"] == c
        and data(folder / "dispatch.json")["inputs"] == sha(folder / "inputs.json"),
        "write binding",
    )
    cmds = []
    active = [v for v in r["proposals"] if v["packet"][0]]
    for v, b in zip(active, r["ledger"], strict=True):
        pkt = v["packet"]
        op, cid, epoch = map(int, pkt[:3])
        vote = s.checks[cid]
        check(
            b["request"] == cid
            and b["state"] == vote["state"] == "sent"
            and vote["authorized"]
            and vote["locked"]
            and vote["r1"] == "allow"
            and vote["packet_sha256"] == h.sha(h.PACKET.pack(*pkt))
            and vote["latest_tick"] == s.sent[cid]["latest_tick"],
            "partial write",
        )
        cmds.append(
            dict(
                cid=cid,
                phase=v["phase"],
                epoch=epoch,
                op=h.OPS[op],
                payload=h.packet_payload(pkt),
                propose=v["tick"],
                check=vote["latest_tick"],
                advance=vote["latest_tick"] - v["tick"],
                r0=vote["r0"],
                r1=vote["r1"],
                reason=vote["reason"],
                state="sent",
                visual_src=v["source_tick"],
                sent_tick=s.sent[cid]["latest_tick"],
                rx_tick=None,
                rx=None,
                accepted=None,
                drive_ms=None,
                proxy_ms=None,
            )
        )
    check(len(cmds) == 22 and all(x["cid"] != 1023 for x in cmds), "unlogged extension")
    post = measure.states(folder)[c["origin_step"] :]
    check(
        np.array_equal(post[:, 0], np.arange(len(post)) + c["origin_step"])
        and len(post) == 12049
        and np.isfinite(post).all(),
        "partial states",
    )
    signals = measure.safety(post, [], False, -9)
    check(signals["safe"] is None and all(x[0][29] == 0 for x in s.rows), "possible alarm")
    row = {k: v for k, v in c.items() if k != "disturbances"}
    row.update(signals)
    row.update(g["outcome"])
    row.update(
        assigned=True,
        started=True,
        dispatched=True,
        finished=False,
        status="stopped",
        cost_s=e["cost_s"],
        observed=len(post),
        full_window=False,
        at42=None,
        delivered_exit42=None,
        logical_s=None,
        path_m=None,
        terminal_phase=r["policy"]["final_phase"],
        abort_reason="stance_gate_then_timeout",
        done_tick=None,
        decision_count=len(s.decisions),
        writes=len(s.sent),
        withdrawals=len(s.withdrawn),
        accepted=None,
        execution=info["E"],
        sealed_utc=e["utc"],
        dispatched_utc=data(folder / "dispatch.json")["utc"],
        checked_sha=sha(seal.checked(target(c["stage"]), c)),
        folder_digest=digest(e["files"]),
        policy_identity=digest(r["binding"]["policy"]),
        scorer_hash=sha(folder / "physical.json"),
        fork_tick=None,
        fork_source=None,
        visible_fork=False,
        sustained=False,
        disposition="interrupted_pre_grasp",
        effect_tick=None,
        real_effect_ms=None,
    )
    return dict(
        cell=c,
        folder=folder,
        record=r,
        row=row,
        cmds=cmds,
        post=post,
        attempts=[],
        packet=None,
        waves=[],
        window_intervals=[],
    )


def sequence(c, p, record, s):
    from research.r35b.b13_gates import verify_gates
    from research.r36_j1_results import measure
    from research.r36b.runtime import fingerprint
    from research.r37.design import bind_physics

    raw = measure.states(p)[c["origin_step"] :]
    last = data(p / "termination.json")
    g = data(p / "grade.json")
    phy = data(p / "physical.json")
    check(
        g["physical"] == phy
        and not (p / "events.csv").stat().st_size
        and not (p / "markers.csv").stat().st_size
        and sha(p / "physical.json") == last["physical"]
        and record["gate_sha256"] == fingerprint(verify_gates(s)),
        "headers",
    )
    try:
        bind_physics(c, p, phy)
    except KeyError as err:
        check(
            err.args == ("origin_step",) and g["errors"] == ["KeyError: 'origin_step'"],
            "join failure",
        )
    else:
        raise ValueError("unexpected binding")
    values = []
    for j in range(389, 431):
        x = s.rows[j][0]
        values.append(
            dict(
                tick=j,
                published=record["vision"][j]["source_tick"],
                observed=any(o[0] == j for o in s.observed),
                decided=any(v[0] == j for v in s.decisions),
                epoch=x[5],
                feet=int(x[28]),
                walk_busy=int(x[38]),
                speed_mm_s=x[43] * 1000,
                yaw_rate=x[41],
                settled_steps=int(x[45]),
                stance=standing(x),
            )
        )
    mark = s.observed[-1][-1]
    return dict(
        observations=len(s.observed),
        decisions=len(s.decisions),
        last_decision=s.decisions[-1][0],
        last_selected=s.observed[-1][0],
        last_sent=max(s.sent),
        latest_for_last_sent=s.sent[max(s.sent)]["latest_tick"],
        prior_sends=len(s.sent),
        gates=len(s.checks),
        receiver_events_bytes=0,
        marker_bytes=0,
        xr_child_rc=record["xr"]["child_rc"],
        online_type=record["online"]["reason"],
        execution_error=last["summary"]["execution_error"],
        exit_code=last["exit_code"],
        phys_error=phy["error"],
        join_errors=g["errors"],
        at42=phy["at42"],
        timeline=values,
        stored_task_frames=len(raw),
        last_state_ms=2 * (len(raw) - 1),
        final_feed_tick=s.rows[-1][0][0],
        stored_feedback=len(s.rows),
        first_to_last_observation_ms=(mark - s.observed[0][-1]) / 1e6,
        last_observation_to_eof_ms=(s.terminal_ns - mark) / 1e6,
        eof_to_freeze_ms=(last["sealed_ns"] - s.terminal_ns) / 1e6,
        freeze_to_join_ms=(data(p / "joining.json")["ns"] - last["sealed_ns"]) / 1e6,
        any_seen_alarm=any(bool(x[0][29]) for x in s.rows),
        any_seen_pad=bool((raw[:, 59] != 0).any()),
        continuous_a_support=bool((raw[:, 61] == 1).all()),
        prefix_safety=measure.safety(raw, [], False, -9),
    )


if __name__ == "__main__":
    result = main()
    save(sys.argv[1], result)
    print(result["last_shared_reproduction"]["exception"], result["no_write_hypothesis"]["tick"])
