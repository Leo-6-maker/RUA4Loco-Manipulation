"""Stdlib-only UNIX SOCK_SEQPACKET backend adapter for frozen Go2-X5 (testbed33).

Implements `rua.backends.base.Backend` cleanly with ZERO MuJoCo, ROS 2, or WBC imports.
Translates RUA skills (`observe`, `move_base`, `approach_object`, `reach`, `grasp`,
`lift`, `place`, `retract`) into monotonic, epoch-fenced, token-authenticated 12-double
packets over SOCK_SEQPACKET and decodes 48-double telemetry frames into `Observation`.
"""

from __future__ import annotations

import hashlib
import math
import os
import shutil
import socket
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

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
FEED_STRUCT = struct.Struct("<48d")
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
    socket_timeout_s: float = 30.0


def decode_feed_packet(
    raw: bytes,
    *,
    object_id: str = "target_cube",
    place_target: Pose = DEFAULT_PLACE_TARGET,
) -> tuple[Observation, dict[str, float | int | bool]]:
    """Decode one 48-double plant33 telemetry frame into a typed RUA Observation + metadata."""
    row = FEED_STRUCT.unpack(raw)
    eq = row[11:15]
    qnorm = math.sqrt(sum(v * v for v in eq))
    ee_quat = tuple(v / qnorm for v in eq) if qnorm > 1e-9 else (0.0, 0.0, 0.0, 1.0)
    yaw = float(row[42])
    base_quat = (0.0, 0.0, math.sin(0.5 * yaw), math.cos(0.5 * yaw))
    grip_w = 0.5 * (row[24] + row[25])
    pad_contacts = int(round(row[36]))
    obj_support = int(round(row[37]))
    obj_spd = math.sqrt(row[33] ** 2 + row[34] ** 2 + row[35] ** 2)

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
        pose=Pose(row[30], row[31], row[32]),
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
    """Backend-agnostic SOCK_SEQPACKET adapter for Go2-X5 (or any compatible plant33 socket)."""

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
        object_id: str = "target_cube",
        place_target: Pose = DEFAULT_PLACE_TARGET,
    ) -> None:
        self._cfg = config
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
        self._pending_reply: bytes | None = None
        self._closed = False

    def _recv_frame(self) -> Observation:
        if self._sock is None:
            raise RuntimeError("Go2X5SocketBackend is not connected")
        raw = self._sock.recv(FEED_STRUCT.size)
        if not raw or len(raw) != FEED_STRUCT.size:
            self._closed = True
            raise EOFError("plant socket closed")
        obs, meta = decode_feed_packet(
            raw, object_id=self._object_id, place_target=self._place_target
        )
        self._obs = obs
        self._meta = meta
        self._epoch = int(meta["epoch"])
        return obs

    def _send_and_advance(self, pkt: bytes) -> Observation:
        if self._sock is None:
            raise RuntimeError("Go2X5SocketBackend is not connected")
        self._sock.sendall(pkt)
        return self._recv_frame()

    def reset(self, seed: int = 0) -> Observation:
        if self._cfg is not None:
            self.shutdown()
        self._cid = 100
        self._pending = None
        self._pending_ticks = 0
        self._pending_cmd_sent = False
        self._last_cmd_tick = -999
        self._pending_reply = None
        self._closed = False

        if self._cfg is not None:
            cfg = self._cfg
            if cfg.run_dir.exists():
                shutil.rmtree(cfg.run_dir)
            cfg.run_dir.mkdir(parents=True)
            cache_dir = cfg.run_dir / "cache"
            if cfg.precompiled_cache and cfg.precompiled_cache.exists():
                shutil.copytree(cfg.precompiled_cache, cache_dir)
            else:
                cache_dir.mkdir()
            dist_file = cfg.run_dir / "disturbances.txt"
            dist_file.write_text("\n".join(cfg.disturbances) + ("\n" if cfg.disturbances else ""))
            self._token = int(hashlib.sha256(f"go2x5_{seed}".encode()).hexdigest()[:7], 16)
            sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            sock_py.settimeout(cfg.socket_timeout_s)
            env = dict(
                os.environ,
                R33_ISLAND="1",
                CHANNEL=str(sock_cpp.fileno()),
                TOKEN=str(self._token),
                OCS2_CODEGEN_DIR=str(cache_dir),
                OMP_NUM_THREADS="1",
                OPENBLAS_NUM_THREADS="1",
            )
            if cfg.async_realtime:
                env["ASYNC_REALTIME"] = "1"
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
            logf = (cfg.run_dir / "plant.log").open("wb")
            self._proc = subprocess.Popen(
                cmd,
                cwd=cfg.run_dir,
                env=env,
                pass_fds=[sock_cpp.fileno()],
                stdout=logf,
                stderr=logf,
            )
            logf.close()
            sock_cpp.close()
            self._sock = sock_py
        return self._recv_frame()

    def observe(self) -> Observation:
        if self._obs is None:
            return self._recv_frame()
        return self._obs

    def start(self, command: Command) -> FailureCode | None:
        if self._closed:
            return FailureCode.BACKEND_ERROR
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
            if dist_xy <= 0.025 and abs(yaw) <= 0.06:
                if self._obs.robot.walk_busy:
                    self._cid += 1
                    return encode_cmd_packet(OP_CANCEL, self._cid, self._epoch, self._token), False
                return noop, self._obs.robot.loco_settled_steps >= 55
            if tick - self._last_cmd_tick >= 10:
                cy, sy = math.cos(yaw), math.sin(yaw)
                ex_b = cy * dx + sy * dy
                ey_b = -sy * dx + cy * dy
                spd = max(0.145, min(0.28, 1.65 * dist_xy))
                vx = max(-0.24, min(0.24, spd * (ex_b / max(dist_xy, 1e-6))))
                vy = max(-0.28, min(0.28, spd * (ey_b / max(dist_xy, 1e-6))))
                wy = max(-0.45, min(0.45, -1.8 * yaw))
                self._last_cmd_tick = tick
                self._cid += 1
                return encode_cmd_packet(
                    OP_WALK, self._cid, self._epoch, self._token, v0=vx, v1=vy, v2=wy, dur_s=0.28
                ), False
            return noop, False

        if name in ("reach", "lift", "place", "retract") and goal is not None:
            ee = self._obs.robot.ee.xyz
            tgt = goal.xyz
            err = math.dist(ee, tgt)
            if name == "place" and err <= 0.012 and not self._meta.get("arm_busy", False):
                if not self._pending_cmd_sent:
                    self._pending_cmd_sent = True
                    self._cid += 1
                    return encode_cmd_packet(
                        OP_GRIP, self._cid, self._epoch, self._token, grip_m=0.044
                    ), False
                return noop, self._pending_ticks >= 35
            if err <= 0.012 and not self._meta.get("arm_busy", False):
                return noop, True
            if not self._meta.get("arm_busy", False) and tick - self._last_cmd_tick >= 7:
                ref = [(t - e) * g for t, e, g in zip(tgt, ee, GAIN_XYZ, strict=False)]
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
        if self._pending is None:
            return Step(completed=True)
        self._pending_ticks += 1
        pkt = self._pending_reply
        done = False
        if pkt is not None:
            self._pending_reply = None
        else:
            pkt, done = self._compute_step_pkt()
        try:
            obs = self._send_and_advance(pkt)
        except (EOFError, OSError):
            return Step(failure=FailureCode.BACKEND_ERROR)
        if obs.robot.safety_stop:
            self._pending = None
            return Step(failure=FailureCode.SAFETY_STOP)
        if done:
            self._pending = None
            return Step(completed=True)
        return Step(completed=False)

    def cancel(self) -> None:
        self._pending = None
        if self._sock is not None and not self._closed:
            self._cid += 1
            pkt = encode_cmd_packet(OP_CANCEL, self._cid, self._epoch, self._token)
            try:
                self._send_and_advance(pkt)
            except (EOFError, OSError):
                self._closed = True

    def release_hold(self) -> None:
        """Issue clean OP_RELEASE -> plant HOLD transition."""
        self._pending = None
        if self._sock is not None and not self._closed:
            self._cid += 1
            pkt = encode_cmd_packet(OP_RELEASE, self._cid, self._epoch, self._token)
            try:
                self._send_and_advance(pkt)
            except (EOFError, OSError):
                self._closed = True

    def shutdown(self) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5.0)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        self._closed = True
