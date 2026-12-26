from dataclasses import replace

from rua.harness.capabilities import Capability as C
from rua.harness.capabilities import Evidence, Receipt, Scope, assess, outcome


class Synthetic:
    def __init__(self, scope, capability, receipt):
        self.rows = (
            Evidence(capability, scope, 0, 1, "verified", ("synthetic-case",), "fixture only"),
        )
        self.receipt = receipt

    def evidence(self):
        return self.rows

    def result(self, epoch, request):
        return self.receipt


def test_stop_and_sag():
    scope = Scope(
        "a", ("tool",), "world", "stationary", "empty", "v1", (("timeout_s", 2),), "static"
    )
    a = Synthetic(scope, C.CANCEL, Receipt("boot", "1", True, True, True, False, None))
    assert assess(a, C.CANCEL, scope, 0.5) == "verified"
    assert all(assess(a, c, scope, 0.5) == "unknown" for c in C if c != C.CANCEL)
    assert outcome(a, "boot", "1").physical is False and outcome(a, "boot", "1").can_resume is None
    assert outcome(a, "next", "1").mode_changed is None
    assert outcome(a, "boot", "2").consumed is None


def test_left_hand_and_support():
    scope = Scope(
        "b", ("left",), "world", "double", "empty", "v1", (("position_m", 0.01),), "stance"
    )
    a = Synthetic(scope, C.WORLD, None)
    assert assess(a, C.WORLD, scope, 0.5) == "verified"
    for changed in (
        dict(effectors=("right",)),
        dict(effectors=("left", "right")),
        dict(load="loaded"),
        dict(support="transition"),
        dict(version="v2"),
        dict(tolerance=()),
    ):
        assert assess(a, C.WORLD, replace(scope, **changed), 0.5) == "unknown"
    assert assess(a, C.WORLD, scope, 1) == "unknown"
    assert outcome(a, "boot", "1").physical is None
    a.rows = ()
    assert assess(a, C.WORLD, scope, 0.5) == "unknown"
