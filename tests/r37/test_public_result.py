"""CPU-only counterexamples. No arm selection, network or physical execution."""

import copy
import itertools

import pytest

from research.r37 import recount, stats, witness


def sample():
    return dict(
        n=21000,
        ended=True,
        safety=dict(
            min_m=0.25,
            max_m=0.31,
            max_tilt=5,
            peak_solve_ms=60,
            collision=0,
            floor=0,
            feet=0,
            first=None,
            stop=[],
            exit=0,
        ),
        grip=[[500, 0.01], [15700, 0.04]],
        contact=[[700, 15730], [15900, 15905]],
        both=[[720, 812], [820, 15250]],
        free=[[740, 15500]],
        high=[[730, 15400]],
        b=[[15500, 21000]],
        align=[[15700, 21000]],
        slow=[[16500, 21000]],
        exits=[
            dict(
                opened=15700,
                moves=[[15800, "submit", 0.12, 0.6]],
                geometric_spans=[[16075, 16100], [20900, 21000]],
            )
        ],
    )


def test_third_judge():
    p = sample()
    r, attempts = witness.compute(p, "F4", 4200)
    check_keys = ["measured_exit42", "delivered_exit42", "at42", "credible_claim", "safe"]
    assert all(r[x] is True for x in check_keys)
    assert attempts[0]["lift"] == 740 and attempts[0]["passive"] == 1
    assert r["exit_confirmed_ms"] == 32200
    q = copy.deepcopy(p)
    q["exits"][0]["geometric_spans"][0][0] += 1
    assert witness.compute(q, "F4", 4200)[0]["measured_exit42"] is False
    q["exits"][0]["geometric_spans"][0] = [16090, 16130]
    assert witness.compute(q, "F4", 4200)[0]["measured_exit42"] is False
    q["exits"][0]["geometric_spans"] = [[16060, 16090], [20900, 20999]]
    assert witness.compute(q, "F4", 4200)[0]["delivered_exit42"] is False
    assert witness.compute(q, "F4", 4200)[0]["at42"] is True


def test_no_borrowing_or_shortcut():
    p = sample()
    p["grip"].append([15810, 0.01])
    r, attempts = witness.compute(p, "F4", 4200)
    assert not r["at42"] and not r["last_chain"] and not r["measured_exit42"]
    assert attempts[0]["passive"] == 0 and len(attempts) == 2
    p = sample()
    p["contact"] = [[700, 15700]]
    assert not witness.compute(p, "F4", 4200)[0]["at42"]
    p = sample()
    p["high"] = [[710, 740]]
    assert not witness.compute(p, "F4", 4200)[0]["at42"]
    p = sample()
    p["slow"] = [[16500, 20999]]
    r, _ = witness.compute(p, "F4", 4200)
    assert not r["at42"] and not r["credible_claim"] and r["bad_speed"] == 1
    assert witness.compute(p, "F4", 4199)[0]["credible_claim"]
    p["safety"].update(first=21008, stop=[[21008, "self_collision"]])
    r, _ = witness.compute(p, "F4", 4199)
    assert not r["at42"] and not r["measured_exit42"] and r["credible_claim"]


def test_missing_safety_and_boundary():
    p = sample()
    p["ended"] = False
    r, _ = witness.compute(p, "F4", 4200)
    assert r["at42"] is None and r["measured_exit42"] is None
    p["safety"].update(first=4000, peak_solve_ms=101.0)
    r, _ = witness.compute(p, "F4", 4200)
    assert r["at42"] is False and r["credible_claim"] is False
    with pytest.raises(ValueError):
        witness.compute(p, "F4", 4201)
    p["safety"].update(first=None)
    with pytest.raises(ValueError):
        witness.compute(p, "F4", 4200)
    with pytest.raises(ValueError):
        witness.decode([[0, 3], [2, 8]], 10)


def test_joint_bootstrap_against_enumeration():
    vec = [(1, 1, 0), (0, -1, 0), (-1, -1, -1), (1, 0, 0)]
    exact = stats.bootstrap(vec)
    for index in range(3):
        column = [v[index] for v in vec]
        draws = sorted(sum(s) * 25 for s in itertools.product(column, repeat=4))
        assert (
            exact[index]
            == [draws[6], draws[249]]
            == recount.limits(4, column.count(1), column.count(-1))
        )
    assert stats.exact(0, 0) is None
    assert stats.exact(0, 8) == 1 / 128


def test_indeterminate_pair_not_a_win():
    a = dict(order=1, stage="D", block_id="a", template="F4", delay_ms=0, at42=True)
    b = dict(order=2, at42=None)
    pair = stats.comparison(dict(C3=a, C0=b), "at42", "C0")
    assert pair["credited_delta"] == 1 and pair["min_delta"] == 0 and pair["max_delta"] == 1
    assert pair["result"] == "unknown"
    a["at42"] = None
    pair = stats.comparison(dict(C3=a, C0=b), "at42", "C0")
    assert (pair["min_delta"], pair["max_delta"]) == (-1, 1)
