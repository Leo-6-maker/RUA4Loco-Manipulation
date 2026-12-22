"""Judge an existing, empty, supported hand skill using only causal observations."""

from dataclasses import asdict, dataclass
from math import isfinite

from rua.harness.evidence import Request, Result

SCHEMA = "rua.sys0.r7.effect.v1"
TARGETS = (0.040, 0.003, 0.040)
BASE = 0.001048
TOL = 0.002
GAP = 0.020
FRESH = 0.100
WAIT = 0.200
LIMIT = 2.2
EPS = 1e-9


@dataclass(frozen=True)
class FingerFrame:
    episode: str
    row: int
    wall: float
    sim: float
    packet: int
    used: int
    ack: int
    target: float
    drive: float
    enc: tuple[float, float]
    gap: float
    velocity: tuple[float, float]
    effort: tuple[float, float]
    feet: int
    contact: bool
    standing: bool
    protected: bool
    owner: bool
    payload: str


def action(episode, index, row, started):
    if index not in (1, 2, 3):
        raise ValueError("Only the three registered stages")
    return Request(
        episode,
        f"hand-{index}",
        f"hand-{index - 1}" if index > 1 else "stance",
        "empty_fingers",
        dict(index=index, travel_m=TARGETS[index - 1]),
        str(row),
        started + LIMIT,
        "finger_slide",
        version=SCHEMA,
    )


def health(req, f, now):
    if f.protected is not False:
        return "PROTECTION"
    if f.owner is not True:
        return "OWNERSHIP_LOST"
    if f.payload != "empty":
        return "UNKNOWN_PAYLOAD"
    if f.contact is not False:
        return "CONTACT"
    if not f.standing or f.feet != 15:
        return "UNSTABLE"
    if (
        req.version != SCHEMA
        or req.episode != f.episode
        or not f.episode
        or f.row < 0
        or req.skill != "empty_fingers"
        or req.frame != "finger_slide"
    ):
        return "IDENTITY"
    index = req.parameters.get("index")
    if (
        index not in (1, 2, 3)
        or req.parameters.get("travel_m") != TARGETS[index - 1]
        or req.request != f"hand-{index}"
        or req.parent != (f"hand-{index - 1}" if index > 1 else "stance")
    ):
        return "UNSUPPORTED"
    if any(len(a) != 2 for a in (f.enc, f.velocity, f.effort)) or not all(
        map(
            isfinite,
            (
                now,
                req.deadline,
                f.wall,
                f.sim,
                f.gap,
                f.target,
                f.drive,
                *f.enc,
                *f.velocity,
                *f.effort,
            ),
        )
    ):
        return "INVALID"
    if now < f.wall or f.sim < 0:
        return "CLOCK"
    if max(map(abs, f.velocity)) >= 0.1:
        return "SPEED"
    if max(map(abs, f.effort)) > 8:
        return "FORCE"
    if abs(f.enc[0] - f.enc[1]) >= 0.001:
        return "ASYMMETRY"
    if abs(f.gap - BASE - sum(f.enc)) > 0.0002:
        return "MAPPING"
    if not 0 <= f.drive <= 0.044 or not 0 <= f.target <= 0.044:
        return "RANGE"
    if now >= req.deadline:
        return "TIMEOUT"
    return "OK"


def at_pose(f, target):
    return (
        abs(f.gap - (BASE + 2 * target)) <= TOL
        and abs(sum(f.enc) - 2 * target) <= TOL
        and max(abs(x - target) for x in f.enc) <= TOL
        and (f.gap > 0.078 if target == 0.040 else f.gap < 0.009)
    )


def assess_initial(req, f, now):
    reason = health(req, f, now)
    if reason != "OK":
        return reason
    i = req.parameters["index"]
    if f.used != i - 1 or f.packet != f.used or f.ack < 0:
        return "WRONG_RECEIPT"
    satisfied = at_pose(f, TARGETS[i - 1])
    if not satisfied and i > 1 and not at_pose(f, TARGETS[i - 2]):
        return "WRONG_INITIAL"
    if now - f.wall > FRESH:
        return "STALE_OBSERVATION"
    return "ALREADY_SATISFIED" if satisfied else "OK"


class FingerWatch:
    """One observed command. S and T run in parallel with identical non-time gates."""

    def __init__(self, req, prior, issued):
        self.req = req
        self.prior = self.last = prior
        self.issued = issued
        self.k = req.parameters["index"]
        self.goal = TARGETS[self.k - 1]
        self.direction = 1 if self.goal == 0.040 else -1
        self.ack = self.motion = self.single = self.stable = self.window = None
        ready = assess_initial(req, prior, issued)
        self.block = None if ready == "OK" else ready
        self.breaks = 0
        self.max_window = 0.0
        self.duplicates = 0
        self.skipped = 0
        self.received = None

    def feed(self, f, now):
        if self.block:
            return
        error = health(self.req, f, now)
        if error != "OK":
            self.block = error
            return
        prev = self.last
        if (
            f.wall < prev.wall
            or f.sim < prev.sim - EPS
            or f.row < prev.row
            or f.wall < self.issued
            or (self.received is not None and now < self.received)
        ):
            self.block = "CLOCK"
            return
        if now - f.wall > FRESH or f.wall - prev.wall > FRESH:
            self.block = "STALE_OBSERVATION"
            return
        if f.row == prev.row:
            if f != prev:
                self.block = "CLOCK"
            else:
                self.duplicates += 1
            return
        self.last = f
        self.received = now
        if f.row != prev.row + 1 or f.sim - prev.sim > GAP + EPS:
            self.window = None
            self.skipped += 1
        if self.ack is None and f.wall - self.issued > FRESH:
            self.block = "MISSING_ACK"
            return
        if self.ack is None and f.used == f.packet == self.k - 1 and f.ack == 0:
            return
        if (
            f.packet != self.k
            or f.used != self.k
            or f.ack != int(self.ack is None)
            or abs(f.target - self.goal) > EPS
        ):
            self.block = "WRONG_RECEIPT"
            return
        if self.ack is None:
            self.ack = f
        delta = [(v - x) * self.direction for v, x in zip(f.enc, self.prior.enc, strict=True)]
        if min(delta) > 0.0002 and self.motion is None:
            self.motion = f
        if min(delta) <= 0.030 or abs(f.drive - self.goal) > EPS or not at_pose(f, self.goal):
            if self.window:
                self.breaks += 1
            self.window = None
            return
        if f.sim <= prev.sim + EPS:
            self.duplicates += 1
            return
        if self.single is None:
            self.single = f
        if self.window is None:
            self.window = f
        self.max_window = max(self.max_window, f.sim - self.window.sim)
        if self.stable is None and f.sim - self.window.sim >= WAIT - EPS:
            self.stable = f

    @property
    def progress(self):
        if self.block:
            return self.block
        if not self.stable:
            return "WAIT"
        return (
            "VERIFIED" if self.window and self.last.sim - self.window.sim >= WAIT - EPS else "LOST"
        )

    def allow(self, current, now, *, reported):
        return bool(
            reported
            and self.progress == "VERIFIED"
            and current == self.last
            and health(self.req, current, now) == "OK"
            and 0 <= now - current.wall <= FRESH
        )


def sequence_result(effects, *, exit_clean):
    complete = len(effects) == 3 and all(x is True for x in effects)
    return dict(
        sequence_complete=complete,
        exit_clean=exit_clean,
        episode_success=complete and exit_clean is True,
    )


def select(req, prior, now, *, previous_verified, reread=None):
    """One optional refresh, strictly before submission, without changing the deadline."""
    first = assess_initial(req, prior, now())
    if first not in ("OK", "ALREADY_SATISFIED", "STALE_OBSERVATION"):
        return first, prior, 0
    if str(prior.row) != req.observation:
        return "IDENTITY", prior, 0
    if previous_verified is not True:
        return "MISSING_PARENT", prior, 0
    if first != "STALE_OBSERVATION" or reread is None:
        return first, prior, 0
    candidate = reread()
    if candidate is None:
        return "NO_EVIDENCE", prior, 1
    state = assess_initial(req, candidate, now())
    if state in ("OK", "ALREADY_SATISFIED") and (
        candidate.row <= prior.row or candidate.wall <= prior.wall or candidate.sim <= prior.sim
    ):
        state = "STALE_OBSERVATION"
    return state, candidate, 1


def reference(frame):
    # JSON arrays on both fresh and recovered requests. Keep invalid signals out of JSON.
    return {
        k: list(v) if isinstance(v, tuple) else v
        for k, v in asdict(frame).items()
        if (not isinstance(v, float) or isfinite(v))
        and (not isinstance(v, tuple) or all(map(isfinite, v)))
    }


def execute(journal, req, port, prior, *, previous_verified, reread=False):
    """Exercise the agent on a non-publishing fixture. Historical streams never call start."""
    if getattr(port, "is_fixture", False) is not True:
        raise ValueError("no approved R7 online or replay dispatch")
    old = journal.claim(req)
    if old is not None:
        return old
    state, first, n = select(
        req,
        prior,
        port.now,
        previous_verified=previous_verified,
        reread=port.reread if reread else None,
    )
    refs = [reference(prior)]
    if n and first != prior:
        refs.append(reference(first))
    status = "UNKNOWN"
    dispatch = "NONE"

    def finish(reason, effect="UNKNOWN"):
        t = port.now()
        nxt = ["ESCALATE", "EXIT"]
        if reason == "OK":
            nxt = [{1: "CLOSE", 2: "REOPEN", 3: "EXIT"}[req.parameters["index"]]]
        if reason == "UNCONFIRMED":
            nxt = ["RECONCILE"]
        return journal.finish(
            Result(
                req.request,
                status,
                dispatch,
                "UNKNOWN",
                effect,
                reason,
                refs,
                max(0, req.deadline - t),
                nxt,
                [] if effect == "VERIFIED" else ["physical_effect"],
                n,
                t,
            )
        )

    if state != "OK":
        return finish(state)
    issued = port.now()
    state = assess_initial(req, first, issued)
    if state != "OK":
        return finish(state)
    w = FingerWatch(req, first, issued)
    try:
        dispatch = "ATTEMPTED"
        port.start(req)
        dispatch = "SENT"
        for packet, report in port.stream():
            stamp = port.now()
            w.feed(packet, stamp)
            if w.ack and dispatch == "SENT":
                refs.append(reference(w.ack))
                dispatch = "CONSUMED"
            if w.block:
                refs.append(dict(row=packet.row, reason=w.block))
                return finish("PROTECTION" if w.block == "PROTECTION" else "UNCONFIRMED")
            if report is True:
                status = "COMPLETED"
            if w.allow(packet, stamp, reported=status == "COMPLETED"):
                refs.append(reference(packet))
                return finish("OK", "VERIFIED")
    except (OSError, RuntimeError, TimeoutError):
        return finish("UNCONFIRMED")
    return finish("UNCONFIRMED")


def fixture_sequence(journal, port, *, stance_verified, reread=False):
    """Scripted agent for a step-wise fixture only. Never reinterpret a composite as three calls."""
    if getattr(port, "is_fixture", False) is not True:
        raise ValueError("no approved R7 step API")
    parent = stance_verified
    results = []
    for i, successor in enumerate(("CLOSE", "REOPEN", "EXIT"), 1):
        prior = port.observe()
        req = action(port.episode, i, prior.row, port.now())
        result = execute(journal, req, port, prior, previous_verified=parent, reread=reread)
        results.append(result)
        parent = (
            isinstance(result, Result) and result.advance and result.allowed_next == [successor]
        )
        if not parent:
            break
    return results
