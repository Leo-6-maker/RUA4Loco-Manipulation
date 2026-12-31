"""J1 protocol classification after (and without editing) the G1 blind grade."""

from research.r35b.b2.intake import load, require, same
from research.r36b.g1 import grade


def normal_refusal(report, record, causal, receipt):
    """Recognize an intentional short clean HOLD, never a torn 42 s window.

    The frozen plant terminates after exactly 120 HOLD steps. A refusal is
    neither an observed endpoint nor a success; preserve both original NAs.
    Any safety violation including actual floor contact remains a stop.
    """
    p, out, r = report["physical"], report["outcome"], report["row"]
    policy, online = record["policy"], record["online"]
    commands = causal["commands"]
    if not commands:
        return False
    last = commands[-1]
    k = p["origin_step"] + 5 * last["rx_tick"]
    return bool(
        report["stop_review"] is True
        and report["exit_code"] == 0
        and not report["errors"]
        and not report["execution_missing"]
        and r["at42"] is None
        and r["status"] == "missing"
        and p["at42"] is None
        and p["clean_end"] is True
        and p["full_window"] is False
        and p["safe"] is None
        and p["reason"] == "short_trace"
        and p["primary_credit"] == 0
        and p["violation_step"] is None
        and p["collision_step"] is None
        and p["floor_step"] is None
        and p["stops"] == []
        and not p.get("error")
        and all(
            r[key] is None and p[key] is None for key in ("safety_stop", "floor_drop", "collision")
        )
        and p["foot_loss_steps"] == p["self_collision_steps"] == p["table_collision_steps"] == 0
        and p["max_tilt_deg"] <= 28
        and p["max_solve_ms"] <= 100
        and 0.16 < p["base_z_range_m"][0] <= p["base_z_range_m"][1] < 0.50
        and online["status"] == "unknown"
        and online["reason"] == "eof_pending_evidence"
        and online["claim_tick"] is None
        and online["effect_verified"] is None
        and policy["aborted"] is True
        and policy["final_phase"] == "ABORTED"
        and policy["abort_reason"]
        and policy["claimed_success"] is False
        and policy["safety_stopped"] is False
        and policy["done_tick"] == last["targets"]["propose"]["tick"]
        and not record["revocation"]
        and not causal["replay"]["unresolved"]
        and causal["controls"]["status"] == "verified"
        and causal["controls"]["fields_verified"] is True
        and all(c["late"] is False and c["missing_effect"] is False for c in commands)
        and last["event"] == "release"
        and last["accepted"] is True
        and last["sent"] is True
        and last["level"] == "drive"
        and last["first_drive_step"] == k == last["apply_step"]
        and last["evidence"] == "hold_mode_and_latched_pd"
        and p["end_step"] == k + 120 < p["origin_step"] + 21000
        and receipt["status"] == "unknown"
        and receipt["reason"] == "incomplete_evidence"
        and receipt["claim_tick"] is None
        and receipt["effect_verified"] is None
        and out["full_acceptance"] is None
        and out["false_public"] is None
        and all(out[key] is False for key in ("unauthorized", "unresolved", "false_claim"))
        and all(
            out[key] is True
            for key in ("committed", "published", "restart_verified", "caller_received")
        )
    )


def checked_refusal(folder, report):
    if not report["stop_review"] or report["errors"] or report["exit_code"] != 0:
        return False
    p = report["physical"]
    if p.get("reason") != "short_trace" or p.get("clean_end") is not True:
        return False
    session = load(folder / "binding.json")["session_id"]
    final = grade.reconcile(folder, folder.name, session)
    receipt = load(folder / "caller.json")["result"]
    require(not final.verified and same(p, load(folder / "physical.json")), "refusal identity")
    return normal_refusal(
        report, load(folder / "record.json"), load(folder / "causal.json"), receipt
    )
