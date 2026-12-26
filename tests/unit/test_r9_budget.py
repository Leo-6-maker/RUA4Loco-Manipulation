"""Regression for the exact time offsets at the first R9 guard."""


def test_deadline_respects_initial_reference_even_if_precheck_is_later(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from r9_macro import request_deadline

    # Relative seconds from the original hand sample to the guard log.
    age = 0.001631167
    deadline = request_deadline(age, 0.0, 0.5)
    assert age < deadline <= 0.5
