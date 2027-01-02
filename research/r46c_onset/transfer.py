"""Reproduce M V decision traces; the second pass alone sees state trajectories."""

import argparse
import csv
from pathlib import Path
from types import SimpleNamespace

from research.r46c import dynamics, finish, motion, targets
from research.r46c.archives import digest, load, require, save

from .choice import Opportunity
from .sources import check_base, m_rows


def vote(runtime, cell, session, data):
    sensor = runtime.VisionStream(cell["vision_seed"])
    frames = []
    stream = iter(zip(session.rows, session.visibility_ns, strict=True))
    choice = Opportunity()
    for saved, (tick, _, ns, _, _) in zip(data["proposals"], session.decisions, strict=True):
        for (row, arrival), visible in stream:
            obs = sensor.push(row, arrival, visible)
            require(obs.tick <= tick, "future")
            frames = [*frames[-5:], obs]
            if obs.tick == tick:
                break
        require(frames[-1].tick == tick, "missing decision frame")
        p = saved["proposal"]
        if p is None:
            continue
        d = choice.offer(SimpleNamespace(**p), frames, ns)
        if d is None:
            continue
        gate = session.checks[p["cid"]]
        return dict(
            status=d.status,
            tag_tick=choice.tag_tick,
            proposal_tick=tick,
            cid=p["cid"],
            epoch=p["epoch"],
            s1=d.s1,
            reach_mm=round(1000 * d.projection_m, 6) if d.projection_m is not None else None,
            visible_margin_us=(ns - frames[-1].visible_ns) // 1000,
            decision_state=saved["state"],
            latest_tick=gate["latest_tick"],
            gate=gate["reason"],
            authorized=int(gate["authorized"]),
        )
    return dict(status="outside", s1="outside")


def replay(d, cell):
    from research.r45 import runtime

    record = load(d / "record.json")
    require(
        record["binding"]["task_id"] == d.name
        and not record["binding"]["policy"]["fixture"]
        and digest(Path(runtime.__file__)) == record["source"],
        "runtime",
    )
    s = runtime.b13_evidence.restore(d, record)
    require(
        s.task_id == d.name and s.session_id == load(d / "binding.json")["session_id"], "binding"
    )
    checked = runtime.replay(cell, s, record)
    require(sorted(checked["rollbacks"]) == sorted(map(int, record["withdrawn"])), "rollbacks")
    return dict(
        frames=checked["source_frames"],
        decisions=checked["decisions"],
        withdrawals=len(checked["rollbacks"]),
        **vote(runtime, cell, s, record),
    )


def prior(events, on):
    k = on.get("walk_k", 10**20)
    events = [e for e in events if int(e["step"]) < k]
    return dict(
        prior_walk=sum(e["event"] == "walk" for e in events),
        prior_cancel=sum(e["event"] == "cancel" for e in events),
        prior_submit=sum(e["event"] == "submit" for e in events),
    )


def score(d, c, r, seal):
    a = dynamics.inspect(d, c)
    f = finish.grade(d, r, seal)
    t = targets.observe(d, a | dict(seal=seal)) if "walk_k" in a else {}
    motion_read = (
        motion.sample(d, a | dict(seal=seal, walk_cid=str(a["walk_cid"]))) if "walk_k" in a else {}
    )
    with (d / "events.csv").open() as z:
        history = prior(list(csv.DictReader(z)), a)
    return dict(
        xr=c["delay_ms"],
        relative=c["relative_rl_phase"],
        phase=c["phase"],
        shift=c["shift"],
        origin=c["origin_step"],
        anchor=a["status"],
        **history,
        **{
            k: a.get(k)
            for k in (
                "walk_cid",
                "walk_tick",
                "walk_k",
                "walk_pad",
                "walk_epoch",
                "walk_delay_ms",
                "walk_live_ms",
                "sl_k",
                "sl_tick",
                "sl_cid",
                "lag_ms",
                "sl_delay_ms",
                "edge_off_ms",
                "edge_off_vx",
                "edge_impact_ms",
                "edge_impact_mx",
                "edge_floor_ms",
                "edge_floor_mx",
                "edge_floor_my",
                "edge_floor_region",
                "edge_max_y_until_floor",
                "edge_x420",
                "a_relift_ms",
            )
        },
        **{k: t.get(k) for k in ("clip_x", "target_dx", "bind_ms", "error_um")},
        **{
            k: motion_read.get(k)
            for k in ("t100_base", "t100_arm", "t100_tcp", "t100_obj", "apply_bound_ms")
        },
        **{
            k: f[k]
            for k in (
                "floor_ms",
                "first_ms",
                "at42",
                "exit42",
                "accept",
                "J",
                "stage_loss",
                "phase_end",
                "abort",
            )
        },
    )


def run(root, out, only):
    check_base()
    rows = []
    for key, d, c, seal, r in m_rows(root):
        fields = replay(d, c) if only == "votes" else score(d, c, r, seal)
        rows.append(dict(**key, seal=seal, **fields))
        print(key["block"], "verified", flush=True)
    save(out, rows)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("mode", choices=["votes", "scores"])
    a = p.parse_args()
    run(a.root, a.out, a.mode)
