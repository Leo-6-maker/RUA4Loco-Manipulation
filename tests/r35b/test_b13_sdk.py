"""No SDK launch in pytest. Validate the committed real-SDK receipts and counterexamples."""

import json
import runpy
from pathlib import Path

import pytest

SDK = runpy.run_path(str(Path(__file__).resolve().parents[2] / "research/r35b/b13_sdk.py"))


def saved():
    return json.loads(SDK["PUBLIC"].read_bytes())


def test_exact_reconstruction_and_saved_cases():
    data = saved()
    SDK["verify"](data)
    original = SDK["archived_adapter"](SDK["ADAPTER"].read_text())
    assert SDK["sha"](original) == data["old_adapter"]
    assert SDK["sha"](SDK["ADAPTER"].read_bytes()) == data["adapter"]
    assert (
        b"/home/" not in SDK["PUBLIC"].read_bytes()
        and b"token" not in SDK["PUBLIC"].read_bytes().lower()
    )
    with pytest.raises(ValueError):
        SDK["archived_adapter"](SDK["ADAPTER"].read_text() + "\n")


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "duplicate",
        "moved_owner",
        "changed_payload",
        "post_fence_write",
        "withdrawn_sent",
        "wrong_stop",
        "legacy_fixed",
        "false_positive",
        "random_terminal",
        "altered_ack",
        "unknown_resolved",
        "replaced_journal",
        "new_id_allowed",
        "duplicate_sink",
        "sink_after_disconnect",
        "resend",
        "extra_progress",
    ],
)
def test_reject_false_sdk_receipts(change):
    data = saved()
    c = data["cases"]
    veto, fresh, denied, stop = c["withdrawal_and_stop"]["xr"]["requests"]
    loss = c["lost_ack"]
    if change == "missing":
        c.pop("dispatch_false")
    elif change == "duplicate":
        c["lost_request"]["xr"]["session"] = loss["xr"]["session"]
    elif change == "moved_owner":
        fresh["owner"] = stop["owner"]
    elif change == "changed_payload":
        fresh["payload_sha256"] = "0" * 64
    elif change == "post_fence_write":
        denied["sent"] = True
    elif change == "withdrawn_sent":
        veto["sent"] = True
    elif change == "wrong_stop":
        stop["tool"] = "move"
    elif change == "legacy_fixed":
        c["legacy_failure"]["callbacks"].append(2)
    elif change == "false_positive":
        c["dispatch_false"]["xr"]["requests"][0]["terminal"] = "succeeded"
    elif change == "random_terminal":
        loss["xr"]["requests"][0]["terminal"] = "succeeded"
    elif change == "altered_ack":
        loss["dropped"]["latency_ms"] = 999
    elif change == "unknown_resolved":
        loss["restart"]["journal"][0]["state"] = "sent"
    elif change == "replaced_journal":
        loss["restart"]["after"][0]["request"] = 12
    elif change == "new_id_allowed":
        loss["restart"]["blocked"].pop()
    elif change == "duplicate_sink":
        loss["memory"] *= 2
    elif change == "sink_after_disconnect":
        c["lost_request"]["memory"] = loss["memory"]
    elif change == "resend":
        loss["relay"].append(loss["relay"][0])
    elif change == "extra_progress":
        fresh["states"].append("succeeded")
    with pytest.raises(ValueError):
        SDK["verify"](data)
