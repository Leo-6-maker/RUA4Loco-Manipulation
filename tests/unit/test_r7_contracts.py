"""The saved native EE callback includes a mode, unlike the two-element policy cache."""

import pytest


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ([14.0, [0.1, 0.2, 0.3, 0, 0, 0, 1], 1], True),
        ([14.0, [0.1, 0.2, 0.3, 0, 0, 0, 1], 0], False),
        ([14.0, [0.1, 0.2, 0.3, 0, 0, 0, 1]], False),
        ([14.0, [0.1, 0.2, 0.3], 1], False),
    ],
)
def test_ee_enabled(monkeypatch, message, expected):
    monkeypatch.syspath_prepend("scripts")
    import r7_contracts

    if expected:
        assert r7_contracts.enabled_ee(message) == (message[0], message[1])
    else:
        with pytest.raises(ValueError):
            r7_contracts.enabled_ee(message)
