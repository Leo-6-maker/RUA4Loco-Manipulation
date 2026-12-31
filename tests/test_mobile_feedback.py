"""Check task advice separately from transport and live assignment authorization."""

from pathlib import Path
from runpy import run_path

import pytest

from rua.agents.mobile_feedback import feedback


@pytest.mark.parametrize(
    ("status", "action"),
    [
        ("ready", "inspect_goals"),
        ("queued", "wait"),
        ("running", "wait"),
        ("cancel_requested", "wait"),
        ("settling", "wait"),
        ("unknown", "reconcile"),
        ("safety", "stop"),
        ("closed", "stop"),
    ],
)
def test_nonterminal_or_blocked_never_reports_success(status, action):
    view = dict(status=status, at42=True, measured_exit42=True, full_acceptance=True, complete=True)
    result = feedback(view)
    assert result["next_action"] == action
    assert result["diagnostic"] != "complete"


def test_only_verified_intersection_is_complete():
    view = dict(
        status="verified", at42=True, measured_exit42=True, full_acceptance=True, complete=True
    )
    assert feedback(view)["diagnostic"] == "complete"
    for field in ("at42", "measured_exit42", "full_acceptance", "complete"):
        for invalid in (False, None, 1, "true"):
            assert feedback(view | {field: invalid})["diagnostic"] != "complete"
    partial = feedback(view | {"measured_exit42": None, "complete": False})
    assert partial["diagnostic"] == "withdrawal_unconfirmed"
    assert partial["next_action"] == "request_review"


def test_delivery_does_not_imply_acceptance_or_allow_a_retry():
    view = dict(status="failed", at42=True, full_acceptance=False, complete=False)
    result = feedback(view)
    assert result["evidence"] == {"delivery": "yes", "withdrawal": "unknown", "acceptance": "no"}
    assert result["diagnostic"] == "delivered_without_acceptance"
    assert result["next_action"] == "request_review"


def test_no_free_text_or_physical_conclusions_from_a_suspected_drop():
    view = dict(status="refused", reason="suspected_drop", complete=False)
    assert feedback(view)["diagnostic"] == "suspected_drop"
    assert feedback(view)["evidence"]["delivery"] == "unknown"
    assert feedback(view)["next_action"] == "request_review"
    assert feedback(view | {"reason": "untrusted host details"})["diagnostic"] == "refused"
    assert feedback(dict(status="cancelled"))["diagnostic"] == "cancelled"


def test_archived_r42b_coverage_without_live_claims():
    path = Path(__file__).resolve().parents[1] / "research/rua_llm/feedback_audit.py"
    assert run_path(str(path))["audit"]()["counts"] == {
        "rows": 251,
        "raw_at42": 154,
        "public_at42": 153,
        "triple_positive": 111,
        "withheld": 1,
    }
