import pytest

from rua.evaluation.startup import before_locomotion


def test_only_completed_cycles_may_count():
    log = [
        (1, 3, 27, 1),
        (2, 10, 0, 1),
        (3, 3, 0, 2),
        (4, 10, 0, 2),
        (5, 3, 0, 3),
        (6, 10, 0, 3),
        (7, 3, 28, 4),
    ]
    pending = before_locomotion(log, 5.8, 2)
    assert pending.label == "WAIT" and pending.missing_cycles == 1
    full = before_locomotion(log, 6.5, 2)
    assert full.label == "COUNT_REACHED" and not full.mode_confirmed
    with pytest.raises(ValueError, match="unexpected command"):
        before_locomotion(log, 7, 2)
    with pytest.raises(ValueError, match="cycle gap"):
        before_locomotion(log[:2] + log[4:], 6, 2)
