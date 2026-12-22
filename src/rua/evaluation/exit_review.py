"""Independent offline supervisor check. Never change an original safety verdict."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Shutdown:
    roots: tuple[int, ...]
    launcher: int
    signals: tuple[int, ...]
    hold_calls: int
    ack: bool
    late: int
    pending: int
    protection: bool
    halt_before_signal: bool
    clean_nodes: int
    failure_after_signal: bool
    error: bool
    traceback: bool
    sim_end: bool
    order_ok: bool


def classify_exit(exit_state: Shutdown) -> str:
    x = exit_state
    if x.protection:
        return "PROTECTION"
    if x.hold_calls > 1 or any(n > 1 for n in x.signals):
        return "DUPLICATE_EXIT"
    if x.pending or not x.ack or x.late or not x.halt_before_signal:
        return "UNRESOLVED_CONTROL"
    if x.failure_after_signal and x.traceback and x.error:
        return "NODE_EXCEPTION_ON_EXIT"
    if x.error or x.traceback or x.roots != (0, 0) or x.launcher or x.failure_after_signal:
        return "PROCESS_FAILURE"
    if (
        x.signals != (1, 1, 1)
        or x.clean_nodes != 3
        or not x.sim_end
        or x.hold_calls != 1
        or not x.order_ok
    ):
        return "MISSING_EXIT_EVIDENCE"
    return "CLEAN"
