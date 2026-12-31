"""Offline first-visit H1 descent audit. No dispatch, time changes or plant calls.

The original policy receives only locked, selected observations. Physical events
are joined afterwards. Diagnostic paths end on the first different packet or phase.
"""

import argparse
import csv
import hashlib
import io
from copy import deepcopy
from pathlib import Path

import numpy as np

from rua.harness.mobile import MobileRequest

from .. import b13_evidence, judge, payload
from .. import b13_policy as frozen
from ..b2.intake import GOAL, ROOT, digest, load, require, same
from ..b2.provider import provider
from .clocks import verify_tree

DESC = "DESCEND_GRASP"
CLOSE = "CLOSE_GRIP"
LIMIT = 6
TOL = 0.006
PUBLISHED = ROOT / "reports/r35b/b4/descent"


def _classify(iterations, error_m):
    at_limit = iterations >= LIMIT
    in_tolerance = error_m <= TOL
    if in_tolerance and at_limit:
        return "both"
    if in_tolerance:
        return "tolerance"
    return "limit" if at_limit else "other"


def _local_probe(p, row, count):
    """One isolated decision at a recorded pre-state. Never execute this packet."""
    alt = deepcopy(p)
    alt.sub_iters = count
    result, packet = frozen._decision(alt, row)
    return dict(test_iters=count, test_phase=result.phase, test_op=int(packet[0]))


def _rollback(policy, stage):
    for field in frozen.RETAIN:
        setattr(policy, field, getattr(stage, field))
    return policy


def _step(policy, row, withdrawal):
    """Mirror the local commit rule. Receiver rejection is not a local veto."""
    # In-place stepping is equivalent when a rollback is not possible.
    stage, packet = frozen._decision(deepcopy(policy) if withdrawal else policy, row)
    if not withdrawal:
        return stage, stage, packet
    require(
        packet[0] and withdrawal["request"] == packet[1] and withdrawal["epoch"] == packet[2],
        "veto identity",
    )
    return stage, _rollback(policy, stage), packet


def _chain(previous, tick, before, packet, staged):
    """Through current proposal, before the current disposition or any receiver data."""
    return hashlib.sha256(
        previous
        + tick.to_bytes(8, "little")
        + bytes.fromhex(before)
        + frozen.PACKET.pack(*packet)
        + bytes.fromhex(staged)
    ).digest()


def _first_difference(clone, start, frames, truth, veto, target):
    """Flip only whether this proposal spent an iteration.

    Assigned to EVERY descent ARM using only the committed policy state. Never
    expose the receiver outcome. Compare outputs before considering a local veto.
    No suffix replay once either the phase or packet diverges.
    """
    t, _, _, _, proposal = truth[start]
    alt = deepcopy(clone)
    alt.sub_iters += 1 if t in veto else -1
    probe = dict(
        start_tick=t,
        cid=int(proposal[1]),
        actual_spent=t not in veto,
        actual_after=clone.sub_iters,
        test_after=alt.sub_iters,
        stop="trace_end",
    )
    for k in range(start + 1, len(frames)):
        f = frames[k]
        tick = int(f[0])
        _, _, _, phase, packet = truth[k]
        candidate = deepcopy(alt) if tick in veto else alt
        count = alt.sub_iters
        next_state, output = frozen._decision(candidate, f)
        probe.update(
            end_tick=tick,
            error_mm=1000 * float(np.linalg.norm(np.asarray(f[8:11]) - target)),
            test_before=count,
            actual_phase=phase,
            actual_op=int(packet[0]),
            test_phase=next_state.phase,
            test_op=int(output[0]),
        )
        if next_state.phase != phase or frozen.PACKET.pack(*output) != frozen.PACKET.pack(*packet):
            probe["stop"] = "diverged"
            break
        alt = _rollback(alt, next_state) if tick in veto else next_state
        if alt.phase != DESC:
            probe["stop"] = "same_exit"
            break
    return probe


def _trace(s, req):
    frames = frozen._select(s)
    veto, cancel = frozen._transactions(s)
    require(cancel is None, "external cancellation not in the F1 contrast")
    p = provider(req)
    initial = frozen.initial_digest(p, req)
    chain = b""
    records, probes, rollbacks, paths = [], [], [], []
    finished = False
    target = exit_row = close_tick = None
    ordinal = 0
    for index, (row, d) in enumerate(zip(frames, s.decisions, strict=True)):
        tick = int(row[0])
        phase = p.phase
        iters, last = p.sub_iters, p.last_cmd_tick
        before = None if finished else frozen._state(p)
        # A probe changes only the iteration count by one at this state.
        # Use no event labels or future frames, and never step a probe twice.
        alt = None
        if (
            phase == DESC
            and close_tick is None
            and not row[7]
            and tick - last >= 7
            and iters in (LIMIT - 1, LIMIT)
        ):
            alt = _local_probe(p, row, LIMIT if iters < LIMIT else LIMIT - 1)
        staged, p, packet = _step(p, row, veto.get(tick))
        require(
            d[3] == staged.phase and frozen.PACKET.pack(*d[4]) == frozen.PACKET.pack(*packet),
            f"H1 mismatch tick {tick}",
        )
        op, cid = int(packet[0]), int(packet[1])
        if tick in veto:
            rollbacks.append(dict(tick=tick, request=cid, reason=veto[tick]["reason"]))
        if finished:
            continue
        staged_hash = frozen._state(staged)
        chain = _chain(chain, tick, before, packet, staged_hash)
        if target is None:
            if p.phase != DESC:
                continue
            target = np.array([*p.grasp_xy, p.grasp_z], dtype=np.float64)
        if exit_row is not None and phase != CLOSE:
            finished = True
            continue
        err = float(np.linalg.norm(np.array(row[8:11]) - target))
        is_arm = phase == DESC and op == 1
        if is_arm:
            ordinal += 1
            paths.append(_first_difference(p, index, frames, s.decisions, veto, target))
        out = dict(
            tick=tick,
            phase_in=phase,
            phase_out=staged.phase,
            phase_committed=p.phase,
            ordinal=ordinal if is_arm else None,
            cid=cid if op else None,
            op=op,
            epoch=int(row[5]),
            busy=bool(row[7]),
            active=int(row[6]),
            error_mm=err * 1000,
            iters_before=iters,
            iters_staged=staged.sub_iters,
            iters_after=p.sub_iters,
            last_before=last,
            last_staged=staged.last_cmd_tick,
            last_after=p.last_cmd_tick,
            eligible=phase == DESC and not row[7] and tick - last >= 7,
            rolled_back=tick in veto,
            reason=veto[tick]["reason"] if tick in veto else None,
            pre_sha256=before,
            staged_sha256=staged_hash,
            fsm_prefix_sha256=chain.hex(),
        )
        records.append(out)
        if alt:
            probes.append(
                dict(
                    tick=tick,
                    error_mm=err * 1000,
                    busy=bool(row[7]),
                    active=int(row[6]),
                    actual_iters=iters,
                    last_before=last,
                    actual_phase=staged.phase,
                    actual_op=op,
                    changed=alt["test_phase"] != staged.phase or alt["test_op"] != op,
                    **alt,
                )
            )
        if phase == DESC and p.phase != DESC:
            out["exit_reason"] = (
                _classify(iters, err) if out["eligible"] and p.phase == CLOSE else "other"
            )
            exit_row = out
        if close_tick is None and phase == CLOSE and op == 3 and tick not in veto:
            close_tick = tick
    return dict(
        decisions=records,
        probes=probes,
        paths=paths,
        summary=dict(
            enter_tick=records[0]["tick"] if records else None,
            exit_tick=(exit_row or {}).get("tick"),
            exit_reason=(exit_row or {}).get("exit_reason", "missing"),
            exit_error_mm=(exit_row or {}).get("error_mm"),
            exit_iters=(exit_row or {}).get("iters_before"),
            target_xyz_m=target.tolist() if target is not None else None,
            close_tick=close_tick,
            proposed=ordinal,
            selected=len(frames),
            initial_sha256=initial,
            final_sha256=frozen._state(p),
        ),
        rollbacks=rollbacks,
        agent=p.summary(),
    )


def _join(trace, session, apps, events):
    """Attach physical evidence after factual and local diagnostic predictions."""
    physical = {a["id"]: (a, e) for a, e in zip(apps, events, strict=True)}
    require(len(physical) == len(apps), "duplicate receipt")
    packets = {int(p[1]): p for *_, p in session.decisions if p[0]}
    observed = {t for t, _, _ in session.observed}
    for r in trace["decisions"]:
        cid = r["cid"]
        if cid is None:
            continue
        if r["rolled_back"]:
            require(
                cid not in physical and cid not in session.sent, "physical effect on withdrawal"
            )
            r.update(event="withdrawn")
            continue
        if cid not in physical:
            r.update(event="missing")
            continue
        app, event = physical[cid]
        reported = event if app["event"] != "busy" else dict(event, event="submit")
        require(
            cid in session.sent
            and payload.agrees(packets[cid], reported)
            and app["epoch"] == r["epoch"]
            and app["tick"] >= r["tick"]
            and app["mono_ns"] >= session.sent[cid]["send_ns"],
            "unbound receipt",
        )
        selected = (
            [
                int(f[0])
                for f, _ in session.rows
                if f[0] >= app["tick"] and f[5] == r["epoch"] and f[6] == cid
            ]
            if r["op"] == 1
            else []
        )
        first = next(iter(selected), None)
        policy_first = next((t for t in selected if t in observed), None)
        r.update(
            event=app["event"],
            rx_tick=app["tick"],
            apply_step=app["apply_step"],
            level=app["level"],
            first_selected_feed=first,
            first_selected_policy=policy_first,
        )
    arm = [r for r in trace["decisions"] if r["ordinal"]]
    for branch, result in zip(trace["paths"], arm, strict=True):
        require(branch["cid"] == result["cid"], "path identity")
        branch.update(ordinal=result["ordinal"], event=result["event"])
    trace["summary"].update(
        drive_count=sum(x.get("level") == "drive" for x in arm),
        rejected=sum(x.get("event") == "busy" for x in arm),
        withdrawn=sum(x["rolled_back"] for x in arm),
        unproved=sum(x.get("event") == "missing" or x.get("level") == "unknown" for x in arm),
    )


def replay(folder: Path):
    """Replay a sealed, ordinary F1 run. Caller must retain unscorable cases as NA."""
    folder = Path(folder).resolve()
    b13_evidence.verify_seal(folder)
    seal = digest(folder / "hashes.json")
    data = load(folder / "result.json")
    session = b13_evidence.restore(folder, data)
    require(session.task_id == folder.name, "task")
    trace = _trace(session, MobileRequest(folder.name))
    declared = load(folder / "settlement.json")["runtime"]["policy"]
    summary = trace["summary"]
    require(
        same(trace.pop("agent"), data["agent"])
        and same(trace.pop("rollbacks"), declared["rollbacks"])
        and all(summary[key] == declared[key] for key in ("initial_sha256", "final_sha256"))
        and summary["selected"] == declared["replayed"],
        "H1 state mismatch",
    )
    physics = judge.score(folder, GOAL)
    require(same(physics, data["score"]) and data["run_id"] == folder.name, "physical identity")
    _join(
        trace, session, physics["applications"], judge._read_csv(folder, "events.csv", judge.EVENTS)
    )
    require(digest(folder / "hashes.json") == seal, "changing seal")
    summary["seal"] = seal
    return trace


def _csv(items):
    fields = list(dict.fromkeys(key for row in items for key in row))
    stream = io.StringIO()
    w = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    w.writerows(items)
    return stream.getvalue().encode()


def _focus(folder, trace):
    selected = {r["tick"]: r for r in trace["decisions"]}
    feeds = {int(f[0]): f for f in frozen.FEED.iter_unpack((folder / "feed.bin").read_bytes())}
    for t in range(585, 600):
        row = selected.get(t, {})
        raw = feeds.get(t)
        rx = [r["cid"] for r in trace["decisions"] if r.get("rx_tick") == t]
        yield dict(
            run_id=folder.name,
            tick=t,
            selected=bool(row),
            raw_active=int(raw[6]) if raw else None,
            raw_busy=bool(raw[7]) if raw else None,
            tcp_m=list(raw[8:11]) if raw else None,
            rx_ids=rx,
            **{
                k: row.get(k)
                for k in (
                    "error_mm",
                    "phase_in",
                    "phase_out",
                    "cid",
                    "op",
                    "iters_before",
                    "iters_staged",
                    "iters_after",
                    "last_before",
                    "last_staged",
                    "last_after",
                    "eligible",
                )
            },
        )


def tables(root, full_path=None):
    tables = {k: [] for k in ("episodes", "actions", "paths", "probes", "focus")}
    full = []
    for _, folder, run, _ in verify_tree(root.resolve(), "B3"):
        trace = replay(folder)
        name = folder.name
        summary = trace["summary"]
        require(summary["seal"] == run["seal"], "wrong cell seal")
        rows = [dict(run_id=name, **r) for r in trace["decisions"]]
        tables["episodes"].append(
            dict(
                run_id=name,
                **summary,
                tracked=len(rows),
                tracked_sha256=hashlib.sha256(_csv(rows)).hexdigest(),
            )
        )
        tables["actions"].extend(r for r in rows if r["op"] or r["phase_in"] != r["phase_out"])
        for key in ("paths", "probes"):
            tables[key].extend(dict(run_id=name, **r) for r in trace[key])
        if name in ("b3_xr_40_2_R0", "b3_xr_40_3_R0"):
            tables["focus"].extend(_focus(folder, trace))
        if full_path:
            full.extend(rows)
    if full_path:
        require(
            not full_path.resolve().is_relative_to(root.resolve()), "no exports in original tree"
        )
        with full_path.open("xb") as out:
            out.write(_csv(full))
    return tables


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("--export", type=Path, help="new directory, default verifies public CSVs")
    p.add_argument(
        "--full",
        type=Path,
        help="new local CSV for every selected call during first descent and close",
    )
    args = p.parse_args()
    rows = tables(args.archive, args.full)
    if args.export:
        require(not args.export.resolve().is_relative_to(args.archive.resolve()), "read only")
        args.export.mkdir(parents=True, exist_ok=False)
    for key, items in rows.items():
        path = (args.export or PUBLISHED) / (key + ".csv")
        raw = _csv(items)
        if args.export:
            with path.open("xb") as fd:
                fd.write(raw)
        else:
            require(path.read_bytes() == raw, f"result mismatch {key}")
        print(key, len(items), hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
