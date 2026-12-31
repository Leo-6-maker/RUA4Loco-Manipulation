"""CPU only. No spinning up, screening or replaying held-out tasks."""

from research.r37.records import ROOT, rows
from research.r39.design import blocks, matrix
from research.r39.stance import action


def test_static_registration():
    b = blocks()
    past = []
    for name in (
        "reports/r36b/inputs/PILOT32.csv",
        "reports/audit_r37/DEV8.csv",
        "reports/audit_r37/EVAL24.csv",
        "docs/plans/r38/blocks.csv",
    ):
        past.extend(rows(ROOT / name))
    for fields in [("phase", "shift"), ("vision_seed",)]:
        keys = {tuple(r[k] for k in fields) for r in b}
        assert len(keys) == len(b) == 46 and keys.isdisjoint(
            tuple(x[k] for k in fields) for x in past
        )
    assert sum(int(x["n_arms"]) for x in b) == 108 and all(
        x["physical_authorized"] == "0" for x in b
    )
    assert [(x["block_id"], x["arm"]) for x in matrix("39G0")] == [
        (r["block_id"], r[f"arm_{i}"]) for r in b[:6] for i in (1, 2)
    ]


def test_only_eligible_current_stance():
    r = [0.0] * 52
    r[0], r[1], r[2], r[4], r[5], r[28], r[45] = 404, 4.04, 4.04, 2, 2, 15, 54
    assert action(404, 0, True, r) == "reject" and action(404, 30, True, r) == "wait"
    r[0] = 434
    assert action(404, 30, True, r) == "reject"
    r[45] = 55
    assert action(404, 30, True, r) == "recompute"
    r[0] = 435
    assert action(404, 30, True, r) == "reject"
    r[0] = 421
    for k, v in [(28, 7), (38, 1), (41, -0.08), (43, 0.035), (45, 54)]:
        c = r.copy()
        c[k] = v
        assert action(404, 30, True, c) == "wait"
    assert action(404, 30, False, r) == "revoked"
    for k, v, why in [
        (4, 3, "revoked"),
        (2, 4, "stale"),
        (7, 1, "busy"),
        (0, 4200, "deadline"),
        (29, 1, "protection"),
    ]:
        c = r.copy()
        c[k] = v
        assert action(404, 30, True, c) == why
