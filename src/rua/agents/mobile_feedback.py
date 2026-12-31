"""Read-only interpretation of public task evidence. No retry or motion authority."""

_FIELDS = {"delivery": "at42", "withdrawal": "measured_exit42", "acceptance": "full_acceptance"}
_PROGRESS = {
    "ready": ("idle", "no_task", "inspect_goals"),
    "queued": ("executing", "queued", "wait"),
    "running": ("executing", "running", "wait"),
    "cancel_requested": ("executing", "cancellation_pending", "wait"),
    "settling": ("settling", "awaiting_receipt", "wait"),
    "safety": ("blocked", "protection", "stop"),
    "closed": ("blocked", "closed", "stop"),
}
_FAILURES = {
    "suspected_drop",
    "recovery_budget",
    "verification_exhausted",
    "claim_or_receipt",
    "missed_deadline",
}


def _code(value):
    return "yes" if value is True else "no" if value is False else "unknown"


def _guidance(view, evidence):
    status = view.get("status")
    if status in _PROGRESS:
        return _PROGRESS[status]
    if status == "unknown":
        return "blocked", "missing_evidence", "reconcile"
    if status not in ("verified", "failed", "refused", "cancelled"):
        return "blocked", "unrecognized_status", "request_review"

    if status == "verified":
        if evidence["delivery"] == evidence["acceptance"] == "yes":
            if view.get("complete") is True and evidence["withdrawal"] == "yes":
                return "terminal", "complete", "report"
            if view.get("complete") is False and evidence["withdrawal"] != "yes":
                return "terminal", "withdrawal_unconfirmed", "request_review"
        return "blocked", "inconsistent_evidence", "reconcile"

    if evidence["acceptance"] == "yes" or view.get("complete") is True:
        return "blocked", "inconsistent_evidence", "reconcile"
    if evidence["delivery"] == "yes":
        return "terminal", "delivered_without_acceptance", "request_review"
    if status == "cancelled":
        return "terminal", "cancelled", "report"
    reason = view.get("reason")
    return "terminal", reason if reason in _FAILURES else status, "request_review"


def feedback(view: dict) -> dict:
    """Use a host-owned snapshot only. Neither unknown nor 'no' means a retry is safe."""
    evidence = {name: _code(view.get(field)) for name, field in _FIELDS.items()}
    phase, diagnostic, action = _guidance(view, evidence)
    return dict(phase=phase, evidence=evidence, diagnostic=diagnostic, next_action=action)
