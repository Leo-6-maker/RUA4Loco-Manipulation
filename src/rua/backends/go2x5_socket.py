"""Synchronous public Go2-X5 primitives over the R33/R34 Unix SEQPACKET interface."""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from rua.backends.go2x5_wire import (
    FrameError,
    SafetyStop,
    frame_format,
    parse_frame,
    receive_frame,
    world_to_body,
)
from rua.core.types import (
    BackendCapabilities,
    Command,
    FailureCode,
    ObjectState,
    Observation,
    Pose,
    RobotState,
    Step,
)

CMD_STRUCT = struct.Struct("<12d")
FEED_STRUCT = frame_format(33)
GAIN_XYZ = (4.2, 3.6, 1.45)

OP_NOOP = 0.0
OP_MOVE_ARM = 1.0
OP_CANCEL = 2.0
OP_GRIP = 3.0
OP_RELEASE = 4.0
OP_WALK = 5.0
DEFAULT_PLACE_TARGET = Pose(0.425, 0.900, 0.522)


@dataclass(frozen=True)
class Go2X5SocketConfig:
    executable: Path
    scene_xml: Path
    task_info: Path
    urdf_path: Path
    run_dir: Path
    object_id: str = "target_cube"
    place_target: Pose = DEFAULT_PLACE_TARGET
    phase: int = 0
    shift: int = 0
    duration_ticks: int = 3000
    init_grip: float = 0.044
    disturbances: tuple[str, ...] = ()
    precompiled_cache: Path | None = None
    async_realtime: bool = False
    socket_timeout_s: float = 8.0
    startup_timeout_s: float = 60.0
    output_root: Path | None = None
    version: int = 33


def reserve_run_dir(root: Path | None, run: Path) -> None:
    """Atomically claim a fresh, direct child of an explicit private directory."""
    if root is None or not root.is_absolute() or root == root.parent:
        raise ValueError("select an absolute private output_root")
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError("output_root must be an existing real directory")
    if run.parent != root or run.name in {"", ".", ".."}:
        raise ValueError("run_dir must be a direct child of output_root")
    run.mkdir(mode=0o700)


def decode_feed_packet(
    raw: bytes,
    *,
    version: int = 33,
    object_id: str = "target_cube",
    place_target: Pose = DEFAULT_PLACE_TARGET,
) -> tuple[Observation, dict[str, float | int | bool]]:
    """Decode a saved record. Legacy R33 zero-pose fixtures are never live telemetry."""
    row = parse_frame(raw, version)
    return _decode(row, object_id, place_target)


def _decode(
    row: tuple[float, ...], object_id: str, place_target: Pose
) -> tuple[Observation, dict[str, float | int | bool]]:
    obj_quat = (0.0, 0.0, 0.0, 1.0)
    if len(row) == 52:
        w, x, y, z = row[48:52]
        obj_quat = (x, y, z, w)
    eq = row[11:15]
    qnorm = math.hypot(*eq)
    ee_quat = tuple(v / qnorm for v in eq) if qnorm > 1e-9 else (0.0, 0.0, 0.0, 1.0)
    yaw = float(row[42])
    base_quat = (0.0, 0.0, math.sin(0.5 * yaw), math.cos(0.5 * yaw))
    grip_w = 0.5 * (row[24] + row[25])
    pad_contacts = int(round(row[36]))
    obj_support = int(round(row[37]))
    obj_spd = math.hypot(*row[33:36])

    robot = RobotState(
        base=Pose(row[15], row[16], row[17], base_quat),
        ee=Pose(row[8], row[9], row[10], ee_quat),
        gripper_width=grip_w,
        safety_stop=row[29] > 0.5,
        feet_mask=int(round(row[28])),
        loco_settled_steps=int(round(row[45])),
        base_speed_xy=float(row[43]),
        walk_busy=row[38] > 0.5,
        tilt_deg=float(row[47]),
    )
    obj = ObjectState(
        pose=Pose(row[30], row[31], row[32], obj_quat),
        held=(pad_contacts == 3),
        support_mask=obj_support,
        speed=obj_spd,
    )
    obs = Observation(
        timestamp=float(row[1]),
        robot=robot,
        objects={object_id: obj},
        place_target=place_target,
        obs_timestamp=float(row[2]),
    )
    meta: dict[str, float | int | bool] = {
        "tick": int(round(row[0])),
        "mono_ns": int(row[3]),
        "mode": int(round(row[4])),
        "epoch": int(round(row[5])),
        "active_cmd_id": int(round(row[6])),
        "arm_busy": row[7] > 0.5,
        "walk_busy": row[38] > 0.5,
        "base_yaw": yaw,
        "yaw_rate": row[41],
        "pad_contacts": pad_contacts,
        "obj_support": obj_support,
    }
    return obs, meta


def encode_cmd_packet(
    op: float,
    cid: int,
    epoch: int,
    token: int,
    v0: float = 0.0,
    v1: float = 0.0,
    v2: float = 0.0,
    dur_s: float = 0.0,
    grip_m: float = 0.0,
) -> bytes:
    if not all(map(math.isfinite, (op, cid, epoch, token, v0, v1, v2, dur_s, grip_m))):
        raise ValueError("non-finite command")
    return CMD_STRUCT.pack(
        op,
        float(cid),
        float(epoch),
        float(v0),
        float(v1),
        float(v2),
        float(dur_s),
        float(grip_m),
        float(token),
        0.0,
        0.0,
        0.0,
    )


class Go2X5SocketBackend:
    """Public primitive backend. Each synchronous reply consumes one plant tick."""

    identity = "go2x5-socket-r33"
    capabilities = BackendCapabilities(
        skills=frozenset(
            {
                "observe",
                "move_base",
                "approach_object",
                "reach",
                "grasp",
                "lift",
                "place",
                "retract",
            }
        ),
        dt=0.01,
        reach_m=0.85,
        base_limit_m=2.0,
    )

    def __init__(
        self,
        config: Go2X5SocketConfig | None = None,
        *,
        external_socket: socket.socket | None = None,
        token: int = 104729,
        version: int | None = None,
        object_id: str = "target_cube",
        place_target: Pose = DEFAULT_PLACE_TARGET,
    ) -> None:
        if config is not None and (external_socket is not None or version is not None):
            raise ValueError("select one configured process or an external socket")
        self.version = config.version if config else (33 if version is None else version)
        frame_format(self.version)
        self.identity = f"go2x5-socket-r{self.version}"
        self._cfg = config
        self.run_created = False
        self.exit_code: int | None = None
        self.fault: str | None = None
        self.protection: tuple[float, ...] | None = None
        self._sock: socket.socket | None = external_socket
        self._proc: subprocess.Popen[bytes] | None = None
        self._token = token
        self._object_id = config.object_id if config else object_id
        self._place_target = config.place_target if config else place_target
        self._cid = 100
        self._epoch = 0
        self._obs: Observation | None = None
        self._meta: dict[str, float | int | bool] = {}
        self._pending: Command | None = None
        self._pending_ticks = 0
        self._pending_cmd_sent = False
        self._last_cmd_tick = -999
        self._closed = False
        self._released = False

    def _recv_frame(self) -> Observation:
        if self._sock is None or self._closed:
            raise RuntimeError("Go2X5SocketBackend is not connected")
        try:
            row = receive_frame(self._sock, self.version)
            arrived = time.monotonic_ns()
            obs, meta = _decode(row, self._object_id, self._place_target)
            if row[0] < 0 or not row[0].is_integer() or row[2] > row[1]:
                raise FrameError("invalid plant clock")
            if self._obs is not None:
                gap = row[0] - self._meta["tick"]
                if gap < 1 or (gap != 1 and not (self._cfg and self._cfg.async_realtime)):
                    raise FrameError("out of order or missing feed")
                if row[1] <= self._obs.timestamp or row[5] < self._epoch:
                    raise FrameError("sim time or epoch regressed")
            meta["arrived_ns"] = arrived
        except (SafetyStop, EOFError, OSError, ValueError) as exc:
            if isinstance(exc, SafetyStop):
                self.protection = exc.row
            self._closed = True
            self.fault = type(exc).__name__
            raise
        self._obs = obs
        self._meta = meta
        self._epoch = int(meta["epoch"])
        return obs

    def _send_and_advance(self, pkt: bytes) -> Observation:
        if self._sock is None or self._closed:
            raise RuntimeError("Go2X5SocketBackend is not connected")
        try:
            if self._sock.send(pkt) != len(pkt):
                raise OSError("incomplete SEQPACKET write")
        except OSError as exc:
            self.fault = type(exc).__name__
            self._closed = True
            raise
        return self._recv_frame()

    def _launch(self, cfg: Go2X5SocketConfig, seed: int) -> None:
        reserve_run_dir(cfg.output_root, cfg.run_dir)
        self.run_created = True
        cache_dir = cfg.run_dir / "cache"
        if cfg.precompiled_cache is not None:
            shutil.copytree(cfg.precompiled_cache, cache_dir)
        else:
            cache_dir.mkdir()
        dist_file = cfg.run_dir / "disturbances.txt"
        with dist_file.open("x") as stream:
            stream.writelines(line + "\n" for line in cfg.disturbances)
        self._token = int(hashlib.sha256(f"go2x5_{seed}".encode()).hexdigest()[:7], 16)
        sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self._sock = sock_py
        with sock_cpp, (cfg.run_dir / "plant.log").open("xb") as logf:
            sock_py.settimeout(cfg.startup_timeout_s)
            env = dict(
                os.environ,
                CHANNEL=str(sock_cpp.fileno()),
                TOKEN=str(self._token),
                OCS2_CODEGEN_DIR=str(cache_dir),
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
                ASYNC_REALTIME="1" if cfg.async_realtime else "0",
            )
            env[f"R{self.version}_ISLAND"] = "1"
            cmd = [
                str(cfg.executable),
                str(cfg.scene_xml),
                str(cfg.task_info),
                str(cache_dir),
                str(cfg.urdf_path),
                str(cfg.phase),
                str(cfg.shift),
                str(cfg.duration_ticks),
                str(dist_file),
                str(cfg.init_grip),
            ]
            self._proc = subprocess.Popen(
                cmd,
                cwd=cfg.run_dir,
                env=env,
                pass_fds=[sock_cpp.fileno()],
                stdout=logf,
                stderr=logf,
            )

    def reset(self, seed: int = 0) -> Observation:
        if self._obs is not None or self._closed or self.run_created:
            raise RuntimeError("use a fresh backend and run directory per session")
        if self._cfg is not None:
            self._launch(self._cfg, seed)
        obs = self._recv_frame()
        if self._cfg is not None:
            assert self._sock is not None
            self._sock.settimeout(self._cfg.socket_timeout_s)
        return obs

    def observe(self) -> Observation:
        if self._obs is None:
            return self._recv_frame()
        return self._obs

    def start(self, command: Command) -> FailureCode | None:
        if self.protection is not None:
            return FailureCode.SAFETY_STOP
        if self._closed or self._released or self._obs is None or self._meta["mode"] != 2:
            return FailureCode.BACKEND_ERROR
        if command.request.skill_name not in self.capabilities.skills:
            return FailureCode.UNKNOWN_SKILL
        if command.request.skill_name == "lift":
            obj = self._obs.objects.get(command.request.arguments.get("object_id"))
            if obj is None:
                return FailureCode.TARGET_NOT_FOUND
            if not obj.held:
                return FailureCode.GRASP_FAILED
        self._pending = command
        self._pending_ticks = 0
        self._pending_cmd_sent = False
        self._last_cmd_tick = -999
        return None

    def _compute_step_pkt(self) -> tuple[bytes, bool]:
        assert self._pending is not None and self._obs is not None
        name = self._pending.request.skill_name
        goal = self._pending.goal
        tick = int(self._meta.get("tick", 0))
        noop = encode_cmd_packet(OP_NOOP, 0, self._epoch, self._token)

        if name == "observe":
            return noop, True

        if name == "grasp":
            if not self._pending_cmd_sent:
                self._pending_cmd_sent = True
                self._cid += 1
                return encode_cmd_packet(
                    OP_GRIP, self._cid, self._epoch, self._token, grip_m=0.0
                ), False
            return noop, self._pending_ticks >= 42

        if name in ("move_base", "approach_object") and goal is not None:
            bx, by = self._obs.robot.base.x, self._obs.robot.base.y
            yaw = float(self._meta.get("base_yaw", 0.0))
            dx, dy = goal.x - bx, goal.y - by
            dist_xy = math.hypot(dx, dy)
            x, y, z, w = goal.xyzw
            heading = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
            dyaw = math.remainder(heading - yaw, math.tau)
            if dist_xy < 0.01 and abs(dyaw) <= 0.06:
                if self._obs.robot.walk_busy:
                    self._cid += 1
                    return encode_cmd_packet(OP_CANCEL, self._cid, self._epoch, self._token), False
                r = self._obs.robot
                return noop, (
                    r.feet_mask == 15
                    and r.loco_settled_steps >= 55
                    and r.base_speed_xy < 0.035
                    and abs(self._meta["yaw_rate"]) < 0.08
                )
            if tick - self._last_cmd_tick >= 10:
                ex_b, ey_b = world_to_body(dx, dy, yaw)
                spd = max(0.145, min(0.28, 1.65 * dist_xy))
                vx = max(-0.24, min(0.24, spd * (ex_b / max(dist_xy, 1e-6))))
                vy = max(-0.28, min(0.28, spd * (ey_b / max(dist_xy, 1e-6))))
                wy = max(-0.45, min(0.45, 1.8 * dyaw))
                self._last_cmd_tick = tick
                self._cid += 1
                return encode_cmd_packet(
                    OP_WALK, self._cid, self._epoch, self._token, v0=vx, v1=vy, v2=wy, dur_s=0.28
                ), False
            return noop, False

        if name in ("reach", "lift", "place", "retract") and goal is not None:
            # Lift goals are object centres anchored at skill entry. Preserve the
            # held TCP offset by correcting the object's displacement directly.
            measured = self._obs.robot.ee.xyz
            tolerance = 0.009 if name in ("lift", "retract") else 0.012
            if name == "lift":
                obj = self._obs.objects[self._pending.request.arguments["object_id"]]
                measured = obj.pose.xyz
                if obj.support_mask and math.dist(measured, goal.xyz) <= tolerance:
                    return noop, False
            tgt = goal.xyz
            err = math.dist(measured, tgt)
            if name == "place" and err <= 0.012 and not self._meta.get("arm_busy", False):
                if not self._pending_cmd_sent:
                    self._pending_cmd_sent = True
                    self._cid += 1
                    return encode_cmd_packet(
                        OP_GRIP, self._cid, self._epoch, self._token, grip_m=0.044
                    ), False
                return noop, self._pending_ticks >= 35
            if err <= tolerance and not self._meta.get("arm_busy", False):
                return noop, True
            if not self._meta.get("arm_busy", False) and tick - self._last_cmd_tick >= 7:
                ref = [(t - e) * g for t, e, g in zip(tgt, measured, GAIN_XYZ, strict=True)]
                n = math.sqrt(sum(v * v for v in ref))
                if n > 0.14:
                    ref = [v * (0.14 / n) for v in ref]
                    n = 0.14
                dur = max(0.45, min(1.50, n / 0.11))
                self._last_cmd_tick = tick
                self._cid += 1
                return encode_cmd_packet(
                    OP_MOVE_ARM,
                    self._cid,
                    self._epoch,
                    self._token,
                    v0=ref[0],
                    v1=ref[1],
                    v2=ref[2],
                    dur_s=dur,
                ), False
            return noop, False

        return noop, True

    def step(self) -> Step:
        if self.protection is not None:
            return Step(failure=FailureCode.SAFETY_STOP)
        if self._closed or self._released or self._pending is None:
            return Step(failure=FailureCode.BACKEND_ERROR)
        self._pending_ticks += 1
        pkt, done = self._compute_step_pkt()
        try:
            obs = self._send_and_advance(pkt)
        except SafetyStop:
            return Step(failure=FailureCode.SAFETY_STOP)
        except (EOFError, OSError, ValueError):
            return Step(failure=FailureCode.BACKEND_ERROR)
        if self._meta["mode"] != 2:
            self._closed = True
            self.fault = "unexpected_mode"
            return Step(failure=FailureCode.BACKEND_ERROR)
        if self._pending.request.skill_name == "lift":
            obj = obs.objects[self._pending.request.arguments["object_id"]]
            if not obj.held:
                return Step(failure=FailureCode.OBJECT_SLIPPED)
            if done and obj.support_mask:
                return Step(failure=FailureCode.EFFECT_MISSING)
        if done:
            self._pending = None
        return Step(completed=done)

    def cancel(self) -> None:
        self._pending = None
        if self._sock is not None and not self._closed and not self._released:
            self._cid += 1
            pkt = encode_cmd_packet(OP_CANCEL, self._cid, self._epoch, self._token)
            try:
                self._send_and_advance(pkt)
            except (EOFError, SafetyStop, OSError, ValueError):
                # Preserve terminal cause. Never send a second command into uncertainty.
                self._closed = True

    def release_hold(self) -> bool:
        """Release the session once. This does not open the gripper."""
        self._pending = None
        if self._sock is None or self._closed or self._released:
            return False
        self._released = True
        self._cid += 1
        epoch = self._epoch
        pkt = encode_cmd_packet(OP_RELEASE, self._cid, epoch, self._token)
        try:
            self._send_and_advance(pkt)
        except (EOFError, SafetyStop, OSError, ValueError):
            return False
        if self._meta["mode"] != 3 or self._epoch != epoch + 1:
            self.fault = "unconfirmed_release"
            self._closed = True
            return False
        return True

    def drain_hold(self) -> bool:
        """Finish the 120-step sync tail. EOF still needs independent marker and exit checks."""
        if not self._released or self._closed or self._meta["mode"] != 3:
            return False
        noop = encode_cmd_packet(OP_NOOP, 0, self._epoch, self._token)
        for advanced in range(24):
            try:
                self._send_and_advance(noop)
            except EOFError:
                # First HOLD observation at +5, last at +115, EOF after +119.
                if advanced == 22:
                    self.fault = None
                    return True
                return False
            except (SafetyStop, OSError, ValueError):
                return False
            if self._meta["mode"] != 3:
                break
        self.fault = "unexpected_hold_tail"
        self._closed = True
        return False

    def shutdown(self) -> None:
        self._closed = True
        if self._sock is not None:
            self._sock.close()
            self._sock = None
        if self._proc is not None:
            try:
                self.exit_code = self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.fault = self.fault or "shutdown_timeout"
                self._proc.terminate()
                try:
                    self.exit_code = self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self.exit_code = self._proc.wait()
            self._proc = None
