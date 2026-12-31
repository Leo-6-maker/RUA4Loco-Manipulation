"""Public checks of the STOP denominator and clock-sensitive physical counterexamples."""

from research.r37.records import data, rows
from research.r38 import effects, recount


def test_unobserved_is_not_a_loss_or_delivery():
    tables, totals = recount.summarize()
    assert (totals["planned"], totals["started"], totals["finished"]) == (112, 22, 21)
    pairs = {v["block_id"]: v for v in tables["blocks"]}
    assert pairs["NR03"]["c_at42"] == "NA" and pairs["NR03"]["r_at42"] == "1"
    assert pairs["NR04"]["physical"] == "not_started" and pairs["NR04"]["assigned"]
    rs = {x["population"]: x for x in tables["paired"] if x["stage"] == "38R1"}
    assert (rs["assigned"]["minimum_pp"], rs["assigned"]["maximum_pp"]) == (-50, 25)
    assert (rs["started"]["minimum_pp"], rs["started"]["maximum_pp"]) == (-33.33333, 0)
    assert rs["both_known"]["known_mcnemar"] is None


def test_regrasp_and_handoff_need_distinct_endpoints():
    led = {(r["block_id"], r["arm"]): r for r in recount.audited().values()}
    held = led["NR02", "REC"]
    assert (
        held["bad_position"] == "0"
        and held["bad_chain"] == held["bad_pad"] == held["bad_support"] == "100"
    )
    assert held["at42"] == "0" and held["b_relift"] == "1"
    assert led["NR02", "C2"]["old_at42"] == "NA" and led["NR02", "C2"]["at42"] == "0"
    delivered = led["NA07", "C2"]
    assert delivered["old_at42"] == "NA" and delivered["at42"] == "1"
    assert delivered["signed_success"] == delivered["delivered_exit42"] == "0"
    assert delivered["caller_received"] == "1" and delivered["retract_phase_exit"] == "1"


def test_contact_and_visible_prefix_readout():
    summary = effects.derive()
    assert summary == data(recount.BASE / "effects.json")
    assert summary["prefixes"]["38A2"]["fork_ticks"] == {}
    assert summary["prefixes"]["38A1"]["fork_ticks"] == {"NA04": 2290}
    assert summary["prefixes"]["38R1"]["fork_ticks"] == {"NR02": 3220}
    for x in rows(recount.BASE / "impulse.csv"):
        assert int(x["aligned_retouch_ms"]) + 2 == int(x["passive_retouch_lag_ms"])
        assert int(x["off_ms"]) < int(x["cut_ms"])
    assert summary["passive"]["n"] == summary["passive"]["early_settled"] == 21


def test_feed_summary_is_independent_of_first_and_last_frame():
    from research.r38.tail import latency_ns

    assert latency_ns([9, 12, 1, 7]) == {"min": 1, "median": 8, "max": 12}
