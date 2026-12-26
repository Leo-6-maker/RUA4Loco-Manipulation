"""B4.2 uses archived prefixes only. No simulator or XR SDK is needed."""

import json

import pytest

from research.r35b.b4 import votes as v


def test_committed_recount():
    arms, cuts, unseen = [
        v.read_rows(v.HERE / name) for name in ("arms.csv", "cuts.csv", "rejected.csv")
    ]
    data = v.files(arms, cuts, unseen)
    for k, value in data.items():
        assert value == (v.HERE / k).read_bytes(), k
    s = json.loads(data["summary.json"])
    assert (s["adjacent"], s["gap7"]["n"], s["first_differences"]) == (414, 20, 6)
    assert s["actual"]["n"] == 427 and s["actual"]["excluded"] == 11
    assert s["actual"]["opinions"]["busy"] == s["actual"]["opinions"]["id_changed"]
    assert [s["actual"]["opinions"][k]["veto_drive"] for k in v.VOTERS] == [0, 0, 0, 9]
    assert [s["actual"]["opinions"][k]["miss_busy"] for k in v.VOTERS] == [10, 0, 0, 0]
    assert len(cuts) == 1811 and all(c["busy_bit"] == c["changed_bit"] for c in cuts)
    assert sum(c["unconfirmed"] for c in cuts) == 77
    assert all(
        x["authoritative_online_nack_ns"] is None
        and x["busy_log_ns"] < x["current_gate_ns"] < x["receiver_audit_after_eof_ns"]
        for x in unseen
    )
    lookup = {a["run_id"]: a for a in v.divergences(arms)}
    for a in arms:
        if a.get("gap") == 7:
            assert a["generated_ns"] < a["prior_rx_ns"] < a["arrival_ns"]
            assert a["tick"] == a["prior_rx"] == a["seen_tick"] - 1
        if a["r1"] == "selection_unobserved":
            assert a["tick"] > lookup[a["run_id"]]["r1_tick"]
    cuts[-1]["common"] = "tamper"
    with pytest.raises(ValueError, match="actual cut"):
        v.files(arms, cuts, unseen)


def test_synthetic():
    f = v.fixtures()
    assert [tuple(case[k] for k in v.VOTERS) for case in f["cases"].values()] == [
        ("allow", "arm_busy", "allow", "arm_busy"),
        ("allow", "allow", "changed", "allow"),
        ("allow", "allow", "allow", "selection_unobserved"),
    ]
    rx = f["settlement"]
    assert rx["busy_record"]["offline"] == "rejected"
    assert rx["no_record"]["offline"] == "unknown"
    assert rx["rpc_lost"]["session_fenced"]
    assert all(row["diagnostic_r1"] == "selection_unobserved" for row in rx.values())


@pytest.mark.parametrize(
    "index,val,age,why",
    [
        (0, 4200, 0, "deadline"),
        (2, 0.07, 0, "stale_capture"),
        (4, 3, 0, "invalid_mode"),
        (5, 2, 0, "invalid_epoch"),
        (7, 1, 100_000_001, "feedback_stalled"),
        (28, 14, 0, "stance"),
        (29, 1, 0, "protected or invalid feed"),
        (7, 1, -1, "clock_regression"),
    ],
)
def test_common_first(index, val, age, why):
    row = [0] * 52
    row[0], row[1], row[2], row[4], row[5], row[6], row[14], row[28], row[45], row[51] = (
        10,
        0.1,
        0.1,
        2,
        1,
        101,
        1,
        15,
        55,
        1,
    )
    proposal = row.copy()
    row[6], row[7] = 102, 1
    row[index] = val
    packet = (1, 103, 1, 0, 0, 0.05, 0.45, 0, 0, 0, 0, 0)
    assert set(v.votes(proposal, row, packet, v.PriorArm(102, 1, 8), age).values()) == {why}
