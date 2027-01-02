"""Motion-free R47 binding. Public Runtime and tool lifecycle, no plant or old grants."""

from __future__ import annotations

from dataclasses import asdict
from threading import Event, Lock, get_ident
from time import perf_counter_ns

from research.r36b.allocation import active_goal, goal_version
from research.r47_contract import Menu, Route, View
from rua.agents.mobile_tools import Assignment, Prepared
from rua.harness.mobile import IDLE, TaskResult
from rua.harness.runtime import Runtime

from .scoring import AttemptReceipt, seal_synthetic, settle_synthetic
from .selector import select

CONTRACT = "R47/synthetic-v1"
START = View(880, 877, 1, 3, (0.45, 0.03), 0.62, (0.45, 0.03), 0.60, (0.43, 0.91), 3, 0, 0.4, 0.0)
AFTER = View(2870, 2867, 2, 3, (0.43, 0.0), 0.61, (0.43, 0.12), 0.52, (0.42, 0.02), 0, 4, 0.0, 0.0)


def sample(view):
    if view == START:
        return Menu(view, Route.CARRY, Route.PREPARE)
    if view == AFTER:
        return Menu(view, Route.ARM, Route.DOCK)
    return None


class _Idle:
    phase = "SYNTHETIC"
    walk_is_carry = False
    done = None

    def step(self, frame):
        if frame[0] == 4100:
            self.done = 4100
        return IDLE

    def summary(self):
        return dict(claimed_success=self.done is not None, done_tick=self.done, aborted=False)


class _Memory:
    """No reference transport. Even stop/retirement packets remain in memory."""

    def __init__(self, host, request):
        self.host = host
        self.request = request
        self.clock = iter((880, 881, 882, 1060, 2870, 2871, 4100, 4192, 4200))
        self.version = self.pending_goal = None
        self.fenced = self.stopping = self.retired = False
        self.lock = Lock()
        self.used = set()
        self.feedback = set()
        self.bound = False
        self.driver = None

    def bind(self, task_id):
        if self.bound or self.host.activation != (self, get_ident()):
            raise ValueError("inactive execution")
        if task_id != self.request.task_id or self.request.goal_xy != active_goal("F4", 0):
            raise ValueError("foreign request")
        if self.host.driver_factory:
            self.driver = self.host.driver_factory(self.request, self.host.selector)
        self.bound = True
        self.host.note("bound", task=task_id, contract=CONTRACT, transport="memory")

    def observe(self):
        tick = next(self.clock, None)
        if tick is None or self.retired:
            raise EOFError
        if tick == 881 and self.host.barrier:
            self.host.reached.set()
            if not self.host.resume.wait(10):
                raise TimeoutError("test rendezvous")
        row = [0.0] * 52
        row[0:3] = [tick, tick / 100, tick / 100]
        row[4:6] = [2, 1 + int(self.stopping)]
        row[28], row[45] = 15, 60
        row[29] = int(tick == 2870 and self.host.case == "protected")
        if tick in (881, 2871):
            if tick - 1 in self.used:
                if self.driver and not self.fenced:
                    self.driver.feedback(tick)
                self.feedback.add(tick - 1)
            self.host.note("feedback", tick=tick, state="carrying" if tick == 881 else "reobserved")
        version = goal_version("F4", tick)
        if self.version != version:
            if self.pending_goal is not None:
                self.host.note("discard_uncommitted_goal", tick=tick, version=self.pending_goal)
                self.pending_goal = None
            self.version = version
            if self.driver:
                self.driver.goal(tick, active_goal("F4", tick), version)
            self.host.note(
                "environment_goal", tick=tick, version=version, xy=active_goal("F4", tick)
            )
        return tuple(row)

    def request_fence(self):
        with self.lock:
            self.fenced = True
            self.host.note("fence_requested")

    def fence(self, packet):
        if not self.fenced or packet[0] != 5:
            raise ValueError("missing fence")

    def propose(self, row, packet, phase):
        tick = int(row[0])
        if packet != IDLE:
            if not self.fenced or packet[0] != (4 if self.stopping else 2):
                raise ValueError("unexpected packet")
            self.retired = self.stopping
            self.stopping = True
            self.host.note("retired" if self.retired else "stop", tick=tick, epoch=row[5])
            return
        if self.fenced or tick >= 4192 or tick not in (880, 2870):
            return
        view = START if tick == 880 else AFTER
        if self.driver:
            decision, elapsed = self.driver.plan(view)
            menu = decision.menu
        else:
            menu = self.host.offer(view)
        if menu is None:
            self.host.note("no_offer", tick=tick)
            return
        if not self.driver:
            if menu.view != view:
                raise ValueError("misbound snapshot")
            t = perf_counter_ns()
            decision = self.host.selector(menu)
            elapsed = perf_counter_ns() - t
        self.host.note(
            "proposed",
            menu=asdict(menu),
            route=decision.route,
            estimates=[asdict(x) for x in decision.estimates],
            reason=decision.reason,
            selection_ns=elapsed,
        )
        with self.lock:
            if self.fenced or tick in self.used or self.version != view.goal_version:
                self.host.note("withdrawn", tick=tick)
                return
            route = decision.resolve(menu)
            if self.driver:
                self.host.note("policy_commit", **self.driver.accept(route))
            self.used.add(tick)
            self.pending_goal = self.version
            self.host.note("accepted_in_memory", tick=tick, version=self.version, route=route)


class Host:
    """Own one assignment and seal its independently supplied synthetic flags before joining."""

    def __init__(
        self, dest, case, *, offer=sample, selector=select, barrier=False, driver_factory=None
    ):
        self.dest, self.case = dest, case
        self.driver_factory = driver_factory
        self.activation = None
        self.offer, self.selector = offer, selector
        self.events, self.starts = [], 0
        self.barrier = barrier
        self.reached, self.resume = Event(), Event()
        self.lock = Lock()

    def note(self, event, **values):
        self.events.append(dict(event=event, **values))

    def prepare(self, assignment):
        req = assignment.request
        if req.max_retries != 3 or req.goal_xy != active_goal("F4", 0):
            raise ValueError("unsupported fixture")
        port = _Memory(self, req)
        task = Runtime.mobile(req, port, lambda _: _Idle())
        issuer = object()
        task._enrol(issuer)

        def run_and_settle():
            with self.lock:
                if self.starts or task.running or task.request is not req:
                    raise RuntimeError("spent or foreign grant")
                self.starts += 1
                self.activation = (port, get_ident())
            try:
                current = task.run()
            finally:
                self.activation = None
            self.note(
                "terminal", status=current.status, reason=current.reason, claim=current.claim_tick
            )
            cancelled = port.retired and task.released and task.cancel_requested
            complete_path = (
                current.reason == "eof_pending_evidence"
                and current.claim_tick == 4100
                and port.bound
                and port.used == port.feedback == {880, 2870}
                and port.pending_goal == 2
                and not port.fenced
                and task.last_tick == 4200
            )
            good = complete_path and self.case in (
                "positive",
                "placed_only",
                "expired",
                "lost_receipt",
                "fault",
            )
            delivered = (
                False
                if cancelled or (complete_path and self.case == "failure")
                else (True if good else None)
            )
            exit42 = False if self.case == "placed_only" else delivered
            digest = seal_synthetic(self.dest, assignment, at42=delivered, measured_exit42=exit42)
            self.note("sealed", sha256=digest, at42=delivered, measured_exit42=exit42)
            if current.status == "safety" or self.case == "no_settlement":
                return None
            receipt = current
            if current.reason == "eof_pending_evidence":
                if cancelled:
                    receipt = TaskResult(req.task_id, "cancelled", "stance_gated_hold")
                elif good and current.claim_tick == 4100:
                    receipt = TaskResult(req.task_id, "verified", "delivery", 4100, True)
                elif complete_path and self.case == "failure":
                    receipt = TaskResult(req.task_id, "failed", "inadmissible_claim_or_chain")
            signed = AttemptReceipt(
                Assignment(req) if self.case == "expired" else assignment, receipt
            )
            settlement = settle_synthetic(
                self.dest,
                digest,
                assignment,
                None if self.case == "lost_receipt" else signed,
                full_acceptance=receipt.verified,
                integrity_fault=self.case == "fault",
            )
            if settlement.assignment == assignment and not settlement.integrity_fault:
                task._publish(issuer, settlement.receipt)
            self.note(
                "joined",
                same_attempt=signed.assignment is assignment and self.case != "lost_receipt",
                integrity_fault=settlement.integrity_fault,
            )
            return settlement

        return Prepared(assignment, task, run_and_settle)
