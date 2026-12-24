"""Exercise the release boundary without opening a physics episode."""

import runpy
from pathlib import Path

from rua.harness.revocation import Authority, Ledger


def test_two_arrivals_same_geometry():
    m = runpy.run_path(str(Path("scripts/e002_handoff.py")))
    a = Authority("a", "b", "c", "d", "e")
    for enforce in (False, True):
        g = Ledger(a)
        queue = [m["packet"](a, n, "reach", 3) for n in (1, 2)]
        old, fresh = [v for _, v in queue]
        assert g.request(old, 4) == "NEW" and g.cancel(old, lambda: None)
        assert g.request(fresh, 5) == "NEW"
        got = []
        m["flush"](g, enforce, queue, lambda: 6, got.append)
        assert [r.request_id for r in got] == ([fresh.key] if enforce else [old.key, fresh.key])
        g.close()
