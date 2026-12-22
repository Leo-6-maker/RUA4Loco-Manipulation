from rua.backends.mock import MockBackend
from rua.core.types import HarnessConfig
from rua.harness.runtime import Runtime


def test_cleanup_single_cancel(monkeypatch):
    calls = []
    b = MockBackend()

    def broken():
        raise RuntimeError("link")

    monkeypatch.setattr(b, "step", broken)
    monkeypatch.setattr(b, "cancel", lambda: calls.append(1))
    assert not Runtime(b, HarnessConfig()).call("observe", {}).ok
    assert calls == [1]
