"""Two independent passes: pre-write proposals, then read-only historical V evidence."""

import argparse
import csv
import json
from pathlib import Path

from research.r46c import motion, targets
from research.r46c.anchors import anchors
from research.r46c.archives import digest, load, require, save
from research.r46c.onset import TICK, read_at

from .prefix import PACK, checkpoint
from .sources import g2_rows, panel, sha


def payload(p):
    return dict(
        op=int(p[0]),
        cid=int(p[1]),
        epoch=int(p[2]),
        vx=p[3],
        vy=p[4],
        yaw_rate=p[5],
        duration=p[6],
        grip=p[7],
        r0=p[9],
        r1=p[10],
        r2=p[11],
        struct_sha256=sha(PACK.pack(*p)),
        journal_sha256=sha(json.dumps(list(p), allow_nan=False).encode()),
    )


def proposals(k, d, c):
    _, _, v, f, decision, snapshot, i, j, tag = checkpoint(d, c)
    p = v.model._pending[0]
    cid, epoch, tick = v.pending
    ns, pending, permit, start, end, gate = v.clock
    raw = [
        dict(
            block=k["block"],
            tick=q.tick,
            source=q.source_tick,
            age_ms=round(q.vision_age_ms, 6),
            published_before_decision_ns=ns - q.visible_ns,
            ego_x=q.row[15],
            tcp_x=q.row[8],
            reach_mm=1000 * (q.row[8] - q.row[15]),
            epoch=int(q.row[5]),
            active=int(q.row[6]),
            busy=int(q.row[7]),
        )
        for q in v.window
    ]
    key = dict(
        **k,
        xr=c["delay_ms"],
        relative=c["relative_rl_phase"],
        tag_tick=tag,
        proposal_tick=tick,
        cid=cid,
        epoch=epoch,
        version=p.goal_version,
        phase=p.phase,
        prefix_decisions=j,
        prior_sends=sum(a[4] == "sent" for a in v.prior),
        withdrawals=sum(a[4] == "withdrawn" for a in v.prior),
        prior_id=v.authority[-2],
        prior_seen_tick=v.authority[-1],
        visible=i,
        gate_tick=int(v.authority[4]),
        queued_rows=len(v.queued),
        pending_after_ns=pending - ns,
        permit_after_ns=permit - ns,
        delay_ns=end - start,
        gate_after_ns=gate - ns,
        tape_sha256=v.sensor.tape_sha256,
        snapshot_sha256=snapshot,
        reach_mm=decision.projection_m * 1000,
        s1=decision.s1,
        mapped="F" if decision.action("S1") == decision.f else "V",
        changed_slots=",".join(
            str(idx)
            for idx, (a, b) in enumerate(zip(decision.v, decision.f, strict=True))
            if a != b
        ),
        changed_elsewhere=0,
    )
    pairs = [
        dict(block=k["block"], candidate=arm, **payload(obj.model._pending[0].packet))
        for arm, obj in [("V", v), ("F", f)]
    ]
    return key, raw, pairs


def verify_exit(terminal, session, record, markers):
    require(
        session.terminal_cause == "EOFError"
        and record["terminal"]
        == dict(
            kind="eof",
            task_id=session.task_id,
            session_id=session.session_id,
            cause=session.terminal_cause,
            terminal_ns=session.terminal_ns,
        )
        and record["export_ns"] >= session.terminal_ns >= session.visibility_ns[-1]
        and terminal["exit_code"] == terminal["summary"]["exit_code"] == 0
        and markers[-1].startswith("END,")
        and markers[-1].endswith(",simulation_end")
        and sum(m.startswith("END,") for m in markers) == 1,
        "exit",
    )


def check_wire(packets, events, origin):
    """Compare every ordered accepted/denied packet, not just request IDs."""
    epoch = 1
    grip = None
    prev = None
    for (p, send), e in zip(packets, events, strict=True):
        op, cid = p[:2]
        expected = {
            1: ("submit", "busy"),
            2: ("cancel",),
            3: ("grip",),
            4: ("release",),
            5: ("walk",),
        }
        require(
            op in expected
            and e["event"] in expected[op]
            and int(e["id"]) == cid
            and (prev is None or cid > prev)
            and p[2] == epoch,
            "order/op",
        )
        prev = cid
        epoch += int(op in (2, 4))
        k = int(e["step"])
        require(
            int(e["epoch"]) == epoch
            and k == origin + int(e["tick"]) * 5
            and abs(float(e["sim_time"]) - 0.002 * k) < 1.0e-7
            and int(e["mono_ns"]) >= send["send_ns"],
            "receipt",
        )
        require(
            all(
                abs(float(e[f]) - x) <= 1e-9
                for f, x in zip(("dx", "dy", "dz", "dur"), p[3:7], strict=True)
            ),
            "payload",
        )
        if op == 3:
            grip = p[7]
        target = 0 if op in (2, 4) or e["event"] == "busy" else grip
        require(target is not None and abs(float(e["grip"]) - target) < 1e-9, "gripper")


def original(d, c, h):
    from research.r44 import runtime as rt

    for file in ("termination.json", "markers.csv", "receipts.sqlite"):
        require(digest(d / file) == load(d / "hashes.json")[file], "seal")
    rec = load(d / "record.json")
    s = rt.b13_evidence.restore(d, rec)
    gates = rt.verify_gates(s)
    require(rt.fingerprint(gates) == rec["gate_sha256"] and not gates["unknown"], "gates")
    rt.journal(s, gates)
    rt.evidence.durable(d, s)
    exit_record = load(d / "termination.json")
    verify_exit(exit_record, s, rec, (d / "markers.csv").read_text().splitlines())
    audit = rt.tail.audit(d, phase=c["phase"], origin=c["origin_step"])
    require(audit["status"] == "verified" and audit["fields_verified"] is True, "feed")
    apps = rt.evidence.command_chain(d, s, c["origin_step"], phase=c["phase"])
    with (d / "events.csv").open() as e:
        events = list(csv.DictReader(e))
    sent = [(p, s.sent[p[1]]) for *_, p in s.decisions if p[0] and p[1] in s.sent]
    check_wire(sent, events, c["origin_step"])
    with (d / "states.bin").open("rb") as raw, (d / "ticks.bin").open("rb") as ticks:
        a = anchors(c, rec, events, raw, ticks)
        goal = read_at(ticks, TICK, a["walk_drive"] - 1)[9:12]
    cid = a["walk_cid"]
    idx = next(i for i, p in enumerate(apps) if p["cid"] == cid)
    drive = audit["first_drive"][idx]
    require(
        drive["id"] == cid
        and drive["proxy_step"] == a["walk_infer_k"]
        and drive["first_drive_step"] is None,
        "inference proxy",
    )
    packet, sent_at = sent[idx]
    g = s.checks[cid]
    require(g["gate_ns"] <= sent_at["send_ns"] <= sent_at["end_ns"], "wall")
    snapshot = a | dict(seal=h, walk_cid=str(cid))
    t = targets.observe(d, snapshot)
    x = motion.sample(d, snapshot)
    ref_ms = 10 * a["walk_tick"]
    return dict(
        events=len(events),
        withdrawn=len(s.withdrawn),
        busy=sum(e["event"] == "busy" for e in events),
        proposals=gates["count"],
        final_cause=s.terminal_cause,
        exit_code=exit_record["exit_code"],
        worker_exit=rec["xr"]["child_rc"],
        feed_frames=audit["frames"],
        cid=cid,
        packet_sha256=sha(PACK.pack(*packet)),
        proposal_tick=a["proposal"],
        permit_to_send_ns=sent_at["send_ns"] - g["permit_ns"],
        send_to_rx_ns=int(events[idx]["mono_ns"]) - sent_at["send_ns"],
        accepted_ms=ref_ms,
        receipt_k=a["walk_k"],
        drive_index=a["walk_drive"],
        first_infer_ms=ref_ms + a["walk_delay_ms"],
        rl_delay_ms=a["walk_delay_ms"],
        enqueue_ms=None,
        driver_ms=drive["first_drive_step"],
        apply_earliest_ms=ref_ms + x["apply_bound_ms"],
        live_ms=a["walk_live_ms"],
        next_event=events[idx + 1]["event"],
        next_id=events[idx + 1]["id"],
        replace_ms=ref_ms + a["walk_live_ms"],
        sl_ms=10 * a["sl_tick"],
        nominal_mm=x["nominal_mm"],
        old_y_mm=1000 * goal[1],
        old_z_mm=1000 * goal[2],
        **t,
    )


def run(root, dest, mode):
    proofs, visible, pairs, audit = [], [], [], []
    for plan, (k, d, c, h, _) in zip(panel(), g2_rows(root), strict=True):
        print(k["block"], mode, flush=True)
        key = dict(**k, seal=h)
        if mode == "cut":
            p, v, f = proposals(key, d, c)
            require(
                (p["block"], p["s1"], p["relative"], p["xr"])
                == (plan["source"], plan["s1"], plan["relative"], plan["xr_ms"]),
                "source",
            )
            proofs.append(p)
            visible.extend(v)
            pairs.extend(f)
        else:
            audit.append(dict(**key, **original(d, c, h)))
    if mode == "cut":
        save(dest / "prefix_check.csv", proofs)
        save(dest / "visible.csv", visible)
        save(dest / "candidate_mapping.csv", pairs)
    else:
        save(dest / "v_clock.csv", audit)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("mode", choices=["cut", "observed"])
    a = p.parse_args()
    run(a.root, a.dest, a.mode)
