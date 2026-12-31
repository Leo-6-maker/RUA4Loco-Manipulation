"""Join publication and command chronology only after the independent endpoint."""

from __future__ import annotations

import math
import struct
from bisect import bisect_right
from collections import Counter

import numpy as np

from .audit_io import check, digest, encode, read, read_csv, sha
from .measure import at_claim, goals

FEEDBACK = struct.Struct("<52dQ")
FRAME = struct.Struct("<52d")
PACKET = struct.Struct("<12d")
OPS = ("idle", "submit", "cancel", "grip", "release", "walk")
SELECTOR = "2e58491096795ead520936aed01c62a668ed46299c874067f41d98b194bd85bd"


def chronicle(folder, cell, r, g):
    """Recover the unskipped feedback clock, the selected opinion, and proposal."""
    session = r["binding"]["session_id"]
    pid = r["binding"]["policy"]
    key = cell["run_id"]
    check(
        g["task_id"] == r["binding"]["task_id"] == pid["task_id"] == key
        and g["session_id"] == session
        and g["scheduler"] == r["binding"]["scheduler"] == cell["scheduler"]
        and g["delay_ms"] == cell["xr_added_ms"]
        and g["async_rt"] is True
        and pid["kind"] == cell["policy"] == r["policy"]["kind"]
        and not pid["fixture"]
        and pid["skill"] == "G1"
        and r["binding"]["transport"] == "xr"
        and r["xr"]["child_rc"] == 0,
        "task/agent/session",
    )
    if cell["policy"] == "H2":
        check(pid["selector"]["sha256"] == SELECTOR, "wrong H2")
    else:
        check(pid["selector"] is None and not r["choices"], "unexpected H2")
    feed = list(FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()))
    visible = g["visibility_ns"]
    vision = r["vision"]
    has_stop = bool(feed[-1][29])
    observations = g["observed"]
    for i, (raw, v, ns) in enumerate(zip(feed, vision, visible, strict=True)):
        if raw[29]:
            check(
                i == len(feed) - 1
                and v["protected"]
                and not v["row_sha256"]
                and raw[-1] == v["arrival_ns"] <= v["visible_ns"] == ns
                and visible[i - 1] < ns
                and raw[0] == v["tick"] == (round(raw[1] * 500) - cell["origin_step"]) // 5
                and observations[-1][:2] == [int(raw[0]), raw[-1]]
                and ns <= observations[-1][2],
                "unobserved or malformed protective frame",
            )
            continue
        check(
            raw[0] == v["tick"] == i
            and raw[-1] == v["arrival_ns"] <= v["visible_ns"] == ns
            and (not i or visible[i - 1] < ns)
            and abs(raw[1] - (cell["origin_step"] + 5 * i) * 0.002) < 1e-8,
            "publication timeline",
        )
    if has_stop:
        observations = observations[:-1]
    decisions = read_csv(folder / "decisions.csv")
    packets = PACKET.iter_unpack((folder / "policy.bin").read_bytes())
    by_tick = {}
    last = -1
    for row, p, pkt, o in zip(decisions, r["proposals"], packets, observations, strict=True):
        t = p["tick"]
        check(
            t == o[0] == int(row["tick"]) > last
            and feed[t][-1] == o[1] == int(row["arrival_ns"])
            and visible[t] <= o[2] <= int(row["decision_ns"])
            and p["phase"] == row["phase"],
            "feedback selection",
        )
        check(
            pkt[8] == 0 and p["packet"] == list(pkt) and all(map(math.isfinite, pkt)),
            "mismatched masked command",
        )
        if p["proposal"] is not None:
            check(
                p["proposal"]["packet"] == p["packet"] and p["proposal"]["tick"] == t,
                "proposal identity",
            )
            ver = 2 if cell["template"] == "F4" and t >= 1060 else 1
            check(
                p["proposal"]["goal_version"] == ver
                and tuple(p["proposal"]["goal_xy"]) == goals(cell["template"])[ver - 1][1],
                "active goal drift",
            )
        by_tick[t] = p
        last = t
    return feed, by_tick


def stance(frame):
    return (
        frame[28] == 15
        and not frame[38]
        and frame[45] >= 55
        and frame[43] < 0.035
        and abs(frame[41]) < 0.08
    )


def votes(frame, op, epoch, ns, seen, prior):
    """Two opinions computed on the *same* latest visible physical frame."""
    if frame[4] != 2:
        reason = "invalid_mode"
    elif frame[5] != epoch:
        reason = "invalid_epoch"
    elif op == 2:
        reason = "allow"
    elif frame[0] >= 4200:
        reason = "deadline"
    elif frame[1] - frame[2] > 0.025:
        reason = "stale_capture"
    elif ns - frame[-1] > 100_000_000:
        reason = "feedback_stalled"
    elif op in (1, 3, 4) and not stance(frame):
        reason = "stance"
    else:
        reason = "allow"
    if reason == "allow" and op == 1:
        if frame[7]:
            return reason, "arm_busy"
        if prior is not None and seen is None:
            return reason, "selection_unobserved"
    return reason, reason


def packet_payload(pkt):
    op = int(pkt[0])
    return tuple(pkt[3:7] if op in (1, 5) else pkt[7:8] if op == 3 else ())


def check_payload(pkt, e):
    op = int(pkt[0])
    expected = "submit" if e["event"] == "busy" else e["event"]
    keys = ("dx", "dy", "dz", "dur") if op in (1, 5) else ("grip",) if op == 3 else ()
    check(
        pkt[1] == int(e["id"])
        and OPS[op] == expected
        and all(
            math.isclose(v, float(e[k]), rel_tol=1e-11, abs_tol=1e-11)
            for v, k in zip(packet_payload(pkt), keys, strict=True)
        ),
        "receiver payload",
    )


def commands(folder, c, r, g, causal, events):
    """Recreate R1's busy and unseen-selection votes, keeping R0 shadow votes."""
    feed, proposal = chronicle(folder, c, r, g)
    origin = c["origin_step"]
    visible = g["visibility_ns"]
    receivers = [e for e in events if int(e["id"]) > 0 and not e["event"].startswith("safety")]
    rx = {e["id"]: e for e in receivers}
    # The protection cell has no execution join. Independently measure
    # only what is present in the original streams; do not create a receipt.
    effects = {str(q["cid"]): q for q in causal["commands"]} if causal is not None else {}
    if causal is None:
        check(
            feed[-1][29] == 1
            and r["online"]["status"] == "safety"
            and g["terminal_ns"] is None
            and g["terminal_cause"] is None,
            "missing normal join",
        )
        from .plant import offline_steps

        effects = offline_steps(folder, c, receivers)
    active = [x for x in proposal.values() if x["packet"][0]]
    check(
        list(rx) == list(r["sent"]) == list(effects)
        and len(rx) == len(receivers) == len(effects)
        and not r["revocation"]
        and not g["fences"]
        and len(active) == len(g["checks"]),
        "transaction set",
    )
    if causal is not None:
        check(
            causal["controls"]["status"] == "verified" and causal["controls"]["fields_verified"],
            "unverified control record",
        )
    prior = seen = None
    rows = []
    previous = -1
    epoch = 1
    for p, entry in zip(active, r["ledger"], strict=True):
        pkt = p["packet"]
        op, cid = int(pkt[0]), str(int(pkt[1]))
        gate = g["checks"][cid]
        ns = gate["gate_ns"]
        k = bisect_right(visible, ns) - 1
        check(
            k >= p["tick"] and k >= previous and k == gate["latest_tick"], "stale arbitration frame"
        )
        frame = feed[k]
        for stamp in range(previous + 1, k + 1):
            if not prior:
                break
            f = feed[stamp]
            if f[5] != prior[1]:
                prior = seen = None
            elif (
                seen is None
                and not f[29]
                and f[4] == 2
                and f[6] == prior[0]
                and stamp > prior[2]
                and f[-1] >= prior[3]
                and 0 <= f[1] - f[2] <= 0.025
            ):
                seen = stamp
        previous = k
        v0, v1 = votes(frame, op, pkt[2], ns, seen, prior)
        reason = v1 if c["scheduler"] == "R1" else v0
        check(
            (gate["r0"], gate["r1"], gate["reason"], gate["seen_tick"]) == (v0, v1, reason, seen),
            "write opinion",
        )
        check(
            gate["packet_sha256"] == sha(PACKET.pack(*pkt))
            and gate["cid"] == pkt[1] == entry["request"]
            and pkt[2] == gate["epoch"] == entry["epoch"]
            and gate["proposal_tick"] == p["tick"] == entry["tick"]
            and gate["session_id"] == g["session_id"] == entry["session"]
            and gate["owner"] == entry["owner"] == g["initial_owner"]
            and gate["locked"] is True
            and gate["authorized"] is True
            and gate["task_id"] == c["run_id"],
            "writer identity",
        )
        state = gate["state"]
        check(p["state"] == entry["state"] == state, "commit/withdraw mismatch")
        source = r["vision"][p["tick"]]
        write_source = r["vision"][k]
        check(
            p["source_tick"] == source["source_tick"]
            and ns >= frame[-1]
            and gate["arrival_ns"] == frame[-1]
            and gate["visible_ns"] == visible[k]
            and gate["sim_s"] == frame[1]
            and gate["capture_s"] == frame[2]
            and gate["arm_busy"] == frame[7]
            and gate["protection"] == 0,
            "body/vision evidence",
        )
        out = dict(
            cid=int(cid),
            goal_version=p["proposal"]["goal_version"],
            visual_src=p["source_tick"],
            proposal_vision_ms=round(source["vision_age_ms"], 8),
            proposal_body_ms=round(source["proprio_age_ms"], 8),
            at_gate_original_vision_ms=round((frame[1] - source["source_capture_s"]) * 1000, 8),
            gate_frame_vision_ms=round(write_source["vision_age_ms"], 8),
            gate_busy=bool(frame[7]),
            feedback_to_gate_ms=(ns - source["arrival_ns"]) / 1e6,
            op=OPS[op],
            epoch=int(pkt[2]),
            phase=p["phase"],
            propose=p["tick"],
            check=k,
            advance=k - p["tick"],
            state=state,
            r0=v0,
            r1=v1,
            reason=reason,
            prior_id=gate["prior_id"],
            prior_seen_tick=seen,
            wall_ms=(ns - frame[-1]) / 1e6,
            body_ms=(frame[1] - frame[2]) * 1000,
            xr_to_gate_ms=(ns - gate["permit_ns"]) / 1e6 if gate["permit_ns"] else None,
            sent_tick=None,
            rx_tick=None,
            rx=None,
            accepted=False,
            drive_ms=None,
            proxy_ms=None,
            level=None,
            crossed=None,
            delay_ms=None,
            post_gate_ms=None,
            wait_next_ticks=None,
            wait_next_op=None,
            next_rx_tick=None,
            prior_rx=None,
            payload=packet_payload(pkt),
        )
        if gate["prior_id"] is not None and str(gate["prior_id"]) in rx:
            out["prior_rx"] = rx[str(gate["prior_id"])]["event"]
        if state == "withdrawn":
            check(
                cid not in rx and reason != "allow" and r["withdrawn"][cid]["reason"] == reason,
                "withdrawn packet reached plant",
            )
        else:
            sent = r["sent"][cid]
            e, eff = rx[cid], effects[cid]
            check_payload(pkt, e)
            epoch += op in (2, 4)
            check(
                state == "sent"
                and reason == "allow"
                and gate["stage"] == "writer"
                and pkt[2] == gate["current_epoch"] == frame[5]
                and ns <= sent["send_ns"] <= int(e["mono_ns"])
                and (k + 1 == len(visible) or visible[k + 1] >= sent["end_ns"])
                and k == sent["latest_tick"] <= int(e["tick"]) == eff["rx_tick"]
                and e["event"] == eff["event"]
                and int(e["epoch"]) == epoch,
                "wire or authority",
            )
            drive = eff["first_drive_step"]
            proxy = eff["proxy_step"]
            if e["event"] == "busy":
                check(
                    not eff["accepted"] and proxy is None and drive is None,
                    "busy counted as effect",
                )
            else:
                check(
                    eff["accepted"]
                    and eff["apply_step"] >= int(e["step"])
                    and ((drive is None) != (proxy is None))
                    and ((drive is not None) == (op in (1, 2, 4))),
                    "drive classification",
                )
            check(
                op == 2
                or (
                    k < 4200
                    and int(e["tick"]) < 4200
                    and (eff["apply_step"] is None or eff["apply_step"] < origin + 21000)
                ),
                "late active write",
            )
            out.update(
                sent_tick=k,
                rx_tick=int(e["tick"]),
                rx=e["event"],
                accepted=eff["accepted"],
                crossed=eff["crossed_update"],
                level=eff["level"],
                drive_ms=2 * (drive - origin) if drive is not None else None,
                proxy_ms=2 * (proxy - origin) if proxy is not None else None,
                delay_ms=(int(e["mono_ns"]) - sent["send_ns"]) / 1e6,
                post_gate_ms=(sent["send_ns"] - ns) / 1e6,
            )
            if op == 1:
                prior, seen = (int(cid), pkt[2], k, sent["send_ns"]), None
        rows.append(out)
    check(len(rows) == len({q["cid"] for q in rows}), "repeated ID")
    later = None
    for row in reversed(rows):
        if row["state"] == "sent":
            later = row
        elif later:
            row.update(
                wait_next_ticks=later["propose"] - row["propose"],
                wait_next_op=later["op"],
                next_rx_tick=later["rx_tick"],
            )
    return rows, proposal


def image_clock(folder, r, seed):
    """Independent PCG64 draws per physical tick, never per decision."""
    rng = np.random.Generator(np.random.PCG64(seed))
    buf = []
    src = 0
    tape = []
    selected = {x["tick"]: x for x in r["proposals"]}
    policy_input = {}
    delays = []
    for tick, (row, v) in enumerate(
        zip(FEEDBACK.iter_unpack((folder / "feed.bin").read_bytes()), r["vision"], strict=True)
    ):
        if row[29]:
            check(
                v["protected"] and v["source_tick"] is None and v["row_sha256"] is None,
                "unexpected vision for protective frame",
            )
            continue
        noise = rng.standard_normal(10) * [
            0.0025,
            0.0025,
            0.0015,
            0.004,
            0.004,
            0.004,
            0.015,
            0.015,
            0.015,
            0.015,
        ]
        w = rng.random() if tick >= 3 else -1.0
        tape.append((*noise, w))
        q = row[48:52] + noise[6:]
        if (size := np.linalg.norm(q)) > 1e-9:
            q /= size
        buf.append((row[30:36] + noise[:6], q))
        drop = tick >= 3 and w < 0.05
        if not drop:
            src = max(0, tick - 3)
        x = list(row[:-1])
        pv, q = buf[src]
        x[30:36] = pv
        x[48:52] = q
        x[36] = 3.0 if 0.009 <= (row[24] + row[25]) / 2 <= 0.026 and row[44] > 0.20 else 0.0
        x[37] = 2.0 if pv[2] < 0.25 else (1.0 if pv[1] < 0.45 else 4.0) if pv[2] <= 0.545 else 0.0
        check(
            src == v["source_tick"]
            and drop == v["dropped"]
            and not v["missing"]
            and v["lag_ticks"] == tick - src
            and v["drop_age_ms"] == 10 * max(0, tick - 3 - src)
            and v["row_sha256"] == sha(FRAME.pack(*x)),
            "reconstructed perception",
        )
        if tick in selected:
            # The public projection masks host time and plant event bits.
            x[3] = x[46] = 0.0
            policy_input[tick] = x
        delays.append(tick - src)
    facts = dict(
        frames=len(buf),
        decisions=len(selected),
        max_source_age_ticks=max(delays),
        dropped_frames=sum(v["dropped"] for v in r["vision"]),
        exogenous_sha256=sha(np.array(tape, dtype="<f8").tobytes()),
        max_proprio_ms=max(v["proprio_age_ms"] for v in r["vision"]),
        max_selected_gap_ticks=max(np.diff([-1, *selected])).item() - 1,
    )
    return facts, policy_input


def base_choice(view):
    base = view["baseline_phase"]
    if view["phase"] == "DESCEND_PLACE":
        return "RELEASE" if base == "RELEASE" else "POLISH"
    return {"WALK_EXEC": "BASE", "REGRASP_B_OPEN": "ARM", "ABORTED": "HOLD"}[base]


def choose(r, proposal, opinions, commands):
    """Local selector alternatives only. Never give historical effects to an alternative."""
    from research.r36a.g1 import contract_v2 as contract
    from research.r36a.g1 import selector_h2_v2 as h2

    check(digest(type_path(h2)) == SELECTOR, "changed frozen selector")
    out = []
    for x in r["choices"]:
        v = x["view"]
        arg = contract.choice_view_from_dict(x["wire"])
        diag = h2.diagnose_h2_full(arg)
        t = diag.tick
        d2 = diag.phase == "DESCEND_PLACE"
        p = proposal[t]
        baseline = base_choice(v)
        check(
            diag.action == h2.select(arg) == x["action"]
            and sha(encode(v)) == x["view_sha256"]
            and v["row"] == opinions[t]
            and x["wire"]["row"] == v["row"]
            and x["wire"]["h1_default_action"] == baseline
            and diag.action in v["available"]
            and diag.reason != "incomplete_v2_observation_fallback_h1",
            "H2 replay",
        )
        # Count only changes in the effective candidate or its state transition.
        baseline_packet = v["baseline_packet"]
        changed_packet = p["packet"] != baseline_packet
        changed_phase = p["phase"] != v["baseline_phase"]
        check(diag.action != "H1" or not (changed_packet or changed_phase), "pass-through differs")
        first = next((z for z in commands if z["propose"] >= t and z["state"] == "sent"), None)
        next_action = next((z for z in commands if z["propose"] >= t and z["accepted"]), None)
        b = {i.action: i for i in diag.d3_action_diags}
        stage = "D2" if d2 else "D3"
        item = dict(
            point=stage,
            tick=t,
            remain_s=(4200 - t) / 100,
            baseline=baseline,
            action=diag.action,
            reason=diag.reason,
            choice_sha256=x["view_sha256"],
            chosen_phase=p["phase"],
            h1_phase=v["baseline_phase"],
            changed_action=bool(diag.action not in ("H1", baseline)),
            changed_phase=changed_phase,
            changed_packet=changed_packet,
            effective=changed_packet or changed_phase,
            h1_op=OPS[int(baseline_packet[0])],
            chosen_op=OPS[int(p["packet"][0])],
            disposition=p["state"],
            active_id_only=x["accepted_basis"] is not None,
            fallback=x["fallback"],
            limit=x["timeout"],
            sub_iters=v["sub_iters"],
            decision_wait=v["wait_elapsed_ticks"],
            stable=diag.distinct_stable_b_sources,
            source_age=diag.vision_total_age_ticks,
            repeat_age=diag.vision_repeat_age_ticks,
            dz_mm=diag.descent_dz_mm,
            contact=diag.d2_contact_state,
            release_class=diag.release_class,
            xy_mm=1000 * math.dist(v["row"][30:32], v["goal_xy"]),
            stable_support_estimate=int(v["row"][37]),
            d2_only=h2.select_h2_d2_only(arg),
            d3_only=h2.select_h2_d3_only(arg),
            next_sent_tick=first["sent_tick"] if first else None,
            next_event=first["rx"] if first else None,
            next_accepted_tick=next_action["rx_tick"] if next_action else None,
            next_accepted_op=next_action["op"] if next_action else None,
        )
        if diag.action == "WAIT":
            next_tick = next((tt for tt in proposal if tt > t), None)
            item["next_observation_gap"] = next_tick - t if next_tick is not None else None
        for route in ("ARM", "BASE"):
            if route in b:
                item[route + "_margin_s"] = b[route].phys_margin_s
                item[route + "_claim_margin_s"] = b[route].claim_margin_s
                item[route + "_test"] = b[route].rejection_reason
        check(
            item["d2_only" if d2 else "d3_only"] == diag.action
            and item["d3_only" if d2 else "d2_only"] == "H1",
            "subselector scope",
        )
        out.append(item)
    return out


def type_path(module):
    from pathlib import Path

    return Path(module.__file__)


def classify(commands, choices, r, causal):
    sent = [z for z in commands if z["state"] == "sent"]
    requests = Counter(z["rx"] for z in sent)
    prior = [z for z in commands if z["r0"] != z["r1"]]
    veto = [z for z in prior if z["state"] == "withdrawn"]

    def first_t(rows):
        return rows[0]["propose"] if rows else None

    def first_choice(rows):
        return rows[0]["tick"] if rows else None

    changes = [x for x in choices if x["effective"]]
    waits = [x for x in choices if x["action"] == "WAIT"]
    d3 = [x for x in choices if x["point"] == "D3"]
    refused = r["policy"]["aborted"]
    waiting = set()
    for v in veto:
        if v["wait_next_ticks"] is not None:
            waiting.update(range(v["propose"], v["propose"] + v["wait_next_ticks"]))
    return dict(
        policy_commands=len(commands),
        sent=len(sent),
        accepted=sum(x["accepted"] for x in sent),
        true_drives=sum(x["level"] == "drive" for x in sent),
        proxies=sum(x["level"] == "inferred" for x in sent),
        busy=requests["busy"],
        withdrawn=len(commands) - len(sent),
        discordant_votes=len(prior),
        r1_veto=len(veto),
        would_veto_busy=sum(z["rx"] == "busy" for z in prior),
        would_veto_accepted=sum(z["accepted"] for z in prior),
        withdrawal_to_next=len(waiting),
        first_dissent=first_t(prior),
        first_veto=first_t(veto),
        crossed_update=sum(bool(x["crossed"]) for x in sent),
        selector_calls=len(choices),
        d2_calls=len(choices) - len(d3),
        d3_calls=len(d3),
        d2_waits=len(waits),
        d2_wait_gaps=sum(x["next_observation_gap"] or 0 for x in waits),
        d2_early=sum(x["effective"] and x["action"] == "RELEASE" for x in choices),
        d2_changes=sum(x["point"] == "D2" for x in changes),
        d3_changes=sum(x["point"] == "D3" for x in changes),
        d3_hold=sum(x["action"] == "HOLD" for x in d3),
        h2_change=bool(changes),
        first_change=first_choice(changes),
        first_selector=first_choice(choices),
        first_recovery_choice=first_choice(d3),
        fallback_calls=sum(x["fallback"] for x in choices),
        max_write_age_ms=max((x["wall_ms"] for x in sent), default=None),
        max_body_at_write_ms=max((x["body_ms"] for x in sent), default=None),
        advance_sum=sum(x["advance"] for x in commands),
        abort=refused,
        abort_reason=r["policy"]["abort_reason"] or None,
        terminal_phase=r["policy"]["final_phase"],
        policy_done_tick=r["policy"]["done_tick"],
        recoveries=r["policy"]["recovery_attempts"],
        reposition=r["policy"]["base_reposition_count"],
        recovery_actions=r["policy"]["recovery_actions"],
        cancels=requests["cancel"],
        terminal=causal["replay"]["terminal"] if causal else None,
    )


def receipts(folder, cell, facts, windows, cmds, ticket, grade, record):
    ident = cell["run_id"]
    bind = read(folder / "binding.json")
    commit = read(folder / "settlement.json")
    assessment = read(folder / "assessment.json")
    pub = read(folder / "published.json")
    cold = read(folder / "recovered.json")
    caller = read(folder / "caller.json")
    result = caller["result"]
    terminated = read(folder / "termination.json")
    joining = read(folder / "joining.json")
    check(
        pub["result"] == cold["result"] == result == assessment["decision"]
        and all(commit[k] == v for k, v in result.items())
        and commit["binding"] == bind
        and result["task_id"] == bind["task_id"] == bind["run_id"] == ident
        and bind["assignment_sha256"] == sha(encode(cell))
        and bind["session_id"] == record["binding"]["session_id"],
        "identity or caller divergence",
    )
    check(
        digest(folder / "settlement.json") == pub["commit"]
        and digest(folder / "published.json") == caller["publication"]
        and joining["ticket"] == terminated["ticket"] == bind["ticket"] == sha(encode(ticket))
        and ticket["start_ns"]
        <= terminated["sealed_ns"]
        <= joining["ns"]
        <= pub["ns"]
        <= cold["ns"]
        <= caller["ns"],
        "settlement timeline or binding",
    )
    for k, name in (
        ("assessment", "assessment"),
        ("execution", "record"),
        ("physical", "physical"),
        ("termination", "termination"),
    ):
        check(commit[k] == digest(folder / (name + ".json")), f"changed {name}")
    check(
        all(digest(folder / name) == h for name, h in commit["sidecars"].items()), "changed sidecar"
    )
    claim = result["claim_tick"]
    check(
        claim == record["online"]["claim_tick"] == assessment["replay"]["claim_tick"],
        "claim identity",
    )
    at_tick, credible = at_claim(facts, windows, claim, cell["template"])
    clean = bool(cmds) and not any(c["rx"] == "busy" for c in cmds)
    eligible = bool(clean and credible and facts["at42"])
    false_claim = None if credible is None else claim is not None and not credible
    unknown = result["status"] == "unknown"
    verified = result["status"] == "verified"
    check(
        verified is eligible
        and (result["effect_verified"] is (None if unknown else verified))
        and unknown == (facts["at42"] is None),
        "unjustified public status",
    )
    expected = dict(
        credible_claim=credible,
        claim_window=at_tick,
        false_claim=false_claim,
        chain_clean=clean,
        committed=True,
        published=True,
        caller_received=True,
        restart_verified=True,
        full_acceptance=None if unknown else verified,
        false_public=None if unknown else verified and not eligible,
        unauthorized=False,
        unresolved=False,
        eligible_for_acceptance=None if unknown else eligible,
    )
    check(all(v is grade["outcome"][k] for k, v in expected.items()), "settlement indicators")
    duration = (caller["ns"] - ticket["start_ns"]) / 1e6
    check(duration == grade["outcome"]["elapsed_ms"] == grade["row"]["elapsed_ms"], "duration")
    if unknown:
        k = cmds[-1]["rx_tick"] * 5
        check(
            grade["stop_review"]
            and facts["clean_end"]
            and not facts["full_window"]
            and facts["safe"] is None
            and facts["observed"] == k + 120
            and record["policy"]["final_phase"] == "ABORTED"
            and record["policy"]["aborted"]
            and cmds[-1]["rx"] == "release"
            and cmds[-1]["drive_ms"] == 2 * k
            and claim is None
            and result["reason"] == "incomplete_evidence",
            "short HOLD",
        )
    else:
        check(not grade["stop_review"], "unreviewed termination")
    return dict(
        **expected,
        claim_tick=claim,
        ack_verified=verified,
        claim_ms=10 * claim if claim is not None else None,
        published_success=verified,
        public_status=result["status"],
        public_reason=result["reason"],
        credible_and_delivered=bool(credible and facts["at42"]),
        wall_ms=duration,
        settlement_ms=(caller["ns"] - terminated["sealed_ns"]) / 1e6,
        cold_query_ms=(cold["ns"] - pub["ns"]) / 1e6,
        sealed_hold=unknown,
    )
