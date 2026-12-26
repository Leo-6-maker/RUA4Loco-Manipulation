"""CPU-loadable frozen H1 provider. No simulator, judge, reference traces or IPC."""

import hashlib
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GOAL = (0.425, 0.900)
PINS = {
    "policies34": "79240c9e577fc33687b3334f12a983740edb2716b88a8fe653df0ceab436f854",
    "common34": "7c596c54fde214dd531349b2cfa06715e1966eaf42e2a21ef2e633e56b0a88ca",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def _pinned(name):
    source = ROOT / "research/r34" / f"{name}.py"
    raw = source.read_bytes()
    require(
        source.resolve() == source and hashlib.sha256(raw).hexdigest() == PINS[name],
        "unreviewed H1 dependency",
    )
    if name in sys.modules:
        require(
            Path(getattr(sys.modules[name], "__file__", "")).resolve() == source,
            "foreign R34 module",
        )
        return sys.modules[name]
    spec = spec_from_file_location(name, source)
    module = module_from_spec(spec)
    sys.modules[name] = module
    try:
        # Compile the validated source itself, avoiding stale bytecode caches.
        exec(compile(raw, str(source), "exec"), module.__dict__)
    except BaseException:
        del sys.modules[name]
        raise
    return module


def provider(request):
    """Same factory signature for the reference and both public routes."""
    require(
        request.object_id == "target_cube"
        and request.station == "B"
        and tuple(request.goal_xy) == GOAL
        and request.deadline_s == 42
        and request.max_retries == 3,
        "outside frozen joint task",
    )
    _pinned("common34")
    controller = _pinned("policies34").EqualSkillDecisionController(
        {"arm": "H1", "duration_ticks": 4200, "slot_b_xy": list(GOAL)}, 0
    )
    controller.max_recoveries = 3
    return controller
