"""CPython 3.12 code-local listener for the two original skill methods."""

import sys
from contextlib import contextmanager


@contextmanager
def targeted(observer, code, action):
    monitor = sys.monitoring
    ident = 3
    targets = (code, action)
    events = monitor.events

    def entered(c, offset):
        frame = sys._getframe(1)
        if c is not frame.f_code or c not in targets:
            raise RuntimeError("unexpected entry")
        observer(frame, "call", None)

    def returned(c, offset, result):
        frame = sys._getframe(1)
        if c is not frame.f_code or c not in targets:
            raise RuntimeError("unexpected return")
        observer(frame, "return", result)

    mask = events.PY_START | events.PY_RETURN
    monitor.use_tool_id(ident, "RUA receipt")
    try:
        if monitor.get_events(ident) or sys.getprofile():
            raise RuntimeError("another profiler")
        monitor.register_callback(ident, events.PY_START, entered)
        monitor.register_callback(ident, events.PY_RETURN, returned)
        for target in targets:
            monitor.set_local_events(ident, target, mask)
        yield
        if any(monitor.get_local_events(ident, c) != mask for c in targets):
            raise RuntimeError("loss of coverage")
    finally:
        for target in targets:
            monitor.set_local_events(ident, target, 0)
        monitor.register_callback(ident, events.PY_START, None)
        monitor.register_callback(ident, events.PY_RETURN, None)
        monitor.free_tool_id(ident)
