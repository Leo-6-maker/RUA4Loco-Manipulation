"""B4.3 evidence. Separate assignment, observed treatment, action and physics."""

from collections import Counter
from itertools import combinations
from pathlib import Path

from .. import b13_evidence as evidence
from .. import judge as truth
from .. import xr
from ..async31 import judge as j
from ..b2.intake import GOAL, INIT, digest, load, require, same, sha
from . import clocks, contact, descent, prefix
from .phase import DESIGN_SHA, GUARD_NS, allocations
from .phase import ordinal as proposal_ordinal

ENDPOINTS = (
    "physical_window_42",
    "credible_on_time_claim",
    "full_acceptance",
    "terminal_busy_count",
    "effective_descents",
    "dual_error_mm",
    "lift",
    "claim_tick",
    "slack_ms",
)


def verify_inputs(folder, cell, ctx):
    from .execute import validate

    review = ctx["review"]
    validate(ctx, review, review["execution_sha"])
    require(
        folder.name == cell["run_id"] and any(same(c, cell) for c in allocations()), "B4 assignment"
    )
    expected = dict(
        cell,
        assets=ctx["config"]["assets"],
        cache=ctx["config"]["cache"],
        sha=review["execution_sha"],
        config_sha256=ctx["config_sha256"],
        matrix_sha256=DESIGN_SHA,
        dirty=False,
        judge=j.TRUTH_SHA,
        dist=sha((INIT + "\n").encode()),
    )
    require(
        same(load(folder / "inputs.json"), expected)
        and digest(folder / "disturbances.txt") == expected["dist"]
        and digest(Path(truth.__file__)) == expected["judge"],
        "B4 inputs",
    )
    require("phase.json" in load(folder / "hashes.json"), "missing transport trace")


def treatment(tick, row, goal):
    if tick is None:
        return dict(status="absent", actual=None)
    if row is None:
        return dict(status="insufficient", actual=None)
    app = row["application"]
    if not app:
        return dict(
            status="withdrawn" if row["disposition"] == "withdrawn" else "insufficient", actual=None
        )
    require(
        bool(row["send"]) and row["proposal_tick"] == tick and app["tick"] >= tick,
        "phantom receipt",
    )
    actual = app["tick"] - tick
    return dict(status="achieved" if actual == goal else "deviated", actual=actual)


def validate_trace(session, cell, record, target, cmd):
    marks = record["target"]
    if not target or not cmd or not (cmd.get("xr") or {}).get("dispatch_ns"):
        require(not marks, "orphan intervention")
        return
    require(len(marks) == 1, "target must be unique")
    mark = marks[0]
    trigger = target["tick"] + cell["rx_target_minus_proposal_ticks"] - 1
    gate = cmd["vote"]
    frames = [
        (int(r[0]), v)
        for (r, _), v in zip(session.rows, session.visibility_ns, strict=True)
        if v <= mark["release_ns"]
    ]
    require(
        frames
        and frames[-1] == (mark["release_tick"], mark["release_visible_ns"])
        and mark["cid"] == target["cid"] == cmd["cid"]
        and mark["trigger_tick"] == trigger
        and mark["ordinal"] == cell["arm_ordinal"] == target["ordinal"]
        and mark["proposal_tick"] == target["tick"] == cmd["proposal_tick"]
        and cmd["xr"]["dispatch_ns"]
        <= mark["enter_ns"]
        <= mark["release_ns"]
        <= gate["wait_start_ns"]
        <= gate["gate_ns"]
        and gate["latest_tick"] >= mark["release_tick"],
        "invalid release witness",
    )
    status = mark["status"]
    require(
        (
            status == "released"
            and mark["release_tick"] == trigger
            and mark["release_ns"] >= frames[-1][1] + GUARD_NS
        )
        or (status == "late" and mark["release_tick"] > trigger)
        or (status == "interrupted" and not cmd["send"]),
        "incorrect phase wait",
    )


def mechanism(s, cell, trace, records, transport):
    decisions = trace["decisions"]
    target = next((x for x in decisions if x["ordinal"] == cell["arm_ordinal"]), None)
    idx = next((i for i, x in enumerate(records) if target and x["cid"] == target["cid"]), None)
    cmd = records[idx] if idx is not None else None
    validate_trace(s, cell, transport, target, cmd)
    tick = target["tick"] if target else None
    h = treatment(tick, cmd, cell["rx_target_minus_proposal_ticks"])
    if not cmd:
        return dict(h, target=target)
    aft = records[idx + 1 :]
    following = next(iter(aft), None)
    first_arm = next((x for x in aft if x["op"] == 1), None)
    first_desc = next((x for x in decisions if x["ordinal"] and x["tick"] > tick), None)
    observed = {int(r[0]): r for r, _ in s.rows}
    choice = target.get("first_selected_feed")
    selected_ns = next(
        (v for (r, _), v in zip(s.rows, s.visibility_ns, strict=True) if r[0] == choice), None
    )

    def view(r):
        if r is None:
            return None
        f = observed[r["proposal_tick"]]
        return dict(
            cid=r["cid"],
            tick=r["proposal_tick"],
            phase=r["phase"],
            op=r["op"],
            gap=r["proposal_tick"] - tick,
            active=int(f[6]),
            busy=int(f[7]),
            observed_ns=r["observation_ns"],
            generated_ns=int(f[3]),
            latest_tick=r["vote"]["latest_tick"],
            gate_ns=r["vote"]["gate_ns"],
            latest_busy=r["vote"]["arm_busy"],
            latest_active=r["vote"]["active_cmd"],
            vote=r["vote"]["reason"],
            prior_seen=r["vote"]["prior_seen"],
            seen_tick=r["vote"]["seen_tick"],
            r0=r["vote"]["r0"],
            r1=r["vote"]["r1"],
            state=r["vote"]["state"],
            receipt=r["application"],
        )

    seen = next((f for f in decisions if f["tick"] >= tick + 7), None)
    return dict(
        h,
        target=target,
        selected_visible_ns=selected_ns,
        first_decision_at_or_after_gap=seen,
        first_eligible=next(
            (f for f in decisions if f["tick"] >= tick + 7 and f["eligible"]), None
        ),
        first_proposal=view(following),
        first_arm=view(first_arm),
        first_new_descent=first_desc,
        descent_conflicts_after=sum(
            r.get("event") == "busy" and r["tick"] > tick for r in decisions
        ),
        old_idle_then_busy=bool(
            first_desc
            and first_desc["tick"] == tick + 7
            and h["actual"] == 7
            and not first_desc["busy"]
            and following
            and following["cid"] == first_desc["cid"]
            and following["vote"]["arm_busy"]
            and following["vote"]["active_cmd"] == cmd["cid"]
        ),
    )


def measured(session, cell, rows):
    # Retain verified receipts even if a later fault prevents outcome credit.
    for r in rows:
        if r["op"] != 1:
            continue
        n = proposal_ordinal(session.decisions[: r["decision_index"] + 1], session.withdrawn)
        if n == cell["arm_ordinal"]:
            return dict(
                treatment(r["proposal_tick"], r, cell["rx_target_minus_proposal_ticks"]),
                cid=r["cid"],
                proposal_tick=r["proposal_tick"],
                receipt_only=True,
            )
    return dict(status="insufficient", actual=None)


def red_lines(apps, metrics):
    red = list(metrics["red_lines"])
    received = Counter(a["tick"] for a in apps)
    if any(n > 1 for n in received.values()):
        red.append("multiple_same_drain")
    if any(a["accepted"] and a["apply_step"] is None for a in apps):
        red.append("accepted_without_effect")
    if any(a["evidence"] == "same_drain_overlap" for a in apps):
        red.append("overlap")
    if metrics["safety_stop"] or metrics["unresolved"] or not metrics["validated"]:
        red.append("protection_or_unresolved")
    return red


def check(root, cell, ctx, earlier):
    folder = root / cell["run_id"]
    verify_inputs(folder, cell, ctx)
    sealed = digest(folder / "hashes.json")
    evidence.verify_seal(folder)
    physical = truth.score(folder, GOAL)
    data = load(folder / "result.json")
    require(same(data["score"], physical), "physical score changed")
    validated = not j._pending_or_fault(data, physical)
    s, final = (
        evidence.verify_public(folder, data, physical, cell)
        if validated
        else j._negative(folder, cell, data, physical)
    )
    upstream = s.host.evidence["upstream"]
    require(
        upstream["revision_claim"] == xr.REVISION
        and upstream["sparse_sha256"] == xr.ARCHIVE
        and upstream["descriptors"] == xr.DESCRIPTORS
        and all(upstream["modules"][k] == v for k, v in xr.PINNED.items()),
        "XR provenance",
    )
    binding = load(folder / "binding.json")
    ids = {binding["session_id"], binding["transport_id"]}
    require(
        len(ids) == 2 and all(ids.isdisjoint(r["identities"]) for r in earlier), "reused session"
    )
    events = truth._read_csv(folder, "events.csv", truth.EVENTS)
    rollback = final["runtime"]["policy"]["rollbacks"] if validated else None
    apps, events, stops = j._command_events(physical, events, data["extra"])
    gates, rows = j._commands(s, data["ledger"], apps, events, rollback)
    if validated:
        require(same(gates, final["runtime"]["gates"]), "gate replay mismatch")
    states = truth._rows(folder, "states.bin", truth.STATE)
    metrics = j._metrics(s, data, states, physical, gates, rows, validated=validated)
    metrics["red_lines"] = red_lines(apps, metrics)
    transport = load(folder / "phase.json")
    out = dict(
        cell,
        **metrics,
        identities=sorted(ids),
        transport_evidence=transport,
        safety_events=stops,
        seal_sha256=sealed,
        execution_sha=ctx["review"]["execution_sha"],
        config_sha256=ctx["config_sha256"],
        treatment=measured(s, cell, rows),
    )
    if not metrics["red_lines"]:
        require(
            s.terminal_ns <= transport["collect_start_ns"] <= transport["collect_return_ns"],
            "collector clock",
        )
        trace = descent.replay(folder)
        grasp = contact.score_contact(folder)
        require(trace["summary"]["drive_count"] == grasp["desc_drive"], "drive mismatch")
        clocks_row = clocks.joined(folder, clocks.windows(states), apps)
        require(clocks_row["placed_at42"] == metrics["physical_window_42"], "window mismatch")
        finding = mechanism(s, cell, trace, rows, transport)
        raw = out["treatment"]
        require(
            (finding["status"] == "absent" and raw["status"] == "insufficient")
            or (
                raw["status"] == finding["status"]
                and raw["actual"] == finding["actual"]
                and raw["cid"] == finding["target"]["cid"]
            ),
            "ordinal mismatch",
        )
        out.update(
            treatment=finding,
            descent=trace["summary"],
            contact=grasp,
            clocks=clocks_row,
            slack_ms=clocks_row["slack_ms"],
            dual_error_mm=grasp["dual_error_mm"],
            lift=grasp["first_lift_step"] is not None,
            effective_descents=trace["summary"]["drive_count"],
        )
    evidence.verify_seal(folder)
    require(digest(folder / "hashes.json") == sealed, "evidence changed")
    return out


def contrast(root, by_id, left, right):
    names = [left["run_id"], right["run_id"]]
    a, b = (by_id.get(n) for n in names)
    axis = "phase" if left["scheduler"] == right["scheduler"] else "scheduler"
    out = dict(comparison_axis=axis, runs=names, status="incomplete", delta_second_minus_first=None)
    if a is None or b is None:
        return out
    out["delta_second_minus_first"] = {
        k: b[k] - a[k] if a.get(k) is not None and b.get(k) is not None else None for k in ENDPOINTS
    }
    hit = all(x["treatment"]["status"] == "achieved" for x in (a, b))
    if a["red_lines"] or b["red_lines"]:
        return dict(out, status="red_line")
    cmp = prefix.compare(root / names[0], root / names[1], left["arm_ordinal"])
    for x, m in zip((a, b), cmp["cells"], strict=True):
        if "seal" in m:
            require(m["seal"] == x["seal_sha256"], "changed comparison input")
    unchanged = cmp["action_changed"] is False and cmp["first_payload_difference"] is None
    return dict(
        out,
        status=cmp["status"],
        both_achieved=hit,
        comparison=cmp,
        same_state_comparison=hit and cmp["matched"],
        unchanged_chain=unchanged if cmp["action_changed"] is not None else None,
        phase_prediction_rejected=bool(hit and cmp["matched"] and unchanged)
        if axis == "phase"
        else None,
        no_scheduler_action_change=bool(hit and cmp["matched"] and unchanged)
        if axis == "scheduler"
        else None,
    )


def summary(ctx, results, root):
    cells = ctx["cells"]
    require(
        same(cells, allocations())
        and len(results) <= 12
        and all(
            same({k: r[k] for k in c}, c)
            for c, r in zip(cells[: len(results)], results, strict=True)
        ),
        "allocation order",
    )
    by_id = {r["run_id"]: r for r in results}

    def pair(a, b):
        return contrast(root, by_id, a, b)

    fixed = [pair(*sorted(cells[i : i + 2], key=lambda c: c["scheduler"])) for i in range(0, 12, 2)]
    phases = []
    for ordinal in (2, 5):
        for scheduler in ("R0", "R1"):
            group = sorted(
                [c for c in cells if c["scheduler"] == scheduler and c["arm_ordinal"] == ordinal],
                key=lambda c: c["rx_target_minus_proposal_ticks"],
            )
            phases.extend(pair(a, b) for a, b in combinations(group, 2))
    return dict(
        assigned=12,
        reruns=0,
        by_scheduler=fixed,
        by_phase=phases,
        assignments=[
            dict(
                c,
                observed=by_id.get(c["run_id"], {}).get(
                    "treatment", dict(status="not_checked", actual=None)
                ),
            )
            for c in cells
        ],
    )
