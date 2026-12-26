"""Local MuJoCo quota runtime. Only the owner integrates an unactuated plant."""

from dataclasses import dataclass
from math import isclose
from threading import Lock
from time import monotonic_ns

import mujoco as mj

PLANT = """<mujoco><option timestep="0.002"/><worldbody>
<body pos="0 0 1"><joint type="hinge" axis="0 1 0"/>
<geom type="capsule" fromto="0 0 0 0.2 0 -0.25" size=".025"/>
</body></worldbody></mujoco>"""


@dataclass(frozen=True)
class Quota:
    run_id: str
    epoch: int
    request_id: str
    target_step: int
    deadline_ns: int


@dataclass(frozen=True)
class Frame:
    request: Quota
    receipt_seq: int
    step: int
    sim_s: float
    qpos: tuple[float, ...]
    qvel: tuple[float, ...]
    state_ns: int
    pause_reason: str
    mode: str = "PASSIVE"
    last_command_ns: None = None
    last_command: None = None


class StepRuntime:
    """A nonblocking single-owner boundary. Queries never issue a new grant."""

    def __init__(self, run_id, epoch, wall_deadline_ns, emit):
        if not run_id or type(epoch) is not int or epoch < 1:
            raise ValueError("invalid binding")
        self._plant = mj.MjModel.from_xml_string(PLANT)
        if self._plant.nu or mj.get_mjcb_control() is not None:
            raise RuntimeError("not passive")
        self._state = mj.MjData(self._plant)
        self._lock = Lock()
        self._deadline = wall_deadline_ns
        self._cache = {}
        self._emit = emit
        self._step = 0
        self._halted = False
        self._identity = run_id, epoch
        self._paused = self._snapshot(Quota(run_id, epoch, "", 0, wall_deadline_ns), "startup")
        self._emit("paused", self._paused)

    @property
    def dt(self):
        return self._plant.opt.timestep

    def _snapshot(self, req, reason):
        d = self._state
        return Frame(
            req,
            len(self._cache) + int(bool(reason == "quota")),
            self._step,
            d.time,
            tuple(d.qpos.tolist()),
            tuple(d.qvel.tolist()),
            monotonic_ns(),
            reason,
        )

    def _observe(self, req=None):
        if not self._lock.acquire(False):
            raise RuntimeError("busy")
        try:
            if req is None:
                return self._snapshot(self._paused.request, "halted" if self._halted else "query")
            frame = self._cache.get(req.request_id)
            if frame is None or frame.request != req:
                self._halted = True
                raise RuntimeError("unknown receipt: frozen")
            return frame
        finally:
            self._lock.release()

    def query(self, req):
        return self._observe(req)

    def state(self):
        return self._observe()

    def _supervise(self, deadline):
        if self._halted:
            raise RuntimeError("frozen")
        if monotonic_ns() >= min(self._deadline, deadline):
            self._halted = True
            raise TimeoutError("wall deadline")

    def monitor(self):
        with self._lock:
            self._supervise(self._deadline)

    def current(self, frame):
        with self._lock:
            self._supervise(frame.request.deadline_ns)
            return frame == self._paused and frame.receipt_seq > 0

    def advance(self, req, burst=1):
        if not self._lock.acquire(False):
            raise RuntimeError("busy")
        try:
            if (
                (req.run_id, req.epoch) != self._identity
                or type(req.epoch) is not int
                or type(req.target_step) is not int
                or type(req.deadline_ns) is not int
                or not isinstance(req.request_id, str)
                or not req.request_id
                or type(burst) is not int
                or burst < 1
            ):
                raise ValueError("binding")
            prior = self._cache.get(req.request_id)
            if prior is not None:
                if req != prior.request:
                    raise ValueError("request conflict")
                return prior
            self._supervise(self._deadline)
            if req.deadline_ns <= monotonic_ns() or not self._step < req.target_step <= 66503:
                raise ValueError("expired or out of range")
            try:
                while self._step < req.target_step:
                    for _ in range(burst):
                        if self._step >= req.target_step:
                            break
                        self._supervise(req.deadline_ns)
                        mj.mj_step(self._plant, self._state)
                        self._step += 1
                        if not isclose(
                            self._state.time, self._step * self.dt, rel_tol=0, abs_tol=1e-9
                        ):
                            raise RuntimeError("time mismatch")
                        self._emit("single" if burst == 1 else "catchup", self._snapshot(req, ""))
                self._supervise(req.deadline_ns)
                frame = self._snapshot(req, "quota")
                self._emit("paused", frame)
                self._cache[req.request_id] = self._paused = frame
                return frame
            except BaseException:
                self._halted = True
                raise
        finally:
            self._lock.release()


def source_stamp(frame):
    # The historical /clock adapter publishes integer nanoseconds, never raw mjData doubles.
    return round(frame.sim_s * 1e9) / 1e9
