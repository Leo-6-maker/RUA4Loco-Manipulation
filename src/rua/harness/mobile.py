"""One public mobile manipulation lifecycle, independent of simulator and host."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from threading import Lock
from typing import Protocol

from rua.harness.receipts import Unresolved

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
    def fence(self, packet: Packet) -> None: ...


def standing(row: Packet) -> bool:
    return (
        row[28] == 15 and not row[38] and row[45] >= 55 and row[43] < 0.035 and abs(row[41]) < 0.08
    )


def primitive(op, cid, epoch, xyz=(0.0, 0.0, 0.0), duration=0.0):
    return (float(op), float(cid), float(epoch), *xyz, duration, 0.0, 0.0, 0.0, 0.0, 0.0)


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
            self.cancel_requested = True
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
            if self.released or row[4] == 3:
                proposal = IDLE
            elif self.cancel_requested:
                proposal = self._stop(row, epoch, tick)
            elif tick >= round(self.request.deadline_s * 100):
                proposal = IDLE
            else:
                proposal = self.policy.step(row)
            op = proposal[0]
            if op in (1, 3, 5) and row[1] - row[2] > 0.025:
                raise ValueError("stale command")
            if op == 5:
                self.armed = False
            if op in (1, 3):
                if not self.armed and not standing(row):
                    raise ValueError("stance gate")
                if row[28] != 15 or row[38]:
                    raise ValueError("unsettled manipulation")
                self.armed = True
            if op:
                if proposal[1] <= self.cid and not self.cancel_requested:
                    raise ValueError("command sequence")
                self.cid = int(proposal[1])
            self.session.propose(row, proposal, self.stop_stage or self.policy.phase)
            if op == 4:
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

    def reconcile(self, *, exit_code: int, score: dict, receipts_ok: bool) -> TaskResult:
        """Read-only, after plant exit. A caller cannot turn a transport ACK into an effect."""
        if self.state.status == "safety" or score.get("safety_stop") or exit_code == 2:
            return self._set("safety", str(score.get("terminal_reason", "plant_stop")), False)
        if self.state.reason != "eof_pending_evidence":
            raise Unresolved("session not awaiting final evidence")
        if (
            exit_code != 0
            or not receipts_ok
            or not score.get("safe")
            or not score.get("control_ok")
        ):
            return self._set("unknown", "missing_downstream_evidence")
        proof = self.policy.summary()
        if self.released and score.get("hold_step") is not None and score.get("hold_frames", 0) > 0:
            if self.stop_stage == "release" and score.get("cancel_step") is not None:
                return self._set("cancelled", "stance_gated_hold")
            if proof["aborted"] and not proof["claimed_success"]:
                return self._set("refused", proof["abort_reason"])
        if score.get("at42") is None:
            return self._set("unknown", "missing_window")
        if (
            self.airborne
            and score["at42"]
            and proof["claimed_success"]
            and 0 <= proof["done_tick"] <= 4200
        ):
            return self._set("verified", "delivery", True)
        return self._set("failed", "unverified_delivery", False)
