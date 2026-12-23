from dataclasses import replace
from time import monotonic_ns

import pytest

from rua.backends.step_runtime import Quota, StepRuntime


def test_no_second_grant_or_stale_permit():
    end = monotonic_ns() + 2_000_000_000
    request = Quota("one", 1, "a", 3, end)

    def trace(event, frame):
        if event == "catchup":
            with pytest.raises(RuntimeError, match="busy"):
                rt.advance(request)

    rt = StepRuntime("one", 1, end, trace)
    for bad in (dict(target_step=0), dict(epoch=2), dict(run_id="two"), dict(deadline_ns=0)):
        with pytest.raises(ValueError):
            rt.advance(replace(request, **bad))
    first = rt.advance(request, 100)
    assert first.step == 3 and rt.current(first)
    with pytest.raises(ValueError, match="conflict"):
        rt.advance(replace(request, target_step=4))
    last = rt.advance(replace(request, request_id="b", target_step=4))
    assert rt.advance(request) == first == rt.query(request) and not rt.current(first)
    assert rt.state().step == 4 and rt.current(last)
    with pytest.raises(RuntimeError, match="unknown"):
        rt.query(replace(request, request_id="lost"))
    with pytest.raises(RuntimeError, match="frozen"):
        rt.advance(replace(request, request_id="c", target_step=5))


def test_wall_timeout_survives_pause():
    rt = StepRuntime("one", 1, monotonic_ns(), lambda *_: None)
    with pytest.raises(TimeoutError):
        rt.monitor()
    assert rt.state().step == 0


def test_sealed_tick_5128_requires_source_clock_domain():
    from types import SimpleNamespace

    from rua.backends.step_runtime import source_stamp

    raw = 10.256000000000094
    source = source_stamp(SimpleNamespace(sim_s=raw))
    assert source == 10.256 and source - raw < 0
    assert round(raw * 1e9) / 1e9 - source == 0
