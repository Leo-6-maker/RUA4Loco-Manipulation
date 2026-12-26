"""Rebuild command and observation clocks independently of the R7 display archive."""

from pathlib import Path

import numpy as np
from r7_audit import identity, sealed
from r7_common import R6, digest, lines, read, require, rows, sha
from r7_effect import measure, verify_legacy
from r7_exit import examine
from r7_history import hand, independent, reconstruct
from r7_signals import scan_header
from r8_campaign import PREVIOUS, anchor, save, stage, table


def audit():
    sums = {}
    for v in (PREVIOUS / "SHA256SUMS.txt").read_text().splitlines():
        h, k = v.split("  ", 1)
        p = PREVIOUS / k
        require(
            p.resolve().is_relative_to(PREVIOUS.resolve())
            and not p.is_symlink()
            and k not in sums
            and sha(p) == h,
            k,
        )
        sums[k] = h
    require(
        len(sums) == 251
        and set(sums)
        == {
            str(p.relative_to(PREVIOUS))
            for p in PREVIOUS.rglob("*")
            if p.is_file() and p != PREVIOUS / "SHA256SUMS.txt"
        },
        "R7 seal",
    )
    state = read(PREVIOUS / "state.json")
    require(
        state["ledger"] == digest(lines(PREVIOUS / "ledger.jsonl"))
        and state["pending"] == []
        and state["gates"]["Z0"] == "CLOSED_OFFLINE",
        "prior",
    )
    r6, ev = sealed()
    require(len(r6) == 1935, "R6")
    old = read(next(PREVIOUS.glob("A0/*/identity.json")))
    now = identity(next((R6 / "runs").glob("*9b4a5c2a")))
    for k, v in now.items():
        if k not in ("groups", "runs"):
            require(v == old[k], k)
    records = table(Path("reports/SYS0_R7/reconciliation.csv"))
    native = [x for x in records if x["source"] == "R6_NATIVE"]
    require(len(native) == len({x["process"] for x in native}) == 22, "R6 identity")
    for x in native:
        require(sha(R6 / "runs" / x["run"] / "hashes.json") == x["sha256"], x["run"])
    return dict(
        **anchor(),
        r7_files=len(sums),
        r6_files=len(r6),
        r6_starts=22,
        binary=now["binary"],
        installed=len(now["installed"]),
        dependencies=now["dependencies"],
        sources=native,
    ), ev


def streams():
    for slot in ("W0-02", "W0-03", "W0-04"):
        src = R6 / "slots" / slot
        d = R6 / "runs" / read(src / "native.json")["run"]
        for p, h in read(d / "hashes.json").items():
            require(sha(d / p) == h, p)
        raw = lines(d / "ros.jsonl")
        handmap = hand(d)
        require(np.array_equal(handmap[:, 8:10], handmap[:, 179:181]), "encoder")
        yield slot, d, raw, handmap, list(reconstruct(d.name, raw, handmap))


def timeline():
    events = []
    for slot, d, raw, h, traces in streams():
        src = R6 / "slots" / slot
        for j, a in enumerate(traces):
            w = a.watch
            nxt = traces[j + 1] if j < 2 else None
            end = a.frames[-1].row
            require(w.block is None and w.ack.row == a.ack_row and w.motion and w.single, "packet")
            if nxt:
                require(nxt.ack_row == end + 1 and h[end + 1, 6] != h[end, 6], "intervening drive")
            prior = a.prior.row
            i = a.p_row
            passed, dwell = verify_legacy(a, read(src / "review/result.json")["hand"][j])
            accepted = w.ack.row
            # Physical travel is measured on joint positions, not mailbox echoes.
            goal = w.goal
            valid = (abs(h[:, 6] - goal) < 1e-9) & (abs(h[:, 7] - 0.001048 - 2 * goal) <= 0.002)
            start = i
            while start > accepted and valid[start - 1]:
                start -= 1
            first = next(k for k in range(start, i + 1) if h[k, 1] - h[start, 1] >= 0.15 - 1e-9)
            travel = 1000 * (h[i, 41:43] - h[prior, 41:43])
            point = dict(
                slot=slot,
                episode=d.name,
                seq=j + 1,
                action=["open", "close", "reopen"][j],
                intent_s=read(src / "intent.json")["claim"],
                subintent="UNOBSERVED",
                issue_start_s=a.issued,
                issue_logged_s=a.logged,
                store_exact_s="UNKNOWN",
                prior=prior,
                received_row=accepted,
                received_s=h[accepted, 0],
                accepted_sim=h[accepted, 1],
                applied_row=accepted,
                drive_mm=1000 * h[accepted, 6],
                callback_s=a.seen,
                motion_row=w.motion.row,
                motion_sim=w.motion.sim,
                entry_row=w.single.row,
                entry_sim=w.single.sim,
                P_entry=start,
                P150_row=first,
                P150_sim=h[first, 1],
                P_row=i,
                P_wall_s=a.done,
                P_sim=h[i, 1],
                P_OK=passed,
                dwell_ms=dwell,
                P_lag_ms=1000 * (a.done - h[first, 0]),
                next_issue_s=nxt.issued if nxt else "NA",
                gap_us=1e6 * (nxt.issued - a.done) if nxt else "NA",
                next_drive_row=nxt.ack_row if nxt else "NA",
                next_drive_sim=h[end + 1, 1] if nxt else "NA",
                next_drive_mono=h[end + 1, 0] if nxt else "NA",
                external_decision="NONE_INSIDE_MACRO",
                decision_upper_exclusive_s=a.stop,
                last_score=end,
                last_score_s=h[end, 0],
                last_score_sim=h[end, 1],
                next_stop=a.cutoff,
                end_s=next(t for t, k, v in raw if k == "phase" and v == "end"),
                initial_mm=1000 * h[prior, 7],
                measured_mm=1000 * h[i, 7],
                left_signed_mm=travel[0],
                right_signed_mm=travel[1],
                left_q_mm=1000 * h[i, 41],
                right_q_mm=1000 * h[i, 42],
                pad_contacts=int(max(h[prior : end + 1, 11])),
                sample_gap_max_ms=np.diff(h[prior : end + 1, 1]).max() * 1000,
                report_align_ms=(a.done - h[i, 0]) * 1000,
                mono_source="ros.jsonl and hand.map[0]",
                sim_source="hand.map[1]",
                tick_ms=2,
                wall_resolution_ns=1,
            )
            events.append(point)
    return events


def a0():
    with stage("A0") as (out, res):
        info, ev = audit()
        save(out / "provenance.json", info)
        rows(out / "timeline.csv", timeline())
        save(
            out / "exits.json",
            [examine(e) for e in ev if e["kind"] == "finish" and e["slot"] in ("R0-06", "R0-08")],
        )
        res.append("R6 history only, 22 starts, 3 macros, 9 commands")


def h1():
    with stage("H1", ["H0"]) as (out, res):
        scores = []
        for slot, d, _raw, h, traces in streams():
            for a in traces:
                j = a.seq
                t = independent(
                    out / f"{slot}-{j}", h, a.prior.row, a.frames[-1].row + 1, a.watch.goal
                )
                hdr = scan_header(
                    h[a.prior.row, :16], [(p.row, h[p.row, :16]) for p in a.frames], j, a.watch.goal
                )
                require(
                    hdr["header_S"] == a.watch.single.row
                    and hdr["header_T"] == getattr(a.watch.stable, "row", None),
                    "visibility",
                )
                for judge in ("P150", "S", "T"):
                    b = measure(a, t, judge, dict(slot=slot, episode=d.name, seq=j))
                    needed = 150 if judge == "P150" else (0 if judge == "S" else 200)
                    i = next(
                        (
                            i
                            for i, v in enumerate(t["valid"])
                            if v and t["sampled_ms"][i] >= needed - 1e-6
                        ),
                        None,
                    )
                    b.update(
                        first_physical_row=i + a.prior.row if i is not None else "NA",
                        declaration_minus_physical_ms=1000
                        * (b["declared_s"] - h[i + a.prior.row, 0])
                        if i is not None and b["declaration"] == "REPORTED"
                        else "NA",
                        independent_channel="NOT_OBSERVABLE",
                        online_permission=False,
                    )
                    scores.append(b)
        rows(out / "paired_verdicts.csv", scores)
        res.append("R6 replay, 27 declarations or censored rows. C NOT_OBSERVABLE")


if __name__ == "__main__":
    import sys

    {"A0": a0, "H1": h1}[sys.argv[1]]()
