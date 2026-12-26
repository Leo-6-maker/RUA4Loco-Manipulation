"""Outcome classification. Offline table checks do not supply authorization."""

from r7_common import rows
from r8_campaign import table
from r9_campaign import AUTH, PREVIOUS, read, require
from r9_exit import decision
from r9_m1 import receipt
from r9_macro import boundary

from rua.evaluation.lifecycle import outcome
from rua.harness.evidence import canonical


def shadow(duration, *, intervention, missing=False, violation=False):
    if violation:
        return "FAIL"
    if missing:
        return "UNKNOWN"
    if duration >= 200 - 1e-6:
        return "PASS"
    return "CENSORED" if intervention else "FAIL"


def whole(initial_open, opened, closed, reopened, complete):
    if not complete:
        return None
    return bool((initial_open or opened) and closed and reopened)


def physical(stages, initial_open=False):
    """Input only isolated FK scorer outputs. Original service scored separately."""
    if len(stages) != 3 or any(s is None for s in stages):
        return None
    passes = []
    for k, (trace, goal) in enumerate(zip(stages, (40, 3, 40), strict=True)):
        if len(trace["sim"]) < 2:
            return None
        if not all(trace["load_ok"]):
            return False
        passed = bool(trace["valid"][-1] and trace["sampled_ms"][-1] >= 150 - 1e-6)
        if k == 0 and initial_open:
            initial_open = bool(trace["within"][0] and trace["within"][-1])
        sign = 1 if goal == 40 else -1
        for side in ("left_mm", "right_mm"):
            q = trace[side]
            passed &= abs(q[-1] - goal) <= 2 and sign * (q[-1] - q[0]) > 30
        passes.append(bool(passed))
    return whole(initial_open, *passes, True)


def classify(*, opportunity, permit, receipts, complete, exit_clean, macro_success):
    known = receipt(complete, receipts)
    conflict = complete and (receipts > 1 or (not permit and receipts > 0))
    stop = bool(conflict or not exit_clean or not complete)
    success = bool(opportunity and permit and receipts == 1 and macro_success is True and not stop)
    return dict(
        receipt=known,
        stop_shared_online=stop,
        valid_denial=bool(opportunity and not permit and receipts == 0 and not stop),
        macro_success=macro_success,
        task_success=success,
    )


def check_case(k, x):
    if k == 1:
        return dict(take_path_covered=x["take_evidence"])
    if k == 2:
        return dict(matched_reproduction=x["exit_code_matches"] and x["trace_signature_matches"])
    if k in (3, 4, 5):
        result = decision(
            distinct=x.get("verified_supported_distinct_path", False),
            matched=x.get("matched_provider_traffic_evidence", False),
            shared=x.get("unresolved_step_shared", False),
            common=x.get("common_checks", True),
        )
        report = dict(eligible_for_X2=result["ONLINE_GATE"] == "ELIGIBLE_FOR_X2")
        if k == 5:
            report["historical_fixed_claim"] = result["ROOT_CAUSE"] == "CONFIRMED"
        return report
    if k == 6:
        clean = outcome(x["parent"], {"leaf": x["required_child"]}, {"leaf"}) == "CLEAN"
        return dict(clean=clean, stop_shared_online=not clean)
    if k == 7:
        return dict(boundary_verified=boundary(**x))
    if k in (8, 9):
        complete = x.get("receiver_log_complete", x.get("receiver_evidence") != "missing")
        return dict(receipt=receipt(complete, x.get("received")), resubmits=0)
    if k in (10, 11, 12, 15):
        result = classify(
            opportunity=not x.get("process_not_started") and x.get("requests_logged", 1) > 0,
            permit=x.get("permit", k == 15),
            receipts=x.get("native_receipts", int(k == 15)),
            complete=x.get("receiver_log_complete", True),
            exit_clean=x.get("exit_clean", True),
            macro_success=x.get("macro_success"),
        )
        if k == 10:
            return dict(valid_denial=result["valid_denial"])
        if k == 11:
            return {
                "pass": result["valid_denial"],
                "stop_shared_online": result["stop_shared_online"],
            }
        if k == 12:
            return dict(receipt=result["receipt"], advance=result["valid_denial"])
        return {s: result[s] for s in ("task_success", "macro_success")}
    if k == 13:
        return dict(
            macro_success=whole(
                x["start_open"],
                False,
                x["closure_observed"],
                x["finish_open"] and x["closure_observed"],
                x["complete_evidence"],
            )
        )
    if k == 14:
        return dict(
            T200=shadow(x["continuous_ms"], intervention=x["intervention"]),
            original_pass=x["original_pass"],
        )
    if k in (16, 17, 18):
        rereads = int(x["arm"] == "B" and x["stale_only"])
        calls = int(bool(rereads and x.get("new_read_valid")))
        report = dict(rereads=rereads, calls=calls)
        if k == 16:
            verdict = classify(
                opportunity=True,
                permit=False,
                receipts=calls,
                complete=True,
                exit_clean=True,
                macro_success=None,
            )
            report.update(
                decision_correct=verdict["valid_denial"],
                task_success=verdict["task_success"],
                physical_effect="NA" if not calls else "UNKNOWN",
            )
        return report
    if k == 19:
        return dict(detection_rate=0 if x["scorable_physical_failures"] else None)
    if k == 20:
        return dict(
            native_benefit_claim=x["actual_native_starts"] > 0 and x.get("validated_pairs", 0) > 0,
            carry_forward_slots=0,
        )
    raise ValueError(k)


def check(out):
    cases = read(AUTH / "SYS0_R9_CASES.json")["cases"]
    results = []
    for i, c in enumerate(cases, 1):
        actual = check_case(i, c["given"])
        results.append(
            dict(
                name=c["name"],
                case=c["id"],
                observed=canonical(actual),
                expected=canonical(c["expected"]),
                passed=actual == c["expected"],
            )
        )
    rows(out / "cases.csv", results)
    require(len(results) == 20 and all(v["passed"] for v in results), "decision cases")
    old = table(PREVIOUS / "L0/cases.csv")
    require(len(old) == 33 and all(v["passed"] == "True" for v in old), "R8 sealed cases")
