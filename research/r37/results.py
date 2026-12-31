"""Offline analysis of an already closed D or V. Never dispatch, resume or write a raw file."""

from __future__ import annotations

import argparse
import math
import os
import tempfile
from pathlib import Path

from research.r35b.b13_evidence import restore
from research.r36_j1_results import measure, mechanisms
from research.r36b import evidence

from . import forensics, grade, island, join, packet, replay, retreat, seal, stats, witness
from .design import STATE, H, M, bind_physics, matrix
from .records import REPORT, canonical, check, create, csvfile, data, digest, save, sha


def tag(cell):
    return {k: cell[k] for k in ("stage", "order", "block_id", "arm", "template", "delay_ms")}


def fresh(folder, cell, entry):
    """Fresh anonymous freeze, raw-state assay and interval export before the public join."""
    origin = cell["origin_step"]
    term = data(folder / "termination.json")
    code = term["exit_code"]
    with tempfile.TemporaryDirectory(prefix="closed-") as temp:
        out = Path(temp) / "endpoint.json"
        grade.freeze_physical(
            folder, out, grade.goal_history(cell["template"]), origin, exit_code=code
        )
        check(
            sha(out) == term["physical"] == sha(folder / "physical.json"), "physical freeze changed"
        )
        physical = data(out)
    bind_physics(cell, folder, physical)
    post, events, marks, ended, alerts = measure.extract(folder, origin)
    goals = measure.goals(cell["template"])
    facts, attempts, win = measure.endpoint(post, events, goals, alerts, ended, code)
    measure.compare(facts, attempts, win, physical, origin)
    exit_row = retreat.evaluate(post, events, facts)
    packed = packet.physical_packet(post, events, cell, ended, code, alerts)
    check(entry["files"]["physical.json"] == term["physical"], "not sealed score")
    historical = data(folder / "independent.json")
    for key, answer in (
        ("facts", facts),
        ("exit", exit_row),
        ("attempts", attempts),
        ("windows", measure.intervals(win)),
    ):
        check(historical[key] == answer, "fresh freeze discrepancy " + key)
    return post, events, marks, physical, facts, attempts, win, exit_row, packed


def check_packet(p, row, attempts):
    reduced, episodes = witness.compute(p, row["template"], row.get("claim_tick"))
    for name, answer in reduced.items():
        check(answer == row[name], f"interval assay {name}: {answer} vs {row[name]}")
    for att, short in zip(attempts, episodes, strict=True):
        for a, b in (
            ("close", "close_ms"),
            ("open", "open_ms"),
            ("dual", "dual_ms"),
            ("lift", "lift_ms"),
            ("last", "last_lift_ms"),
            ("detach", "detach_ms"),
        ):
            check((None if short[a] is None else 2 * short[a]) == att[b], "episode mismatch " + b)
        check(
            short["valid"] == att["valid_release"] and short["passive"] == att["passive_rises"],
            "release or retouch",
        )


def analyze(root, c, entry, stage_ticket, config):
    folder = root / c["run_id"]
    header = tag(c)
    row = {k: v for k, v in c.items() if k != "disturbances"}
    led = dict(
        assigned=True,
        started=True,
        dispatched=(folder / "dispatch.json").exists(),
        finished=entry["proceed"],
        status=entry["status"],
        cost_s=entry["cost_s"],
        sealed_utc=entry["utc"],
        cell_hash=digest(c),
        checked_sha=sha(seal.checked(root, c)),
        folder_hash=digest(entry["files"]),
    )
    row.update(led)
    post, events, markers, p, facts, attempts, windows, ex, pack = fresh(folder, c, entry)
    row.update(facts, **ex, observed_s=facts["observed"] * 0.002)
    report = data(folder / "grade.json")
    check(
        report["physical"] == p and report["row"]["at42"] is facts["at42"],
        "settled physical mismatch",
    )
    inputs = data(folder / "inputs.json")
    identity = config["identity"][folder.name]
    check(
        inputs["cell"] == c
        and inputs["credential"] == digest(stage_ticket)
        and inputs["E"] == stage_ticket["E"]
        and inputs["Q"] == stage_ticket["Q"]
        and inputs["identity"] == identity
        and inputs["execution"] == sha(REPORT / ("execution-" + c["stage"] + ".json")),
        "unmatched execution lock",
    )
    rec = data(folder / "record.json")
    causal = data(folder / "causal.json")
    s = restore(folder, rec)
    evidence.durable(folder, s)
    full_replay = replay.replay(c, s, rec)
    check(full_replay == causal["replay"], "nonreproducible policy or receipt")
    stamp = join.prefix_terminal(s, rec, c["origin_step"])
    check(
        join.contact_audit(folder, p, c, stamp=stamp) == causal["contact"], "inconsistent exposure"
    )
    cmds = forensics.chronology(folder, c, rec, causal, events, identity)
    ticks = data(grade._ticket(folder))
    if entry["proceed"]:
        settlement = mechanisms.receipts(folder, c, facts, windows, cmds, ticks, report, rec)
    else:
        settlement = dict(report["outcome"], claim_tick=rec["online"]["claim_tick"])
    row.update(settlement)
    check_packet(pack, row, attempts)
    effort, waves = forensics.dose(folder, c, events, markers, cmds, attempts, causal)
    timing, views = mechanisms.image_clock(folder, rec, c["vision_seed"])
    choices, prefixes, scores = forensics.details(folder, c, post, rec, cmds, views, header)
    info = rec["policy"]
    row.update(
        **scores,
        **effort,
        **timing,
        identity=identity,
        controller_readback=causal["controls"]["status"],
        trigger_count=sum(w["actual_steps"] > 0 for w in waves),
        planned_disturbances=len(waves),
        total_commands=len(cmds),
        commands_sent=len(rec["sent"]),
        busy=sum(x["rx"] == "busy" for x in cmds),
        withdrawals=len(rec["withdrawn"]),
        accepted=sum(x["accepted"] for x in cmds),
        first_drive_count=sum(x["drive_ms"] is not None for x in cmds),
        proxy_count=sum(x["proxy_ms"] is not None for x in cmds),
        command_digest=digest(cmds),
        feedback_digest=digest(rec["vision"]),
        replay_digest=digest(full_replay),
        terminal=rec["terminal"]["kind"],
        rolling_end_spans=measure.intervals(windows),
        last_observed_pass=bool(windows[-1]),
        terminal_phase=info["final_phase"],
        abort_reason=info["abort_reason"] or None,
        claim_made=row["claim_tick"] is not None,
        signed_success=bool(row["full_acceptance"] and row["caller_received"])
        if row["full_acceptance"] is not None
        else None,
        recovery_decisions=info["recovery_attempts"],
        recovery_actions=info["recovery_actions"],
        changed=bool(scores["ruled_wait"] or scores["ruled_release"]),
        done_tick=info["done_tick"],
        evidence=digest(pack),
        dispatched_utc=data(folder / "dispatch.json")["utc"],
    )

    def pick(items):
        return [dict(header, **v) for v in items]

    sparse = [
        v
        for v in cmds
        if v["state"] != "sent"
        or v["rx"] == "busy"
        or v["phase"] in ("DESCEND_PLACE", "RELEASE", "RETRACT")
        or v["op"] in ("release", "cancel")
    ]
    diag = [
        dict(header, tick=d["tick"], point=d["point"], choice=d["choice"])
        for d in info["decisions"]
        if d["point"].startswith(("D3", "D2", "verify"))
    ]
    timings = forensics.timeline(rec, cmds)
    return dict(
        row=row,
        attempts=pick(attempts),
        verification=forensics.verification_points(header, rec, views, post, windows, c),
        placements=forensics.segments(folder, c, post, choices, cmds, events, header),
        commands=pick(sparse),
        decisions=diag,
        waves=pick(waves),
        choices=choices,
        prefixes=prefixes,
        packet=pack,
        clock=timings,
    )


def unstarted(c, reason):
    row = {k: v for k, v in c.items() if k != "disturbances"}
    row.update(dict.fromkeys([*stats.SIGNS, *stats.COSTS]))
    row.update(
        assigned=True,
        started=False,
        dispatched=False,
        finished=False,
        status=reason,
        cell_hash=digest(c),
    )
    return dict(row=row)


def minimal_failure(row):
    """Preserve failures which occurred before the candidate could act."""
    if not row["started"]:
        return "not_started"
    if row.get("violation") or row.get("safety_stop"):
        return "safety"
    if not row["finished"]:
        return "interruption"
    if row["at42"] is True:
        if row["delivered_exit42"] is not True:
            return "delivery_without_measured_exit"
        if row["full_acceptance"] is not True:
            return "delivery_without_acceptance"
        return "delivered"
    if row["at42"] is None:
        return "refusal_short_window" if row["status"] == "bounded_refusal" else "insufficient"
    if not row["lift"]:
        return "no_lift"
    if not row["carry"]:
        return "no_transport"
    if not row["place_reached"]:
        return "no_placement"
    reasons = [n for n in ("chain", "pad", "support", "position", "speed") if row.get("bad_" + n)]
    return "tail_" + "+".join(reasons) if reasons else "other_failure"


def derive(block, cases, root):
    names = {i["arm"]: i for i in block}
    full = {}
    for arm, c in names.items():
        part = cases[c["order"] - 1]
        if not part.get("clock"):
            continue
        raw = measure.states(root / c["run_id"])
        origin = c["origin_step"]
        full[arm] = dict(post=raw[origin:], before=raw[:origin], line=part["clock"])
    differences = []
    evidence = []
    for arm in stats.ARMS[:3]:
        p = next(i for i in block if i["arm"] == "C3")
        c = names[arm]
        a, b = cases[p["order"] - 1]["row"], cases[c["order"] - 1]["row"]
        tags = dict(
            stage=p["stage"],
            block_id=p["block_id"],
            template=p["template"],
            delay_ms=p["delay_ms"],
            comparison="C3-" + arm,
            C3=p["order"],
            comparator=c["order"],
            outcome=stats.comparison(dict(C3=a, **{arm: b}), "at42", arm)["result"],
            measured_pair=arm in full and "C3" in full,
        )
        if tags["measured_pair"]:
            out = forensics.compare(full["C3"], full[arm], tags, evidence)
            out.update(
                C3_changed=a["changed"],
                other_changed=b["changed"],
                C3_delivery_exit=a["delivered_exit42"],
                other_delivery_exit=b["delivered_exit42"],
            )
            differences.append(out)
        else:
            differences.append(tags)
    return differences, evidence


def failure_rows(records):
    out = []
    for r in records:
        label = r["category"]
        if (
            label == "delivered"
            and not r.get("changed")
            and not r.get("busy")
            and not r.get("false_claim")
        ):
            continue
        out.append(
            dict(
                tag(r),
                category=label,
                arm_changed=r.get("changed"),
                first_rule_ms=r.get("earliest_rule_ms"),
                known_delivery=r.get("at42"),
                exit42=r.get("measured_exit42"),
                credible=r.get("credible_claim"),
                full=r.get("full_acceptance"),
                observed_ms=2 * r["observed"] if "observed" in r else None,
                reason=r.get("abort_reason"),
                busy=r.get("busy"),
                phase=r.get("terminal_phase"),
                last_open_ms=r.get("last_open_ms"),
                last_detach_ms=r.get("last_detach_ms"),
                max_xy_mm=r.get("max_xy_mm"),
                tail_wrist_mm=r.get("tail_min_wrist_mm"),
            )
        )
    return out


def publish(out, cells, cases, differences, events, header, index):
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    records = [a["row"] for a in cases]
    for row in records:
        row["category"] = minimal_failure(row)
        row["primary_credit"] = int(row.get("at42") is True)
    groups = stats.blocked(records)
    csvfile(out / "assignments.csv", cells)
    csvfile(out / "ledger.csv", records)
    csvfile(out / "paired.csv", stats.paired(groups))
    csvfile(out / "contrasts.csv", list(stats.strata(groups)))
    csvfile(out / "arms.csv", list(stats.as_table(groups)))
    save(out / "summary.json", stats.summary(groups))
    csvfile(out / "first_differences.csv", differences)

    def table(name, items, fields):
        csvfile(
            out / (name + ".csv"),
            items,
            columns=None
            if items
            else ["stage", "order", "block_id", "arm", "template", "delay_ms", *fields],
        )

    table("differences_detail", events, ["event", "ms", "C3", "other"])
    table("exceptions", failure_rows(records), ["category"])
    for key, labels in {
        "verification": ["tick", "point", "choice"],
        "placements": ["placement", "real_moves", "open_ms", "first_retract_ms"],
        "attempts": ["attempt", "close_ms", "lift_ms", "open_ms"],
        "commands": ["propose", "cid", "op", "state"],
        "choices": ["tick", "action", "placement"],
        "prefixes": ["other", "matched", "first_tick", "alternative_outcome"],
        "decisions": ["tick", "point", "choice"],
        "waves": ["trigger", "kind", "actual_steps"],
    }.items():
        table(key, [row for part in cases for row in part.get(key, [])], labels)
    create(
        out / "physical.jsonl",
        b"".join(
            canonical(dict(order=c["row"]["order"], proof=c["packet"])) + b"\n"
            for c in cases
            if "packet" in c
        ),
    )
    # Include no binary contents, absolute paths, receipt text or private cache names.
    csvfile(out / "raw_index.csv", index, columns=["key", "file_sha256", "relative_name_sha256"])
    header.update(
        ledger=sha(out / "ledger.csv"),
        raw_index=sha(out / "raw_index.csv"),
        physical=sha(out / "physical.jsonl"),
        n_raw=len(index),
    )
    save(out / "stage.json", header)


def index_files(sealed):
    import hashlib
    import re

    index = []
    for path, h in sorted(sealed["files"].items()):
        encoded = hashlib.sha256(path.encode()).hexdigest()
        if not re.fullmatch(
            r"(?:[a-f0-9]{24}/)?[a-zA-Z0-9_-]+\.(?:json|jsonl|bin|sqlite|txt|log|csv)", path
        ):
            path = "local-" + encoded[:20]
        index.append(dict(key=path, file_sha256=h, relative_name_sha256=encoded))
    return index


def audit(stage, output):
    root = island.target(stage)
    cells = matrix(stage)
    check(
        not output.resolve().is_relative_to(root.parent.resolve()) and not output.exists(),
        "unsafe output",
    )
    spent = island.spent(stage)
    stop = STATE / "STOP"
    header = dict(
        stage=stage,
        M=M,
        H=H,
        assigned=len(cells),
        assignment=digest(cells),
        consumed=spent.is_file(),
    )
    index = []
    entries = []
    if spent.is_file():
        check((root / "batch-seal.json").is_file(), "no final seal; do not inspect a running batch")
        manifest = data(root / "batch-seal.json")
        full = manifest["complete"]
        check(full or stop.exists(), "unsettled batch")
        entries = seal.verify_batch(stage, require_full=full)
        ticket = data(spent)
        pre = data(root / "preflight.json")
        config = data(REPORT / ("execution-" + stage + ".json"))
        check(
            pre["M"] == ticket["M"] == M
            and pre["H"] == H
            and ticket["E"] == pre["E"]
            and ticket["Q"] == pre["Q"]
            and ticket["preflight"] == sha(root / "preflight.json")
            and ticket["matrix"] == sha(root / "assigned.json")
            and ticket["grant"] == config["grant_sha256"] == pre["grant"]
            and sha(REPORT / "acceptance" / stage / "binding.json") == pre["binding"]
            and sha(REPORT / ("execution-" + stage + ".json")) == pre["review"]
            and ticket["stage"] == manifest["stage"] == stage
            and pre["stage"] == stage,
            "foreign evidence",
        )
        index = index_files(manifest)
        costs = sorted(y["cost_s"] for y in entries)
        header.update(
            E=ticket["E"],
            Q=ticket["Q"],
            grant=ticket["grant"],
            binding=pre["binding"],
            clock=pre["clock_utc"],
            execution=pre["review"],
            session=ticket["session"],
            complete=full,
            spent=sha(spent),
            consumed_utc=ticket["utc"],
            sealed_utc=manifest["utc"],
            batch=sha(root / "batch-seal.json"),
            rows=sha(root / "rows.json"),
            ci={k: a["id"] for k, a in pre["ci"].items()},
            reserved=pre["cost"],
            p90_s=costs[math.ceil(0.9 * len(costs)) - 1] if costs else None,
            max_s=costs[-1] if costs else None,
        )
    else:
        check(not root.exists() and stop.exists(), "no closed predecessor")
        header.update(complete=False, stop=sha(stop), reason="global STOP before stage")
    if not header["complete"] and stop.exists():
        header.update(stop=sha(stop), halt=data(stop))
    cases = []
    differences = []
    alternate = []
    for c in cells:
        i = c["order"]
        if i > len(entries):
            check(not os.path.lexists(grade._ticket(root / c["run_id"])), "unindexed attempt")
            cases.append(unstarted(c, "not_started"))
        else:
            case = analyze(root, c, entries[i - 1], ticket, config)
            cases.append(case)
            print("recounted", stage, i, flush=True)
        if i % 4 == 0:
            diffs, details = derive(cells[i - 4 : i], cases, root)
            differences.extend(diffs)
            alternate.extend(details)
            for case in cases[i - 4 : i]:
                case.pop("clock", None)
    header.update(
        started=sum(x["row"]["started"] for x in cases),
        closed=sum(x["row"]["finished"] for x in cases),
    )
    if spent.is_file():
        check(
            entries == seal.verify_batch(stage, require_full=header["complete"]),
            "raw evidence changed",
        )
    publish(output, cells, cases, differences, alternate, header, index)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("D", "V"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    audit(args.stage, args.output)
