"""No old action may be counted as a confirmation or a recovery."""

from collections import Counter


def test_no_slot_borrowing(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r7_limits import allocation

    t, p = allocation()
    assert len(t) == len({row["slot"] for row in t}) == 20
    assert all(
        row["state"] == "BLOCKED" and row["attempted"] == row["publications"] == 0 for row in t
    )
    assert Counter((x["condition"], x["order"]) for x in p) == {
        ("nominal", "AB"): 1,
        ("nominal", "BA"): 1,
        ("stale", "AB"): 1,
        ("stale", "BA"): 1,
    }
    assert all(x["A_physical"] == x["B_physical"] == "NA" and not x["complete"] for x in p)


def test_fabricated_limitation(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r7_limits import fabricated

    cases = list(fabricated())
    assert [r["S_false"] for r in cases] == [False, True, True, True, True]
    assert [r["T_false"] for r in cases] == [False, False, False, True, True]
    assert cases[-1]["terminal"] == "LOST"


def test_recovery_validation(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    from r7_limits import scripted

    data = {x["case"]: x for x in scripted(tmp_path)}
    assert data["normal_B"]["rereads"] == 0 and data["old_B"]["rereads"] == 1
    assert data["old_A"]["fixture_requests"] == 0 and data["old_B"]["episode_success"]
    assert data["lost_close"]["pending"] == 1 and data["lost_close"]["fixture_requests"] == 2
    assert data["bad_exit"]["sequence_complete"] and not data["bad_exit"]["episode_success"]
    assert not any(row["native_publications"] for row in data.values())
