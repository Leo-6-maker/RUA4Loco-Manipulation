"""Online gate has two possible paths. Test receivers never establish either one."""

from pathlib import Path

from r7_common import lines, rows
from r8_campaign import table
from r9_campaign import DIAGNOSTICS, LAUNCH, ROOT, WS, read, require, save, sha, stage
from r9_diagnostics import summary
from r9_exit import decision


def judge():
    combined = table(ROOT / "X0/previous.csv")
    identities = []
    for name in DIAGNOSTICS:
        p = ROOT / name
        v = summary(p)
        ident = read(p / "identity.json")
        identities.append(ident["binaries"])
        clocks = lines(p / "listener.jsonl")
        last = next(e for e in reversed(clocks) if e["kind"] == "CALLBACK")
        interrupted = next(e for e in clocks if e["kind"] == "INTERRUPT")
        sent = read(p / "account.json")["closure"]["sent_ns"][0]
        trace = read(p / "trace_summary.json")
        signals = (p / "launch.log").read_text().count("sending signal 'SIGINT'")
        require(
            trace["counts"]["ros2:rcl_take"] == v["callbacks"] == v["rmw_takes"] and signals == 1,
            "callback/trace disagreement",
        )
        v.update(
            rcl_take=trace["counts"]["ros2:rcl_take"],
            signals=signals,
            context_at_interrupt=interrupted["ok"],
            request_to_interrupt_ms=(interrupted["ns"] - sent) / 1e6,
            callback_to_interrupt_ms=(interrupted["ns"] - last["ns"]) / 1e6,
            application_deliveries_complete=v["sends_before_request"] == v["callbacks"],
            exact_waitset_ready_time="UNKNOWN",
            leaf_signal_delivery="UNKNOWN",
        )
        combined.append(v)
    require(
        all(i == identities[0] for i in identities)
        and all(sha(Path(k)) == v for k, v in identities[0].items()),
        "runtime changed",
    )
    # Check installed candidates before ruling out a distinct supported alternative.
    overlay = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/launch" / LAUNCH.name
    sources = [
        overlay,
        LAUNCH,
        WS / "run.sh",
        WS / "smoke_test.py",
        WS / "local_mujoco/live.py",
        WS / "validation/wbc.log",
        WS / "VALIDATION.md",
        WS / "local-logs/smoke/wbc.log",
        WS / "install/share/go2_x5_ocs2/README.md",
        WS / "install/share/go2_x5_planning/README.md",
    ]
    require(sha(overlay) == sha(LAUNCH), "overlay")
    checks = dict(
        caller_fault=False,
        distinct_management=False,
        representative_same_provider_different_path=False,
        known_stop_and_no_pending=True,
        complete_historical_leaf_codes=True,
        known_original_teardown_safety=False,
        test_receiver_only=True,
        original_trigger_isolated=False,
    )
    choice = decision(
        corrected=checks["caller_fault"],
        distinct=checks["distinct_management"],
        matched=checks["representative_same_provider_different_path"],
        shared=True,
        common=checks["known_original_teardown_safety"],
    )
    return combined, dict(
        **choice,
        checks=checks,
        historical_result="SAFETY_STOP",
        matched_reproduction=False,
        missing="Same installed provider under representative traffic with independently supported teardown that isolates the suspect take path.",
        historical_scope="same launch still sends SIGINT to spinning manager",
        candidate_sources={str(f): sha(f) for f in sources},
        unused=dict(D1="idle scope already in R8 D4", D3="no distinct corrective hypothesis"),
        native_starts=0,
    )


if __name__ == "__main__":
    coverage, gate = judge()
    with stage("X1", ["X0", *DIAGNOSTICS], sha(ROOT / "M0/contract.json")) as (out, res):
        save(out / "gate_decision.json", gate)
        rows(out / "exit_coverage.csv", coverage)
        res.append(
            gate["ONLINE_GATE"]
            + " / "
            + gate["PATH_EVIDENCE"]
            + " / historical cause "
            + gate["ROOT_CAUSE"]
        )
