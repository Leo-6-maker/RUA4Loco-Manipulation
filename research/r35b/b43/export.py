"""Closeout projection and read-only raw recheck. No launch path."""

import argparse
import csv
import io
import json
import struct
from pathlib import Path

from ..b2.intake import ORIGIN, ROOT, digest, load, require, same
from ..b4 import adjudicate, contact, execute
from ..b4.phase import allocations

REPORT = ROOT / "reports/r35b/b43"
AUTH = "1062d79f5798dec73450c3deec13bd92ff2090ca"
VERSION = "2c52ee9cc497a9d0621127186257e615303c8f1a"
HANDOFF = "e7181168e63d6c7fb11ddb7f6ba794f19504b99d"
GRANT = "efc67d85bbc47cfc37d7f1eb18207119d9d802636987be2cf5f10bb231bdca76"


def csv_data(rows):
    stream = io.StringIO()
    w = csv.DictWriter(stream, list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return stream.getvalue().encode()


def encode(value):
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
            default=lambda x: x.item(),
        ).encode()
        + b"\n"
    )


def clocks(folder, r):
    m = r["treatment"]
    t = m.get("target") or {}
    tick = t.get("tick")
    if tick is None:
        return {}
    cmd = next(c for c in r["commands"] if c["cid"] == t["cid"])
    app = cmd["application"] or {}
    rec = next(iter(r["transport_evidence"]["target"]), {})
    feed = {
        int(f[0]): f
        for f in struct.iter_unpack("<52dQ", (folder / "feed.bin").read_bytes())
        if not f[29]
    }
    selected = list(csv.DictReader((folder / "decisions.csv").read_text().splitlines()))
    selected = [int(d["tick"]) for d in selected]
    nxt = next((u for u in selected if u > tick), None)
    threshold = tick + 7
    g = cmd["vote"]
    return dict(
        cid=t["cid"],
        proposal=tick,
        proposal_generated_ns=int(feed[tick][3]),
        arrival_ns=cmd["proposal_arrival_ns"],
        visible_ns=cmd["proposal_visible_ns"],
        observed_ns=cmd["observation_ns"],
        decision_ns=cmd["decision_ns"],
        wait_ms=(rec["release_ns"] - rec["enter_ns"]) / 1e6 if rec else None,
        release_tick=rec.get("release_tick"),
        release_ns=rec.get("release_ns"),
        write_check=g["latest_tick"],
        gate_ns=g["gate_ns"],
        send_ns=(cmd["send"] or {}).get("send_ns"),
        rx=app.get("tick"),
        rx_ns=app.get("mono_ns"),
        event=app.get("event"),
        drive=app.get("apply_step"),
        selected_feedback=t.get("first_selected_feed"),
        selected_policy=t.get("first_selected_policy"),
        selected_visible_ns=m.get("selected_visible_ns"),
        next_decision=nxt,
        in_wait_visible_skipped=sum(
            rec["enter_ns"] <= ns <= rec["release_ns"] and u not in selected
            for u, ns in zip(feed, r["_visible"], strict=True)
        )
        if rec
        else None,
        seventh_available=threshold in feed,
        seventh_chosen=threshold in selected,
        seventh_published_ns=dict(zip(feed, r["_visible"], strict=True)).get(threshold),
        seventh_busy=int(feed[threshold][7]) if threshold in feed else None,
        seventh_active=int(feed[threshold][6]) if threshold in feed else None,
        xr_return_ns=(cmd["xr"] or {}).get("end_ns"),
        first_after_gap=(m.get("first_decision_at_or_after_gap") or {}).get("tick"),
        next_eligible=(m.get("first_eligible") or {}).get("tick"),
    )


def details(folder, r):
    m = r["treatment"]
    c = r.get("contact", {})
    d = r.get("descent", {})
    k = r.get("clocks", {})
    v = m.get("first_proposal") or {}
    a = v.get("receipt") or {}
    s = next((x for x in c.get("samples", []) if x["event"] == "first_dual"), {})
    rows = load(folder / "gate_evidence.json")
    t = clocks(folder, dict(r, _visible=rows["visibility_ns"]))
    claim = contact.window(contact.states(folder), k.get("claim"))
    nxt = next((x for x in r["commands"] if x["cid"] == v.get("cid")), {})
    end = r["transport_evidence"]
    return dict(
        **t,
        first_new=v.get("tick"),
        first_new_cid=v.get("cid"),
        first_new_op=v.get("op"),
        first_new_phase=v.get("phase"),
        first_new_busy=v.get("busy"),
        prewrite_busy=v.get("latest_busy"),
        next_vote=v.get("vote"),
        next_event=a.get("event"),
        next_state=v.get("state"),
        rollback=bool(nxt.get("rollback")) if nxt else None,
        replacement_id=nxt.get("next_id") if nxt.get("effective_replacement") else None,
        later_descent=(m.get("first_new_descent") or {}).get("tick"),
        race=m.get("old_idle_then_busy"),
        descent_arms=d.get("proposed"),
        drives=d.get("drive_count"),
        descent_busy=d.get("rejected"),
        descent_undo=d.get("withdrawn"),
        exit_reason=d.get("exit_reason"),
        exit_tick=d.get("exit_tick"),
        exit_iters=d.get("exit_iters"),
        exit_mm=d.get("exit_error_mm"),
        close_step=c.get("close_step"),
        close_gap_ms=c.get("close_interval_ms"),
        first_single=c.get("first_single_step"),
        dual_step=c.get("dual_step"),
        dual_error_mm=c.get("dual_error_mm"),
        over_6mm=c.get("over_6mm"),
        dual_busy=c.get("dual_busy"),
        support=s.get("support"),
        dual_speed_mm_s=c.get("dual_tcp_speed_mm_s"),
        dual_ms=c.get("continuous_dual_ms"),
        drift_mm=c.get("local_excursion_mm"),
        first_air=c.get("first_air_step"),
        lift=c.get("first_lift_step"),
        open_step=c.get("open_step"),
        release_step=c.get("release_pad_loss_step"),
        drop_step=c.get("no_pads_after_dual_before_open_step"),
        first_window_end=k.get("window_end"),
        verify_ms=k.get("verify_ms"),
        claim_tick=r["claim_tick"],
        slack_ms=r.get("slack_ms"),
        claim_window=claim["passed"] if claim else None,
        early_claim=not claim["passed"] if claim else None,
        claim_xy_mm=claim["xy_mm"] if claim else None,
        at42_xy_mm=(c.get("at42") or {}).get("xy_mm"),
        claim_ns=k.get("claim_ns"),
        eof_ns=k.get("eof_ns"),
        collect_start_ns=end["collect_start_ns"],
        collect_return_ns=end["collect_return_ns"],
        commit_ns=k.get("commit_ns"),
        caller_receipt_ns=k.get("caller_receipt_ns"),
        terminal=r["status"],
        terminal_reason=r["reason"],
        safety_stop=r["safety_stop"],
        task_path_m=r["base_path_m"],
        at42=r["physical_window_42"],
        verified_claim42=r["credible_on_time_claim"],
        full=r["full_acceptance"],
        false_public="false_verified" in r["red_lines"],
        busy=r["terminal_busy_count"],
        withdrawals=r["withdrawals"],
        replacements=r["effective_replacements"],
        late=len(r["late_actions"]),
        unresolved=r["unresolved"],
        red_lines="|".join(r["red_lines"]),
        evidence_sha256=r["seal_sha256"],
    )


def pairing(p, rows):
    a, b = (rows[n] for n in p["runs"])
    status = [x["status"] for x in (a, b)]
    if all(s in ("achieved", "deviated") for s in status):
        level = ["both_hit", "one_miss", "both_miss"][status.count("deviated")]
    else:
        level = (
            "absent"
            if "absent" in status
            else "withdrawn"
            if "withdrawn" in status
            else "insufficient"
        )
    c = p.get("comparison", {})
    first = (c.get("streams", {}).get("states") or {}).get("first") or {}
    return dict(
        axis=p["comparison_axis"],
        left=a["run_id"],
        right=b["run_id"],
        attainment=level,
        left_actual=a.get("actual"),
        right_actual=b.get("actual"),
        prefix=p["status"],
        first_state_step=first.get("row"),
        first_state_field=first.get("field"),
        different_streams="|".join(k for k, v in c.get("streams", {}).items() if not v["equal"]),
        same_state=p.get("same_state_comparison"),
        action_change=c.get("action_changed"),
        discrete_change=c.get("discrete_changed"),
        unchanged=p.get("unchanged_chain"),
        phase_prediction_rejected=p.get("phase_prediction_rejected"),
        **{"delta_" + k: v for k, v in (p["delta_second_minus_first"] or {}).items()},
    )


def export(root, review, deep=False):
    ctx = execute.locked()
    ctx["review"] = load(review / "review.json")
    execute.validate(ctx, ctx["review"], VERSION)
    grant = load(review / "approval.json")
    execute.check_decision(ctx, ctx["review"], VERSION, grant)
    require(execute.sha(execute.canonical(grant)) == GRANT, "authorization")
    require(root.resolve() == root and review.resolve() == review, "paths")
    seal = load(root / "matrix_seal.json")
    for f, h in seal.items():
        require(Path(f).name == f and digest(root / f) == h, "batch file " + f)
    require(
        same(load(root / "request.json"), dict(config=ctx["config"], review=ctx["review"])),
        "request",
    )
    report = load(root / "report.json")
    runs = load(root / "runs.json")
    cells = allocations()
    checked = []
    rows = {}
    events = []
    sources = {}
    evidence = []
    for i, c in enumerate(cells):
        name = c["run_id"]
        folder = root / name
        row = rows[name] = dict(
            c,
            case_key=c["pair_id"],
            route="public_xr",
            condition="single_rx",
            policy="H1/G1",
            origin_step=ORIGIN,
            status="not_checked",
        )
        if i < len(runs):
            require(
                runs[i]["run_id"] == name and same(c, load(root / f"intent-{i:02}.json")),
                "allocation",
            )
            row["started"] = runs[i]["cold_start"]
        else:
            row["started"] = False
        if i >= report["checked"]:
            continue
        r = load(root / f"checked-{i:02}.json")
        require(
            digest(folder / "hashes.json") == r["seal_sha256"] == runs[i]["seal"]
            and all(r[k] == v for k, v in c.items()),
            "run",
        )
        sources[name] = load(folder / "hashes.json")
        for f, h in sources[name].items():
            require(Path(f).name == f and digest(folder / f) == h, "raw " + f)
        if deep:
            require(same(adjudicate.check(root, c, ctx, checked), r), "adjudication " + name)
        checked.append(r)
        row.update(
            details(folder, r), status=r["treatment"]["status"], actual=r["treatment"]["actual"]
        )
        evidence.append(
            {
                k: r.get(k)
                for k in [
                    "run_id",
                    "gate_sha256",
                    "treatment",
                    "descent",
                    "clocks",
                    "transport_evidence",
                    "contact",
                    "safety_events",
                ]
            }
        )
        for cmd in r["commands"]:
            event = cmd["application"] or {}
            g = cmd["vote"]
            events.append(
                dict(
                    run_id=name,
                    sim_step=event.get("step"),
                    tick=cmd["proposal_tick"],
                    request_id=cmd["cid"],
                    epoch=cmd["epoch"],
                    event=event.get("event", cmd["disposition"]),
                    phase=cmd["phase"],
                    reason=g["reason"],
                    evidence_id=r["seal_sha256"],
                    op=cmd["op"],
                    gate_tick=g["latest_tick"],
                    gate_ns=g["gate_ns"],
                    state=g["state"],
                    drive_step=event.get("apply_step"),
                    level=cmd["level"],
                    rx_tick=event.get("tick"),
                    sensor_age_ms=g["sensor_age_ms"],
                    age_ms=g["latest_wall_age_ms"],
                    rollback=cmd["rollback"],
                    replacement=cmd["effective_replacement"],
                    next_id=cmd["next_id"],
                )
            )
    analysis = report["analysis"]
    if deep:
        require(same(adjudicate.summary(ctx, checked, root), analysis), "paired judgement")
    contrasts = analysis["by_scheduler"] + analysis["by_phase"]
    manifest = dict(
        stage="B4.3",
        authority=AUTH,
        execution=VERSION,
        handoff=HANDOFF,
        approval_sha256=GRANT,
        baseline=execute.B3,
        review=ctx["review"],
        configuration=ctx["config"],
        matrix_sha256=digest(root / "matrix_seal.json"),
        grant=grant,
        command=".venv/bin/python -B -m research.r35b.b4.execute --launch",
        dirty=False,
        runs=runs,
        report={k: v for k, v in report.items() if k != "analysis"},
        seals=seal,
        sources=sources,
    )
    return {
        "manifest.json": encode(manifest),
        "episodes.csv": csv_data(list(rows.values())),
        "pairs.csv": csv_data([pairing(p, rows) for p in contrasts]),
        "contrasts.json": encode(contrasts),
        "events.jsonl": b"".join(
            json.dumps(x, sort_keys=True, separators=(",", ":")).encode() + b"\n" for x in events
        ),
        "observations.json": encode(evidence),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("root", type=Path)
    p.add_argument("review", type=Path)
    p.add_argument("--deep", action="store_true")
    p.add_argument("--create", action="store_true")
    args = p.parse_args()
    for key, content in export(args.root, args.review, args.deep).items():
        dest = REPORT / key
        if args.create and not dest.exists():
            with dest.open("xb") as f:
                f.write(content)
        require(dest.read_bytes() == content, key + " differs")
        print(key, len(content))
