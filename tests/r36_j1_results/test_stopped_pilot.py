"""CPU-only counterexamples for the stopped trial. No production events read."""

import itertools
import math
from collections import Counter
from copy import deepcopy

import numpy as np
import pytest

from research.r36_j1_results import measure, summary
from research.r36_j1_results.audit_io import ROOT, parse, read
from research.r36_j1_results.figure import figure
from research.r36_j1_results.mechanisms import votes
from research.r36_j1_results.pairs import physical
from research.r36_j1_results.placement_trace import signal
from research.r36_j1_results.recount import RESULT, check_rows, verify


def grip(t, width):
    return dict(event="grip", tick=str(t), grip=str(width))


def valid():
    s = np.zeros((measure.END, 64))
    s[:, 10] = 0.3
    s[:, 4] = 15
    s[:, 49:52] = [0.425, 0.9, 0.522]
    s[:, 61] = 4
    s[5:19, 59] = 3
    s[6:11, 61] = 0
    s[6:11, 51] = 0.58
    return s, [grip(1, 0.0), grip(3, 0.044)], measure.goals("F2")


def test_stable_but_protected_is_known_failure():
    s, e, g = valid()
    facts, _, w = measure.endpoint(s[:18883], e, g, [(18883, "table_collision")], True, 2)
    assert facts["collision"] and facts["safety_stop"] and facts["at42"] is False
    assert facts["floor_drop"] is facts["physical_window_42"] is None
    assert w.any() and facts["violation_step"] == 18883
    clean, _, _ = measure.endpoint(s[:-1], e, g, [], True, 0)
    assert clean["at42"] is clean["safe"] is None


def test_safety_during_drain_blocks_a_delivered_last_window():
    s, e, g = valid()
    end = np.concatenate((s, s[-20:]))
    v, _, _ = measure.endpoint(end, e, g, [(21020, "table_collision")], True, 2)
    assert v["physical_window_42"] and v["at42"] is False


def test_valid_release_needs_lift_support_and_contact_at_the_same_instant():
    s, e, g = valid()
    assert measure.endpoint(s, e, g)[0]["at42"]
    s[6:11, 61] = 4
    s[11:14, 61] = 0
    s[11:14, 51] = 0.57999999
    v, _, _ = measure.endpoint(s, e, g)
    assert v["grasp"] and not v["lift"] and not v["at42"]


def test_exact_window_and_target_reset():
    s, e, g = valid()
    s[:, 49] = 0.425
    s[20899, 56] = 0.015
    assert measure.endpoint(s, e, g)[0]["at42"]
    s[20900, 56] = 0.015
    v, _, _ = measure.endpoint(np.concatenate((s, s[-300:])), e, g)
    assert v["bad_speed"] == 1 and not v["at42"]
    s[20900, 56] = np.nextafter(0.015, 0)
    assert measure.endpoint(s, e, g)[0]["at42"]
    assert not measure.endpoint(s, e, measure.goals("F4"))[0]["at42"]
    w = measure.pass_windows(np.ones(21000, dtype=bool), measure.goals("F4"))
    assert w[5299] and not w[5300:5400].any() and w[5400]


def test_later_regrasp_revokes_the_previous_chain_and_censors_passive_retouch():
    s, e, g = valid()
    e.extend([grip(120, 0), grip(125, 0.044)])
    s[600:630, 59] = 1
    facts, a, w = measure.endpoint(s, e, g)
    assert w[599] and not w[601] and not facts["at42"]
    assert a[0]["retouch_ms"] is None and a[0]["passive_rises"] == 0
    s[599, 59] = 1
    assert measure.endpoint(s, e, g)[1][0]["retouch_ms"] == 1198


def test_asynchronous_physics_excludes_host_timing_and_counts_poststep_jaw():
    s, _, _ = valid()
    q = s.copy()
    q[:, 63] = 1.0
    q[:, 3] = 1.0
    assert physical(q, s)["first_state_ms"] is None
    q[35, 46] = 1e-9
    q[857, 17] = 0.001
    d = physical(q, s)
    assert (d["first_state_ms"], d["first_tcp_1mm_ms"]) == (70, 1714)


def test_writer_checks_both_and_never_reclassifies_absence_as_receipt():
    f = [0] * 53
    f[4:6] = [2, 1]
    f[28] = 15
    f[45] = 55
    f[-1] = 50
    assert votes(f, 1, 1, 60, None, 42) == ("allow", "selection_unobserved")
    f[7] = 1
    assert votes(f, 1, 1, 60, None, 42) == ("allow", "arm_busy")
    f[1] = 0.026
    assert votes(f, 1, 1, 60, None, 42) == ("stale_capture",) * 2
    f[0] = 4200
    assert votes(f, 1, 1, 60, None, 42) == ("deadline",) * 2
    assert votes(f, 1, 3, 60, None, 42) == ("invalid_epoch",) * 2


def test_visible_proxy_rejects_late_and_old_generation_activity():
    a = dict(propose=0, check=0, state="sent", epoch=2, cid=3, payload=[0, 0, -0.141])
    b = dict(a, cid=5, check=1)
    c = dict(a, cid=6, check=2, state="withdrawn")
    cur = dict(check=3, epoch=2, payload=[0, 0, 0.110])
    frames = [[0] * 52 for _ in range(4)]
    for i, f in enumerate(frames):
        f[0] = i
        f[4:6] = [2, 2]
        f[10] = 0.60
    frames[1][6] = 3
    frames[2][5:7] = [1, 5]
    frames[3][10] = 0.53
    facts = signal([a, b, c], cur, frames)
    assert facts["sent_margin_mm"] < 0 < facts["proxy_margin_mm"] and facts["prior_ids"] == [3]
    with pytest.raises(ValueError, match="noncausal"):
        signal([a, b], cur, frames + frames[:1])


def test_exact_resampling_includes_signed_two():
    data = [[-2, 1, 2], [-1, 1]]
    vals = [
        sum(x + y) / 5
        for x in itertools.product(data[0], repeat=3)
        for y in itertools.product(data[1], repeat=2)
    ]
    vals.sort()
    assert summary.percentiles(data) == [vals[math.ceil(n * len(vals)) - 1] for n in (0.025, 0.975)]
    assert summary.exact(0, 0) == summary.exact(1, 0) == 1
    assert summary.exact(8, 0) == 0.0078125


def test_itt_and_evaluable_blocks_are_distinct():
    totals, *_ = verify()
    primary = totals["statistics"]["at42"]
    assert primary["11-S"]["credit"]["wins"] == 1
    assert primary["11-S"]["complete"]["wins"] == 0
    assert primary["11-01"]["complete"]["positive_blocks"] == ["P05"]
    assert primary["11-10-01+00"]["complete"]["mcnemar_exact"] is None
    assert primary["11-01"]["bounds"] == [-26 / 32, 28 / 32]
    assert totals["arms"]["01"]["costs"]["wall_ms"]["per_observed_delivery"] is None
    assert totals["arms"]["01"]["costs"]["seal_ms"]["per_observed_delivery"] > 60000


def test_no_unknown_conversion_and_no_skipped_slot():
    rows = read(RESULT / "evidence/ledger.json")
    for i, k, value in [
        (21, "caller_received", False),
        (22, "at42", False),
        (0, "arm", "10"),
        (21, "at42", None),
    ]:
        bad = deepcopy(rows)
        bad[i][k] = value
        with pytest.raises(ValueError):
            check_rows(ROOT, bad)
    with pytest.raises(ValueError):
        parse('{"A": 1,"A": 2}')


def test_public_charts_end_at_measured_pose():
    src = (RESULT / "index.html").read_text(encoding="utf-8")
    assert figure(src) == (RESULT / "contacts.svg").read_text(encoding="utf-8")
    samples = parse(
        src.split('<script id="raw" type="application/json">', 1)[1].split("</script>", 1)[0]
    )
    assert Counter(i["status"] for i in samples["ledger"]) == {
        "complete": 21,
        "safety_stop": 1,
        "not_started_after_stop": 138,
    }
    x, y, c = samples["examples"]
    assert (x["order"], y["order"], c["order"]) == (22, 21, 19)
    assert x["max_t"] == x["keyframes"][-1][0] == 37764
    assert y["max_t"] == c["max_t"] == 41998
    assert x["keyframes"][-1][10] == 0.220
    assert len(samples["prior"]) == 474
    assert x["milestones"]["余量首负"] == 35820
    assert len(x["checks"]) == 8
    assert x["checks"][5] == [1106, 35820, 5, -15.437, -4.132, 11.306]
    assert {d[1] for d in x["checks"]}.issubset({s[0] for s in x["keyframes"]})
    assert [int(u["cid"]) for u in samples["reversals"]] == [1098, 1110]


def test_extra_age_surcharge_can_change_a_near_boundary_d3_choice():
    from research.r36_j1_results.clocks import budget

    # Synthetic case only. An apparent absence of flips must not be hardwired.
    view = dict(bx=0, by=0.9, yaw=0, ox=0.364, oy=0.9, gx=0.425, gy=0.9, tick=2100)
    assert budget(view, 0)["action"] == "ARM"
    assert budget(view, 3)["action"] == "BASE"
    assert budget(view, 7) == budget(view, 12)
    with pytest.raises(ValueError):
        budget(view, -3)


def test_early_alert_does_not_assume_busy_proposals_were_installed():
    from research.r36_j1_results.headroom import probe
    from research.r36_j1_results.recount import recompute_alerts

    rows = recompute_alerts(RESULT / "evidence/descent_checks.csv")
    candidate = [
        (d["order"], d["cid"])
        for d in rows
        if d["stage"] == "down" and d["headroom_if_accepted_then_cap_mm"] < 0
    ]
    assert len(candidate) == 8
    assert candidate[-3:] == [("22", "1106"), ("22", "1107"), ("22", "1108")]
    at_limit = [
        d
        for d in rows
        if d["headroom_before_cap_mm"] is not None and d["headroom_before_cap_mm"] < 0
    ]
    assert [(d["order"], d["cid"]) for d in at_limit] == [("22", str(i)) for i in range(1107, 1111)]
    v = next(i for i, x in enumerate(rows) if x["order"] == "22" and x["cid"] == "1106")
    tail = [x for x in rows[: v + 1] if x["order"] == "22" and int(x["cid"]) >= 1101]
    assert probe(tail)[-1]["prior_visible"] == [1101, 1102, 1103, 1104, 1105]
    assert (
        probe(tail[:-1] + [dict(tail[-1], prior_seen_tick="NA")])[-1][
            "headroom_if_accepted_then_cap_mm"
        ]
        > 0
    )
    with pytest.raises(ValueError):
        probe(tail[:-1] + [dict(tail[-1], prior_seen_tick="3583")])
