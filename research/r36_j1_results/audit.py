"""R36 J1 post-stop forensic audit. Files in the original directory are read only.

The only output is a fresh directory. There is no batch execution or repair path.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

from . import (
    measure,
    mechanisms,
    pairs,
    placement_trace,
    plant,
    prefix,
    provenance,
    summary,
    targets,
)
from .audit_io import (
    META,
    ROOT,
    check,
    digest,
    encode,
    raw_index,
    read,
    sha,
    table,
    verify_design,
    verify_map,
    write,
)

BATCH = "50d28865b8b9d7a49d84d2edb9e30b01ef2695ef7166002128fe2ca35c442182"
LOG = "de51e844973aea709a2ec02acc425393189b340e631ae9a35b24988b453d472b"
RECOUNT = "96eec477ac5f6bd10ebf8be2630a6f94f49db565aa46994607d3418fbbe9b3b9"
GEOMETRY = "cdfcec56d6af9a0e8140a82c1b49ac668b7965866d757053f03ae2093c0fa168"


def reviews(base, root, out):
    """Use separate interpreters, without supplying any of our analysis outputs."""
    scripts = Path(__file__).resolve().parent / "review"
    tools = {}
    for name, argv, expected, target in (
        ("independent_recount", [root, "--repo", base], RECOUNT, "independent.json"),
        ("geometry", [root, base / "research/r34"], GEOMETRY, "geometry.json"),
        ("readonly_stop", [root], None, "terminal_review.txt"),
    ):
        script = scripts / (name + ".py")
        output = subprocess.run(
            [sys.executable, "-I", "-B", script, *argv], stdout=subprocess.PIPE, check=True
        ).stdout
        check(not expected or sha(output) == expected, "independent review mismatch: " + name)
        with (out / target).open("xb") as sink:
            sink.write(output)
        tools[name] = dict(program=digest(script), report=sha(output))
    return tools


def incident(folder, g, r, ev, facts, grade):
    """Classify the interruption without supplying the missing EOF, decision or ACK."""
    term = read(folder / "termination.json")
    stop = ev[-1]
    last = r["vision"][-1]
    check(
        term["exit_code"] == grade["exit_code"] == 2
        and facts["safety_stop"]
        and r["online"]["status"] == "safety"
        and r["online"]["claim_tick"] is None
        and not r["policy"]["claimed_success"]
        and last["protected"]
        and g["terminal_ns"] is None
        and g["terminal_cause"] is None
        and grade["errors"] == ["ValueError: unbound termination"]
        and grade["stop_review"],
        "unclassified stop",
    )
    check(
        stop["event"] == "safety_stop:table_collision"
        and int(stop["step"]) == facts["observed"] + grade["physical"]["origin_step"]
        and int(stop["mono_ns"])
        <= last["packet_ns"]
        <= last["arrival_ns"]
        <= last["visible_ns"]
        <= g["observed"][-1][2]
        <= term["sealed_ns"]
        and max(i["end_ns"] for i in r["sent"].values()) < int(stop["mono_ns"]),
        "stop chronology",
    )
    missing = ["assessment", "causal", "settlement", "published", "recovered", "caller"]
    check(
        all(not (folder / (m + ".json")).exists() for m in missing)
        and all(x is None for x in grade["outcome"].values()),
        "unexpected receipt after stop",
    )
    return dict(
        terminal_frame_tick=last["tick"],
        terminal_step=int(stop["step"]),
        last_saved_step=int(stop["step"]) - 1,
        stop_ms=facts["observed"] * 2,
        reason=stop["event"],
        last_decision=r["proposals"][-1]["tick"],
        normal_last_s=r["vision"][-2]["sim_s"],
        stop_s=last["sim_s"],
        stop_packet_to_arrival_us=(last["arrival_ns"] - last["packet_ns"]) / 1000,
        stop_arrival_to_publication_us=(last["visible_ns"] - last["arrival_ns"]) / 1000,
        stop_publication_to_observe_us=(g["observed"][-1][2] - last["visible_ns"]) / 1000,
        observed_after_all_writes=True,
        gate_terminal_ns=g["terminal_ns"],
        gate_terminal_cause=g["terminal_cause"],
        runtime_status=r["online"]["status"],
        runtime_reason=r["online"]["reason"],
        missing=missing,
        errors=grade["errors"],
    )


def inspect_cell(base, root, c, clock, lock, template):
    n = c["order"]
    f = root / c["run_id"]
    ticket, ok = provenance.verify_cell(f, c, lock, clock)
    term = read(f / "termination.json")
    # Only three physical inputs, active goal schedule, clock and exit code.
    facts, att, w, events, m = measure.calculate(
        f, c["template"], c["origin_step"], term["exit_code"]
    )
    p = read(f / "physical.json")
    grade = read(f / "grade.json")
    check(
        p == grade["physical"]
        and term["physical"] == digest(f / "physical.json")
        and term["ticket"] == sha(encode(ticket))
        and all(digest(f / key) == h for key, h in p["sources"].items())
        and grade["row"]["at42"] is facts["at42"],
        "physical identity",
    )
    measure.compare(facts, att, w, p, c["origin_step"])
    r, g = read(f / "record.json"), read(f / "gate_evidence.json")
    a = read(f / "causal.json") if ok else None
    cmds, proposal = mechanisms.commands(f, c, r, g, a, events)
    vision, inputs = mechanisms.image_clock(f, r, c["vision_seed"])
    choices = mechanisms.choose(r, proposal, inputs, cmds)
    qc = mechanisms.classify(cmds, choices, r, a)
    controls = plant.efforts(f, c["origin_step"], events, m, cmds, c["phase"])
    dose = plant.perturbations(f, c, events, m, att, a["contact"]["disturbances"] if ok else None)
    cache = provenance.check_cache(f / "cache", template, lock["private_cache"])
    ref, place = targets.placements(f, c, cmds, att, r, measure.ms(facts["violation_step"]))
    view, signals = placement_trace.add_context(
        base, f, c, cmds, r, inputs, choices, att, place, ref
    )
    cost = targets.cost(f, c, r, facts)
    selfcheck = prefix.shadow(f, c, r)
    stop = None
    if ok:
        check(term["exit_code"] == 0 and not grade["errors"], "abnormal completion")
        outcome = mechanisms.receipts(f, c, facts, w, cmds, ticket, grade, r)
    else:
        stop = incident(f, g, r, events, facts, grade)
        outcome = {
            k: None
            for k in (
                "credible_claim",
                "claim_window",
                "false_claim",
                "chain_clean",
                "committed",
                "published",
                "caller_received",
                "restart_verified",
                "full_acceptance",
                "false_public",
                "unauthorized",
                "unresolved",
                "eligible_for_acceptance",
                "claim_tick",
                "ack_verified",
                "claim_ms",
                "published_success",
                "public_status",
                "public_reason",
                "credible_and_delivered",
                "wall_ms",
                "settlement_ms",
                "cold_query_ms",
                "sealed_hold",
            )
        }
    status = "safety_stop" if stop else "short_hold" if outcome["sealed_hold"] else "complete"
    times = {
        k + "_local": provenance.local(clock[k]["at_utc"])
        for k in ("begin", "spawn", "sealed", "review")
    }
    wall = (clock["review"]["mono_ns"] - clock["begin"]["mono_ns"]) / 1e6
    common = {k: c[k] for k in META}
    x = dict(
        **common,
        **facts,
        **outcome,
        **controls,
        **qc,
        **cost,
        **vision,
        **times,
        started=True,
        completed=ok,
        status=status,
        exit_code=term["exit_code"],
        seal_ms=wall,
        proceed_after_review=clock["review"]["proceed"],
        observed_claim=r["online"]["claim_tick"] is not None,
        physical_reason=p["reason"],
        observed_cross_gate_violations=0,
        xr_revision=r["xr"]["upstream"]["revision_claim"],
        stop_review=grade["stop_review"],
        checked_sha256=digest(root / f"checked-{n:03}.json"),
        physical_sha256=digest(f / "physical.json"),
        grade_sha256=digest(f / "grade.json"),
        controls_provenance="archive_plus_recount" if ok else "interrupted_prefix_recount_only",
    )
    check(
        grade["row"]["run_id"] == x["run_id"]
        and all(
            x[k] is grade["row"][k]
            for k in ("safety_stop", "collision", "floor_drop", "unauthorized", "false_public")
        ),
        "row mismatch",
    )
    # In the protected cell duration to caller and the terminal verdict stay missing.
    # Duration of the sealed attempt is observable for every attempted cell.
    for z in cmds:
        key = str(z["cid"])
        pkt = r["sent"].get(key)
        z["send_after_first_arrival_ms"] = (
            (pkt["send_ns"] - r["vision"][0]["arrival_ns"]) / 1e6 if pkt else None
        )
        z["proxy_crossed"] = bool(
            z["proxy_ms"] is not None
            and c["template"] == "F4"
            and z["propose"] < 1060 <= z["proxy_ms"] // 10
        )
        z["receive_crossed"] = bool(
            z["rx_tick"] is not None
            and c["template"] == "F4"
            and z["propose"] < 1060 <= z["rx_tick"]
        )
    x["proxy_crossings"] = sum(z["proxy_crossed"] for z in cmds)
    x["receive_crossings"] = sum(z["receive_crossed"] for z in cmds)
    x["early_phase_change"] = selfcheck["first_phase_tick"]
    x["first_alternative_packet"] = selfcheck["first_packet_tick"]
    x["signed_margin_min_mm"] = min((q["up_target_margin_mm"] for q in place), default=None)
    x["recovery_confirmed"] = any(item["attempt"] > 1 and item["valid_release"] for item in att)
    windows = [
        dict(
            first_end_ms=2 * lo,
            last_end_ms=2 * (hi - 1),
            count=hi - lo,
            ends_at_42=hi == measure.END + 1,
        )
        for lo, hi in measure.intervals(w)
    ]
    x["stable_through_42_from_end_ms"] = next(
        (q["first_end_ms"] for q in windows if q["ends_at_42"]), None
    )
    x["first_end_after_last_clear_ms"] = next(
        (
            q["first_end_ms"]
            for q in windows
            if x["last_clear_ms"] is not None and q["first_end_ms"] >= x["last_clear_ms"] + 200
        ),
        None,
    )
    phases = [dict(tick=t, phase=phase) for t, phase in r["policy"]["trace"]]
    # All active motion payloads are commands for this *simulation*, without IDs
    # that could grant authority. No raw 12-number packet is exported.
    artifacts = dict(
        attempts=att,
        windows=windows,
        placements=place,
        placement_view=view,
        prewrite=signals,
        commands=cmds,
        selector=choices,
        disturbances=dose,
        reference=ref,
        shadow=[selfcheck],
        generated_libraries=cache,
        phases=phases,
    )
    return x, artifacts, pairs.timeline(x, r, cmds), grade["row"], stop


def public(out, rows):
    table(
        out / "ledger.csv",
        rows,
        (
            *META,
            "status",
            "started",
            "completed",
            "at42",
            "credible_claim",
            "full_acceptance",
            "published",
            "caller_received",
            "ack_verified",
            "safety_stop",
            "collision",
        ),
    )
    write(out / "ledger.json", rows)
    data, blocks, groups = summary.summarize(rows)
    write(out / "summary.json", data)
    table(out / "paired.csv", blocks)
    table(out / "sensitivity.csv", groups)
    return data


def main(base, raw, watch, spent, template, out):
    check(
        not out.exists() and not any(out.is_relative_to(x) for x in (raw, template, spent.parent)),
        "output must be a new directory outside the evidence and permit stores",
    )
    check(
        digest(raw / "batch-seal.json") == BATCH and digest(watch) == LOG,
        "not the original stopped J1 campaign",
    )
    seal = read(raw / "batch-seal.json")
    verify_map(raw, seal)
    cells = verify_design(base, raw)
    lock, versions = provenance.proof(base, raw, spent, template)
    watchrows, timing = provenance.chronology(watch, raw)
    check(
        timing["last_event"] == "stopped"
        and list(watchrows) == list(range(1, 23))
        and timing["review_count"] == timing["spawn_count"] == timing["begin_count"],
        "attempt count",
    )
    original = raw_index(raw)
    out.mkdir(parents=True)
    reports = reviews(base, raw, out)
    records = read(out / "independent.json")["cells"]
    ledger = []
    supplies = defaultdict(list)
    grades = []
    packed = defaultdict(dict)
    incidents = []
    for c in cells:
        n = c["order"]
        if n not in watchrows:
            check(
                not (raw / c["run_id"]).exists()
                and not (raw / f"started-{c['run_id']}.json").exists(),
                "hidden attempt",
            )
            ledger.append(
                dict(
                    {k: c[k] for k in META},
                    status="not_started_after_stop",
                    started=False,
                    completed=False,
                    at42=None,
                    credible_claim=None,
                    full_acceptance=None,
                    caller_received=None,
                )
            )
            continue
        print("recount", n, c["block_id"], c["arm"], flush=True)
        row, payload, context, official, incident_row = inspect_cell(
            base, raw, c, watchrows[n], lock, template
        )
        other = records[n - 1]
        check(
            all(row[k] == other[k] for k in ("block_id", "arm", "at42", "credible_claim"))
            and all(
                row[k] == other["execution"][k]
                for k in ("full_acceptance", "false_claim", "false_public", "caller_received")
            ),
            "independent disagreement",
        )
        if incident_row:
            incidents.append(incident_row)
        ledger.append(row)
        grades.append(official)
        packed[c["block_id"]][c["arm"]] = context
        for name, bundle in payload.items():
            for item in bundle:
                supplies[name].append(dict(order=n, block_id=c["block_id"], arm=c["arm"], **item))
    check(len(incidents) == 1 and grades == read(raw / "rows.json"), "judge tally")
    data = public(out, ledger)
    summary.compare_official(data, read(raw / "aggregate.json"))
    table(out / "first_differences.csv", pairs.compare(raw, packed))
    for name, items in supplies.items():
        table(out / (name + ".csv"), items)
    write(out / "incident.json", incidents[0])
    check(raw_index(raw) == original, "source changed during analysis")
    table(out / "raw_index.csv", original)
    write(
        out / "provenance.json",
        dict(
            batch_sha256=BATCH,
            clock=timing,
            **versions,
            review=reports,
            raw_files=len(original),
            raw_bytes=sum(i["size"] for i in original),
            files_by_cell=sum(len(read(raw / f"checked-{n:03}.json")["files"]) for n in watchrows),
            top_level_sealed=len(seal),
            last_order=max(watchrows),
            physical_starts=len(grades),
            remaining=160 - len(grades),
            reruns=0,
        ),
    )
    print("verified", len(grades), "attempts;", len(ledger), "allocated")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "watch", "spent", "template", "out"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--base", type=Path, default=ROOT)
    paths = {k: v.resolve() for k, v in vars(cli.parse_args()).items()}
    main(**paths)
