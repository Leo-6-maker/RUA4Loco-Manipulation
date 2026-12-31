"""B4.2. Observe actual B3 prefixes without continuing a changed rollout.

No SDK or simulator. The four voters see only an authorized ARM, its original
observation, previously published feedback, and already-written ARM history.
Receiver records and settlement are joined after all votes are frozen.
"""

import argparse
import csv
import io
import json
from bisect import bisect_right
from collections import Counter
from pathlib import Path

from rua.backends.admission import PriorArm, before_write
from rua.harness.receipts import Journal, Unresolved

from .. import b13_evidence, judge
from ..b2.intake import ORIGIN, ROOT, digest, load, require, sha
from ..b13_gates import verify_gates

HERE = ROOT / "reports/r35b/b4/votes"
MATRIX = "e4ad9d8377bc24e6de0845c5321f9d1c7b0208d80e466e9e4a17acae696e21fe"
FOCUS = "47523a6967fb7d47ace165720d8c17f4550a21d6bce3d2eac00c1915d2793d29"
VOTERS = ("common", "busy", "id_changed", "r1")


def table(rows):
    f = io.StringIO()
    writer = csv.DictWriter(f, list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return f.getvalue().encode()


def votes(proposal, row, p, prior, age):
    """Offline opinions at a snapshot. These are not authorizations to write."""
    require(p[0] == 1 and proposal[0] <= row[0], "invalid prefix")

    def check(scheduler):
        try:
            before_write(row, p, scheduler=scheduler, prior=prior, frame_age_ns=age, async_rt=True)
        except Unresolved as exc:
            return str(exc)
        return "allow"

    common = check("R0")
    full = check("R1")
    if common != "allow":
        require(full == common, "inconsistent common gate")
        return dict.fromkeys(VOTERS, common)
    return dict(
        common=common,
        busy="arm_busy" if row[7] else "allow",
        id_changed="changed" if row[6] != proposal[6] else "allow",
        r1=full,
    )


def prefix(s):
    """One pass over the actual information order. No post-hoc ACK or score."""
    require(not s.revocation and not s.fences and s.async_rt, "not an ordinary B3 prefix")
    prior = None
    cursor = -1
    out = []
    cuts = []
    for i, (tick, arrival, decided, phase, p) in enumerate(s.decisions):
        if p[0] != 1:
            continue
        cid = int(p[1])
        gate = s.checks[cid]
        require(
            gate["stage"] == "writer"
            and gate["authorized"]
            and gate["locked"]
            and gate["owner"] == s.initial_owner
            and gate["fence_ns"] is None
            and gate["gate_ns"] < s.terminal_ns,
            "not a bound write attempt",
        )
        observed = s.observed[i][2]
        obs = bisect_right(s.visibility_ns, observed) - 1
        proposed, a = s.rows[obs]
        require((int(proposed[0]), a) == (tick, arrival), "wrong proposal")
        at = gate["gate_ns"]
        end = bisect_right(s.visibility_ns, at) - 1
        require(cursor < obs <= end, "overlapping arms")
        for k in range(cursor + 1, end + 1):
            row, rx = s.rows[k]
            visible = s.visibility_ns[k]
            if prior:
                prior = prior.observe(row, rx)
            if k < obs:
                continue
            # Enumerate every distinct publication interval during the pending
            # proposal. Before the permit, this is a state diagnostic only.
            stop = at if k == end else s.visibility_ns[k + 1] - 1
            if stop < decided:
                continue
            require(0 <= stop - rx <= 100_000_000, "prefix crosses feed expiry")
            permit = stop >= gate["permit_ns"]
            callback = stop >= gate["wait_start_ns"]
            t = at if k == end else max(visible, decided)
            verdict = votes(proposed, row, p, prior, t - rx)
            seen = prior.seen_tick if prior else None
            cuts.append(
                dict(
                    run_id=s.task_id,
                    request_id=cid,
                    proposal=tick,
                    cut_tick=int(row[0]),
                    from_decision_ns=max(visible, decided) - decided,
                    to_decision_ns=stop - decided,
                    permit_overlap=int(permit),
                    callback_overlap=int(callback),
                    actual=int(k == end),
                    busy_bit=int(row[7]),
                    changed_bit=int(row[6] != proposed[6]),
                    unconfirmed=int(bool(prior and not prior.seen)),
                    **verdict,
                )
            )
        cursor = end
        require(
            (gate["prior_id"], gate["seen_tick"], gate["r0"], gate["r1"])
            == (prior.request if prior else None, seen, verdict["common"], verdict["r1"]),
            "prefix disagreement",
        )
        require(
            gate["reason"] == verdict["common" if s.scheduler == "R0" else "r1"], "factual vote"
        )
        output = dict(
            run_id=s.task_id,
            request_id=cid,
            tick=tick,
            phase=phase,
            epoch=int(p[2]),
            prior_id=gate["prior_id"],
            prior_seen=gate["prior_seen"],
            seen_tick=seen,
            proposal_busy=int(proposed[7]),
            proposal_active=int(proposed[6]),
            generated_ns=int(proposed[3]),
            arrival_ns=arrival,
            published_ns=s.visibility_ns[obs],
            observed_ns=observed,
            decision_ns=decided,
            permit_ns=gate["permit_ns"],
            callback_ns=gate["wait_start_ns"],
            gate_ns=at,
            latest_tick=int(row[0]),
            latest_generated_ns=int(row[3]),
            latest_arrival_ns=rx,
            latest_published_ns=visible,
            latest_busy=int(row[7]),
            latest_active=int(row[6]),
            scheduler=s.scheduler,
            reason=gate["reason"],
            **verdict,
        )
        out.append(output)
        if cid in s.sent:
            write = s.sent[cid]
            require(at <= write["send_ns"] <= write["end_ns"], "send chronology")
            output["send_ns"] = write["send_ns"]
            prior = PriorArm(cid, int(p[2]), int(row[0]), write_ns=write["send_ns"])
        else:
            require(cid in s.withdrawn, "unresolved send")
            output["send_ns"] = None
    return out, cuts


def join(s, arms, checked, folder, run):
    """Receiver events are factual evidence only, never inputs to prefix()."""
    receipts = judge._read_csv(folder, "events.csv", judge.EVENTS)
    events = {int(e["id"]): e for e in receipts}
    require(len(events) == len(receipts) and list(events) == list(s.sent), "receiver order")
    commands = checked["commands"]
    controls = {r["cid"]: r for r in commands}
    require([e["request_id"] for e in arms] == [c["cid"] for c in commands if c["op"] == 1], "IDs")
    raw = load(folder / "settlement.json")
    require(
        raw["forensic"]["eof"]
        and not raw["forensic"]["pending"]
        and s.terminal_cause == "EOFError"
        and run["end_ns"] > s.terminal_ns,
        "incomplete close",
    )
    prior = {}
    unseen = []
    prev = None
    by_tick = {int(f[0]): (j, f, a) for j, (f, a) in enumerate(s.rows)}
    for e in arms:
        cid = e["request_id"]
        c = controls[cid]
        app = c["application"]
        if e["send_ns"] is not None:
            ev = events[cid]
            k = int(ev["tick"])
            need = (app["event"], app["epoch"], app["step"], app["mono_ns"], app["tick"])
            require(
                need == (ev["event"], int(ev["epoch"]), int(ev["step"]), int(ev["mono_ns"]), k)
                and int(ev["step"]) == ORIGIN + 5 * k
                and app["id"] == cid
                and e["epoch"] == app["epoch"]
                and e["send_ns"] <= app["mono_ns"],
                "misattributed receiver",
            )
            require(
                (
                    app["event"] == "submit"
                    and app["apply_step"] == app["step"]
                    and app["level"] == "drive"
                )
                or (
                    app["event"] == "busy"
                    and app["apply_step"] is None
                    and app["level"] == "rejected"
                ),
                "no application evidence",
            )
        else:
            require(
                cid not in events and not app and c["rollback"],
                "withdrawn proposal produced effect",
            )
        a = app or {}
        e.update(
            event=a.get("event", "withdrawn"),
            rx_tick=a.get("tick"),
            rx_ns=a.get("mono_ns"),
            apply_step=a.get("apply_step"),
            level=c["level"],
            next_tick=c["next_decision_tick"],
            replacement=c["effective_replacement"],
        )
        old = prior.get(e["prior_id"])
        if old:
            require(old["epoch"] == e["epoch"], "old epoch")
        k = e["seen_tick"]
        seen = by_tick.get(k)
        e.update(
            prior_rx=(old or {}).get("rx_tick"),
            prior_rx_ns=(old or {}).get("rx_ns"),
            prior_apply_step=(old or {}).get("apply_step"),
            seen_generated_ns=int(seen[1][3]) if seen else None,
            seen_arrival_ns=seen[2] if seen else None,
            seen_visible_ns=s.visibility_ns[seen[0]] if seen else None,
        )
        if e["send_ns"] is not None:
            prior[cid] = e
        if prev:
            e.update(
                prev_tick=prev["tick"],
                prev_phase=prev["phase"],
                prev_event=prev["event"],
                prev_rx=prev["rx_tick"],
                prev_apply=prev["apply_step"],
                gap=e["tick"] - prev["tick"],
                arrival_minus_prev_rx_ns=e["arrival_ns"] - prev["rx_ns"] if prev["rx_ns"] else None,
            )
        if e["reason"] == "arm_busy":
            nxt = controls[c["next_id"]]
            e.update(
                next_id=nxt["cid"],
                next_proposal=nxt["proposal_tick"],
                next_phase=nxt["phase"],
                next_apply=nxt["application"]["apply_step"],
            )
        if e["r1"] == "selection_unobserved":
            require(
                old
                and old["event"] == "busy"
                and [old["request_id"], "busy"] in raw["forensic"]["rejected"],
                "missing factual rejection",
            )
            rpc = controls[old["request_id"]]["xr"]
            require(
                rpc["completion"] == "commands_sent"
                and rpc["terminal"] == "succeeded"
                and old["rx_ns"] < e["gate_ns"] < s.terminal_ns,
                "unexpected XR outcome",
            )
            unseen.append(
                dict(
                    run_id=s.task_id,
                    previous=old["request_id"],
                    request=cid,
                    rx_tick=old["rx_tick"],
                    busy_log_ns=old["rx_ns"],
                    xr_send_completion_ns=rpc["end_ns"],
                    xr_result=rpc["completion"],
                    current_gate_ns=e["gate_ns"],
                    current_drive_step=e["apply_step"],
                    authoritative_online_nack_ns=None,
                    previous_seen_tick=k,
                    receiver_audit_after_eof_ns=s.terminal_ns,
                    receiver_audit_by_child_exit_ns=run["end_ns"],
                    exact_rejection_read_ns=None,
                )
            )
        prev = e

    return unseen


def replay(raw):
    matrix = raw / "matrix_seal.json"
    require(digest(matrix) == MATRIX, "wrong B3 matrix")
    for name, value in load(matrix).items():
        require(digest(raw / name) == value, "changed input " + name)
    runs = load(raw / "runs.json")
    require(len(runs) == 24, "run count")
    arms, cuts, rejects = [], [], []
    for i, run in enumerate(runs):
        folder = raw / run["run_id"]
        checked = load(raw / f"checked-{i:02}.json")
        require(
            digest(folder / "hashes.json") == run["seal"] == checked["seal_sha256"]
            and run["run_id"] == checked["run_id"]
            and checked["validated"]
            and not checked["red_lines"]
            and not checked["unresolved"],
            "wrong run",
        )
        b13_evidence.verify_seal(folder)
        s = b13_evidence.restore(folder, load(folder / "result.json"))
        verify_gates(s)
        batch, states = prefix(s)
        rejects.extend(join(s, batch, checked, folder, run))
        arms.extend(batch)
        cuts.extend(states)
    return arms, cuts, rejects


KEYS = (
    "run_id,request_id,tick,phase,event,reason,r1,prior_id,epoch,prev_tick,prev_phase,"
    "prev_event,prev_rx,prev_apply,gap,arrival_minus_prev_rx_ns,proposal_busy,proposal_active,"
    "latest_tick,latest_busy,latest_active,prior_seen,seen_tick,rx_tick,apply_step,level,"
    "next_tick,replacement,next_id,next_proposal,next_phase,next_apply"
).split(",")


def focus(arms):
    return [
        {k: a.get(k) for k in KEYS} for a in arms if a["r1"] in {"selection_unobserved", "arm_busy"}
    ]


def fixtures():
    """Deterministic CPU examples. No inference about naturally observed frequencies."""
    old = [0] * 52
    old[0], old[1], old[2], old[4], old[5], old[6], old[14], old[28], old[45], old[51] = (
        10,
        0.1,
        0.1,
        2,
        1,
        101,
        1,
        15,
        55,
        1,
    )
    packet = (1, 103, 1, 0, 0, 0.05, 0.45, 0, 0, 0, 0, 0)
    cases = {}
    for name, active, busy, previous in (
        ("busy_unchanged", 101, 1, PriorArm(101, 1, 8, True, 9)),
        ("changed_idle", 102, 0, PriorArm(102, 1, 8)),
        ("unseen_idle", 101, 0, PriorArm(102, 1, 8)),
    ):
        frame = old.copy()
        frame[0], frame[1], frame[2], frame[6], frame[7] = 11, 0.11, 0.11, active, busy
        prior = previous.observe(old).observe(frame)
        cases[name] = dict(
            active=active,
            busy_bit=busy,
            prior=previous.request,
            seen=prior.seen,
            **votes(old, frame, packet, prior, 0),
        )
    # Identical local send completion. No upstream evidence until offline reconciliation.
    probe = (1, 102, *packet[2:])
    outcomes = {}
    for label, rx in (
        ("busy_record", [dict(id=102, epoch=1, event="busy", accepted=False)]),
        ("no_record", []),
        ("rpc_lost", []),
    ):
        ledger = Journal(":memory:", "cpu")
        try:

            def issue(p, ok, ledger=ledger):
                return ledger.issue(p, owner="cpu", epoch=1, tick=8, send=lambda: ok)

            try:
                issue(probe, label != "rpc_lost")
            except Unresolved:
                require(label == "rpc_lost", "unexpected loss")
            state = ledger.entries()[0]["state"]
            diagnostic = votes(old, old, packet, PriorArm(102, 1, 8), 0)
            if state == "unknown":
                for p in (probe, packet):
                    try:
                        issue(p, True)
                    except Unresolved:
                        continue
                    raise ValueError("unsafe retry")
            rows, extra = ledger.reconcile(rx)
            require(not extra and len(rows) == 1, "unexpected application")
            outcomes[label] = dict(
                local=state,
                session_fenced=state == "unknown",
                offline=rows[0]["disposition"],
                diagnostic_r1=diagnostic["r1"],
            )
        finally:
            ledger.close()
    return {
        "source": "artificial CPU only",
        "proposal_active": 101,
        "proposal_busy": 0,
        "cases": cases,
        "settlement": outcomes,
    }


def confusion(arms):
    known = [a for a in arms if a["event"] in {"submit", "busy"}]
    out = {}
    for v in VOTERS:

        def n(allow, event, voter=v):
            return sum((a[voter] == "allow") == allow and a["event"] == event for a in known)

        out[v] = dict(
            allow_drive=n(True, "submit"),
            miss_busy=n(True, "busy"),
            veto_drive=n(False, "submit"),
            catch_busy=n(False, "busy"),
        )
    return dict(n=len(known), excluded=len(arms) - len(known), opinions=out)


def divergences(arms):
    rows = []
    for rid in dict.fromkeys(a["run_id"] for a in arms):
        batch = [a for a in arms if a["run_id"] == rid]
        row = {"run_id": rid, "n": len(batch)}
        for v in VOTERS:
            first = next((a for a in batch if (a[v] == "allow") != (a["reason"] == "allow")), {})
            row[f"{v}_id"] = first.get("request_id")
            row[f"{v}_tick"] = first.get("tick")
        first = next((a for a in batch if len({a[v] == "allow" for v in VOTERS}) > 1), {})
        for k in ("request_id", "tick", "phase", "event", "reason", *VOTERS):
            row[k] = first.get(k)
        rows.append(row)
    return rows


def combinations(rows):
    out = {}
    for b in (0, 1):
        for c in (0, 1):
            for u in (0, 1):
                hits = [
                    r
                    for r in rows
                    if (r["busy_bit"], r["changed_bit"], r["unconfirmed"]) == (b, c, u)
                ]
                out[f"busy{b}_changed{c}_unseen{u}"] = {
                    "n": len(hits),
                    "arms": len({(h["run_id"], h["request_id"]) for h in hits}),
                    "first": hits[0] if hits else None,
                }
    return dict(n=len(rows), combinations=out)


def files(arms, cuts, rejects):
    require(len(arms) == 438 and len(rejects) == 9, "record count")
    focused = table(focus(arms))
    require(sha(focused) == FOCUS, "29-row reviewer mismatch")
    actual = [c for c in cuts if c["actual"]]
    require(len(arms) == len(actual), "missing cut")
    for a, c in zip(arms, actual, strict=True):
        require(
            (a["run_id"], a["request_id"], a["latest_tick"])
            == (c["run_id"], c["request_id"], c["cut_tick"])
            and all(a[v] == c[v] for v in VOTERS),
            "actual cut mismatch",
        )
    first = divergences(arms)
    require(len(first) == 24, "incomplete run set")
    race = [a for a in arms if a.get("gap") == 7]
    desc = [a for a in race if a["phase"] == "DESCEND_GRASP"]
    summary = dict(
        matrix_sha256=MATRIX,
        focus_sha256=FOCUS,
        arms=len(arms),
        focus=len(focus(arms)),
        rejected_previous=len(rejects),
        adjacent=sum(bool(a.get("gap")) for a in arms),
        gap7=dict(
            n=len(race),
            events=Counter(a["event"] for a in race),
            phases=Counter(a["phase"] for a in race),
            descend=len(desc),
            same_tick_rx=sum(a["prior_rx"] == a["tick"] for a in race),
            first_selection_next=sum(a["seen_tick"] == a["tick"] + 1 for a in race),
            r1_veto=sum(a["r1"] == "arm_busy" for a in race),
        ),
        actual=confusion(arms),
        xr40_r0=confusion([a for a in arms if "_xr_40_" in a["run_id"] and a["scheduler"] == "R0"]),
        first_differences=sum(bool(r["request_id"]) for r in first),
        after_decision=combinations(cuts),
        after_permit=combinations([c for c in cuts if c["permit_overlap"]]),
        after_callback=combinations([c for c in cuts if c["callback_overlap"]]),
        at_gate=combinations(actual),
    )

    def encode(value):
        return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()

    return {
        "arms.csv": table(arms),
        "cuts.csv": table(cuts),
        "focus.csv": focused,
        "rejected.csv": table(rejects),
        "first.csv": table(first),
        "summary.json": encode(summary),
        "artificial.json": encode(fixtures()),
    }


def read_rows(path):
    def scalar(s):
        if s and s.removeprefix("-").isdigit():
            return int(s)
        return {"": None, "True": True, "False": False}.get(s, s)

    with path.open(newline="") as f:
        return [{k: scalar(v) for k, v in row.items()} for row in csv.DictReader(f)]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--raw", type=Path, help="read-only original B3 archive")
    p.add_argument("--export", type=Path, help="new directory only")
    args = p.parse_args()
    require(not args.export or args.raw, "export requires original archive")
    evidence = (
        replay(args.raw)
        if args.raw
        else [read_rows(HERE / name) for name in ("arms.csv", "cuts.csv", "rejected.csv")]
    )
    bundle = files(*evidence)
    if args.export:
        args.export.mkdir(parents=True)
    for name, data in bundle.items():
        if args.export:
            with (args.export / name).open("xb") as dst:
                dst.write(data)
        else:
            require(data == (HERE / name).read_bytes(), "recount mismatch " + name)
    print(
        "B4.2",
        "archive" if args.raw else "compact recount",
        json.loads(bundle["summary.json"])["actual"],
    )


if __name__ == "__main__":
    main()
