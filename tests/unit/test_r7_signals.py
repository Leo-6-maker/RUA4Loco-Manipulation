"""The documented mailbox prefix cannot authorize the full safety gate."""

import pytest


def test_no_hidden_fields(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r7_signals import scan_header

    x = [0.0, 0.0, 1.0, 0.0, 1.0, 0.04, 0.04, 0.081048, 0.04, 0.04, 15.0, 0.0, 0.0, 0.0, 27.0, 4.0]
    y = [
        0.002,
        0.002,
        2.0,
        1.0,
        2.0,
        0.003,
        0.03992,
        0.081048,
        0.04,
        0.04,
        15.0,
        0.0,
        0.0,
        0.0,
        27.0,
        4.0,
    ]
    result = scan_header(x, [(1, y)], 2, 0.003)
    assert result["header_S"] is None and not result["can_dispatch"]
    assert result["actuator_force"] == "UNOBSERVED" and result["complete_safety_gate"] == "UNKNOWN"
    with pytest.raises(ValueError, match="width"):
        scan_header(x, [(1, y + [0.1])], 2, 0.003)
    with pytest.raises(ValueError, match="receipt"):
        scan_header(x, [(1, y)], 3, 0.003)
