"""One public mobile manipulation lifecycle, independent of simulator and host."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from math import isfinite
from threading import Lock
from typing import Protocol

from rua.harness.receipts import Unresolved, Withdrawn

Packet = tuple[float, ...]
IDLE = (0.0,) * 12


@dataclass(frozen=True)
class MobileRequest:
    task_id: str
    station: str = "B"
    object_id: str = "target_cube"
    goal_xy: tuple[float, float] = (0.425, 0.9)
    deadline_s: float = 42.0
    max_retries: int = 3

    def __post_init__(self):
        if (
            not self.task_id.strip()
            or len(self.task_id) > 96
            or self.station != "B"
            or self.object_id != "target_cube"
            or self.deadline_s != 42
            or type(self.max_retries) is not int
            or not 0 <= self.max_retries <= 3
        ):
            raise ValueError("outside validated two-station task contract")
        x, y = self.goal_xy
        object.__setattr__(self, "goal_xy", (float(x), float(y)))
        if not (0.39 < x < 0.75 and 0.68 < y < 1.26):
            raise ValueError("goal outside station B")


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    status: str
    reason: str
    claim_tick: int | None = None
    effect_verified: bool | None = None

    @property
    def verified(self):
        return self.status == "verified" and self.effect_verified is True


class Policy(Protocol):
    phase: str
    walk_is_carry: bool

    def step(self, frame: Packet) -> Packet: ...
    def summary(self) -> dict: ...


class Session(Protocol):
    def bind(self, task_id: str) -> None: ...
    def observe(self) -> Packet: ...
    def propose(self, frame: Packet, packet: Packet, phase: str) -> None: ...
    def request_fence(self) -> None: ...
    def fence(self, packet: Packet) -> None: ...


def standing(row: Packet) -> bool:
    return (
        row[28] == 15 and not row[38] and row[45] >= 55 and row[43] < 0.035 and abs(row[41]) < 0.08
    )


def primitive(op, cid, epoch, xyz=(0.0, 0.0, 0.0), duration=0.0):
    return (float(op), float(cid), float(epoch), *xyz, duration, 0.0, 0.0, 0.0, 0.0, 0.0)


def decision_step(policy: Policy, row: Packet):
    """One shared clock for raw reference, Direct and XR.

    At exactly 4200 run the provider on a disposable copy. Its only
    admissible transition is its own fresh terminal declaration without a
    command or any change to command/retry counters. Protection and explicit
    cancellation are independent of this policy path.
    """
    tick = row[0]
    if tick > 4200 or row[29] or row[4] != 2:
        return None, IDLE
    if tick == 4200 and (policy.summary()["claimed_success"] or row[1] - row[2] > 0.025):
        return None, IDLE
    staged = deepcopy(policy)
    packet = staged.step(row)
    if tick == 4200:
        info = staged.summary()
        frozen = (
            "cid",
            "last_cmd_tick",
            "sub_iters",
            "recovery_attempts",
            "recovery_actions",
            "cancel_count",
            "base_reposition_count",
            "inhand_polish_count",
            "walk_wp_idx",
        )
        if (
            tuple(packet) != IDLE
            or not info["claimed_success"]
            or info["aborted"]
            or info["done_tick"] != 4200
            or any(getattr(policy, k, None) != getattr(staged, k, None) for k in frozen)
        ):
            return None, IDLE
    return staged, packet


class MobileTask:
    """A single writer owns policy stepping, cancellation and reconciliation.

    The provider receives allowed observations and can only propose actions.
    External callers can request cancellation without sending a robot command.
    """

    def __init__(self, request: MobileRequest, session: Session, policy_factory):
        self.request = request
        self.session = session
        self.policy: Policy = policy_factory(request)
        self.lock = Lock()
        self.running = False
        self._bound = False
        self._supervisor = None
        self._observed_claim = None
        self.cancel_requested = False
        self.stop_stage = ""
        self.cid = 1000
        self.trace = []
        self.state = TaskResult(request.task_id, "ready", "")
        self.last_tick = -1
        self.last_clock = -1.0
        self.epoch = None
        self.airborne = False
        self.released = False
        self.armed = False

    def query(self) -> TaskResult:
        return self.state

    def cancel(self) -> bool:
        with self.lock:
            if self.state.status not in ("ready", "running") or self.released:
                return False
            if self.cancel_requested:
                return True
            self.cancel_requested = True
            if self._bound:
                # No policy, transport delay, SDK call or feedback wait holds
                # this lock. The fence serializes with the final write only.
                self.session.request_fence()
            return True

    def _set(self, status, reason, verified=None):
        report = self.policy.summary()
        claim = report["done_tick"] if report["claimed_success"] else None
        self.state = TaskResult(self.request.task_id, status, reason, claim, verified)
        return self.state

    def _stop(self, row, epoch, tick):
        if not self.stop_stage:
            self.cid += 1
            self.session.fence(primitive(5, self.cid, epoch, (0.15, 0.0, 0.0), 0.28))
            self.cid += 1
            self.cancel_epoch = epoch
            self.stop_stage = "settling"
            self.trace.append({"tick": tick, "event": "cancel", "epoch": epoch})
            return primitive(2, self.cid, epoch)
        if (
            self.stop_stage == "settling"
            and epoch == self.cancel_epoch + 1
            and standing(row)
            and row[1] - row[2] <= 0.025
        ):
            self.stop_stage = "release"
            self.trace.append(
                {
                    "tick": tick,
                    "event": "settled",
                    "epoch": epoch,
                    "steps": int(row[45]),
                    "feet": row[28],
                    "busy": row[38],
                    "speed": row[43],
                    "yaw_rate": row[41],
                }
            )
            self.cid += 1
            return primitive(4, self.cid, epoch)
        return IDLE

    def _advance(self, row):
        if row[29]:
            return self._set("safety", "plant_stop")
        if (
            len(row) != 52
            or not all(map(isfinite, row))
            or row[5] != int(row[5])
            or row[0] != int(row[0])
        ):
            raise ValueError("invalid observation")
        tick, epoch = int(row[0]), int(row[5])
        if (
            tick <= self.last_tick
            or row[1] <= self.last_clock
            or row[2] > row[1] + 1e-9
            or (self.epoch is not None and epoch < self.epoch)
        ):
            raise ValueError("clock or epoch regression")
        self.last_tick, self.last_clock, self.epoch = tick, row[1], epoch
        self.airborne |= row[36] == 3 and row[37] == 0 and row[32] >= 0.58
        with self.lock:
            cancelling = self.cancel_requested
        staged = None
        if self.released or row[4] == 3:
            proposal = IDLE
        elif cancelling:
            proposal = self._stop(row, epoch, tick)
        else:
            staged, proposal = decision_step(self.policy, row)
        op = proposal[0]
        if op in (1, 3, 5) and row[1] - row[2] > 0.025:
            raise ValueError("stale command")
        if op in (1, 3, 4):
            if not standing(row):
                raise ValueError("stance gate")
            if row[28] != 15 or row[38]:
                raise ValueError("unsettled manipulation")
        if op:
            if proposal[1] <= self.cid and not cancelling:
                raise ValueError("command sequence")
            self.cid = int(proposal[1])
        try:
            phase = staged.phase if staged is not None else self.stop_stage or self.policy.phase
            self.session.propose(row, proposal, phase)
        except Withdrawn as exc:
            if staged is not None:
                # Only the ID and observation counters survive an unsent
                # command. A subsequent step must use a new observation.
                for key in ("cid", "carry_lost_ticks", "stale_wait_ticks"):
                    if hasattr(staged, key):
                        setattr(self.policy, key, getattr(staged, key))
            elif self.stop_stage == "release":
                self.stop_stage = "settling"
                self.trace.pop()
            self.trace.append(dict(event="withdrawn", tick=tick, request=self.cid, reason=str(exc)))
            if str(exc) == "protected":
                return self._set("safety", "plant_stop")
            if str(exc) not in (
                "arm_busy",
                "selection_unobserved",
                "stance",
                "stale_capture",
                "deadline",
                "owner_fenced",
            ) or (cancelling and op == 2):
                return self._set("unknown", str(exc))
            return None
        except (OSError, RuntimeError) as exc:
            # An uncertain send freezes the old policy. Only a cancellation
            # already requested may proceed, via an independently reauthorized
            # principal on the next observation. The journal stays unresolved.
            if op not in (1, 3, 5) or not self.cancel_requested:
                raise
            self.trace.append(
                dict(event="unresolved", tick=tick, request=self.cid, reason=type(exc).__name__)
            )
            return None
        if staged is not None:
            self.policy.__dict__ = vars(staged)
            if self._observed_claim is None and self.policy.summary()["claimed_success"]:
                self._observed_claim = tick
        if op == 5:
            self.armed = False
        if op in (1, 3):
            self.armed = True
        if op == 4:
            with self.lock:
                self.released = True
        return None

    def run(self, *, cancel_when=None) -> TaskResult:
        """Run once. Optional cancellation trigger sees only tick, phase, carrying."""
        with self.lock:
            if self.running:
                return self.query()
            self.running = True
            self._set("running", "")
        try:
            self.session.bind(self.request.task_id)
            with self.lock:
                self._bound = True
            while True:
                row = self.session.observe()
                if (
                    not row[29]
                    and cancel_when
                    and cancel_when(int(row[0]), self.policy.phase, self.policy.walk_is_carry)
                ):
                    self.cancel()
                result = self._advance(row)
                if result:
                    return result
        except EOFError:
            return self._set("unknown", "eof_pending_evidence")
        except (OSError, RuntimeError, ValueError) as exc:
            return self._set("unknown", type(exc).__name__)

    def reconcile(self) -> TaskResult:
        """Read the supervisor's decision. An EOF by itself never grants credit."""
        return self.query()

    def _enrol(self, supervisor):
        # The trusted supervisor lives outside the agent API. It must be bound
        # before the first observation and may settle this object only once.
        with self.lock:
            if self.running or self._supervisor is not None:
                raise Unresolved("late or duplicate supervisor")
            self._supervisor = supervisor

    def _publish(self, supervisor, result: TaskResult) -> TaskResult:
        with self.lock:
            if supervisor is None or supervisor is not self._supervisor:
                raise Unresolved("unbound issuer")
            if result.task_id != self.request.task_id:
                raise Unresolved("foreign task")
            if result.verified and (
                self.state.status != "unknown" or self.state.reason != "eof_pending_evidence"
            ):
                raise Unresolved("terminal cannot be upgraded")
            self._supervisor = None
            self.state = result
            return self.state
