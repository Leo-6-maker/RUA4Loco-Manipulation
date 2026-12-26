"""Shared infrastructure for SYS0-R34 Equal-Skill Recovery Decision & Pose-Aware Grasp Study."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path("/home/leon/projects/rua-sys0-r34-decision")
EXE = ROOT / "outputs/SYS0-R34/build/testbed34"
BUILD_SHA = ROOT / "outputs/SYS0-R34/build/sha.json"
SCENE_TWO_STATION = ROOT / "research/r34/scenes/scene_two_station.xml"
SCENE_TWO_STATION_META = ROOT / "research/r34/scenes/scene_two_station.meta.json"
SCENE_L_STATION = ROOT / "research/r34/scenes/scene_l_station.xml"
SCENE_L_STATION_META = ROOT / "research/r34/scenes/scene_l_station.meta.json"
TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
URDF = Path(
    "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
)
OUT_ROOT = ROOT / "outputs/SYS0-R34"
CACHE_TEMPLATE = OUT_ROOT / "cache_template"
R33_CACHE_CANDIDATE = Path(
    "/home/leon/projects/rua-sys0-r33-mobile/outputs/SYS0-R33/cache_template"
)

CMD_STRUCT = struct.Struct("<12d")
FEED_STRUCT = struct.Struct("<52d")
GAIN_XYZ = np.array([4.2, 3.6, 1.45], dtype=np.float64)


def sha256_file(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_frozen_integrity() -> dict[str, str]:
    manifest = json.loads(BUILD_SHA.read_text())
    for path_str, expected in manifest.items():
        actual = sha256_file(Path(path_str))
        if actual != expected:
            raise RuntimeError(f"Frozen integrity mismatch: {path_str}")
    for meta_p in (SCENE_TWO_STATION_META, SCENE_L_STATION_META):
        if meta_p.exists():
            meta = json.loads(meta_p.read_text())
            assert sha256_file(Path(meta["frozen_go2_xml"])) == meta["frozen_go2_xml_sha256"]
            assert sha256_file(Path(meta["scene_xml"])) == meta["scene_xml_sha256"]
    return manifest


def ensure_cache_template() -> Path | None:
    if CACHE_TEMPLATE.exists() and any(CACHE_TEMPLATE.iterdir()):
        return CACHE_TEMPLATE
    if R33_CACHE_CANDIDATE.exists() and any(R33_CACHE_CANDIDATE.iterdir()):
        CACHE_TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(R33_CACHE_CANDIDATE, CACHE_TEMPLATE)
        return CACHE_TEMPLATE
    return None


def noop_pkt(token: int) -> tuple[float, ...]:
    return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, float(token), 0.0, 0.0, 0.0)


def move_pkt(
    cid: int,
    epoch: int,
    ref_xyz: np.ndarray,
    dur_s: float,
    token: int,
    dyaw_rad: float = 0.0,
) -> tuple[float, ...]:
    return (
        1.0,
        float(cid),
        float(epoch),
        float(ref_xyz[0]),
        float(ref_xyz[1]),
        float(ref_xyz[2]),
        float(dur_s),
        0.0,
        float(token),
        float(dyaw_rad),
        0.0,
        0.0,
    )


def cancel_pkt(cid: int, epoch: int, token: int) -> tuple[float, ...]:
    return (2.0, float(cid), float(epoch), 0.0, 0.0, 0.0, 0.0, 0.0, float(token), 0.0, 0.0, 0.0)


def grip_pkt(cid: int, epoch: int, width_m: float, token: int) -> tuple[float, ...]:
    return (
        3.0,
        float(cid),
        float(epoch),
        0.0,
        0.0,
        0.0,
        0.0,
        float(width_m),
        float(token),
        0.0,
        0.0,
        0.0,
    )


def release_pkt(cid: int, epoch: int, token: int) -> tuple[float, ...]:
    return (4.0, float(cid), float(epoch), 0.0, 0.0, 0.0, 0.0, 0.0, float(token), 0.0, 0.0, 0.0)


def walk_pkt(
    cid: int,
    epoch: int,
    vx: float,
    vy: float,
    wyaw: float,
    dur_s: float,
    token: int,
) -> tuple[float, ...]:
    return (
        5.0,
        float(cid),
        float(epoch),
        float(vx),
        float(vy),
        float(wyaw),
        float(dur_s),
        0.0,
        float(token),
        0.0,
        0.0,
        0.0,
    )


def compute_ref_step(
    ee_obs: np.ndarray,
    target_xyz: np.ndarray,
    max_ref_norm: float = 0.14,
    speed: float = 0.11,
) -> tuple[np.ndarray, float]:
    err = np.asarray(target_xyz, dtype=np.float64) - np.asarray(ee_obs, dtype=np.float64)
    ref = err * GAIN_XYZ
    n = float(np.linalg.norm(ref))
    if n > max_ref_norm:
        ref = ref * (max_ref_norm / n)
        n = max_ref_norm
    dur = float(np.clip(n / speed, 0.45, 1.50))
    return ref, dur


def wrap_angle(a: float) -> float:
    return float((a + np.pi) % (2.0 * np.pi) - np.pi)


def quat_wxyz_to_rotmat(q: np.ndarray) -> np.ndarray:
    w, x, y, z = float(q[0]), float(q[1]), float(q[2]), float(q[3])
    n = float(np.sqrt(w * w + x * x + y * y + z * z))
    if n < 1e-12:
        return np.eye(3)
    w, x, y, z = w / n, x / n, y / n, z / n
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ],
        dtype=np.float64,
    )


def cube_pose_features(obj_pos: np.ndarray, obj_quat_wxyz: np.ndarray) -> dict[str, float | bool]:
    """Extract physically interpretable top-down grasp geometry from public object pose (6-DoF).

    Cube half-extents: (0.018, 0.018, 0.022) m -> local Z axis is the 44 mm long axis.
    When upright: |R[2, 2]| ~ 1.0, top_z ~ obj_z + 0.022, horizontal footprint 36x36 mm.
    When sideways: |R[2, 2]| < 0.5, top_z ~ obj_z + 0.018, long 44 mm axis points along R[:, 2][:2].
    """
    rot = quat_wxyz_to_rotmat(obj_quat_wxyz)
    long_axis = rot[:, 2]
    upright_cos = abs(float(long_axis[2]))
    is_sideways = upright_cos < 0.55
    long_yaw = float(np.arctan2(long_axis[1], long_axis[0])) if is_sideways else 0.0
    half_z = 0.022 * upright_cos + 0.018 * float(np.sqrt(max(0.0, 1.0 - upright_cos * upright_cos)))
    return {
        "upright_cos": upright_cos,
        "is_sideways": is_sideways,
        "long_axis_yaw": long_yaw,
        "est_half_z": half_z,
        "est_top_z": float(obj_pos[2]) + half_z,
    }


def unpack_feed(row: tuple[float, ...]) -> dict[str, Any]:
    return {
        "tick": int(round(row[0])),
        "sim_t": row[1],
        "obs_t": row[2],
        "mono_ns": int(row[3]),
        "mode": int(round(row[4])),
        "epoch": int(round(row[5])),
        "active_cmd_id": int(round(row[6])),
        "arm_busy": row[7] > 0.5,
        "ee": np.array(row[8:11], dtype=np.float64),
        "ee_quat_xyzw": np.array(row[11:15], dtype=np.float64),
        "base_pos": np.array(row[15:18], dtype=np.float64),
        "arm_q": np.array(row[18:24], dtype=np.float64),
        "grip_q": np.array(row[24:26], dtype=np.float64),
        "grip_f": np.array(row[26:28], dtype=np.float64),
        "feet": int(round(row[28])),
        "safety_stopped": row[29] > 0.5,
        "obj_pos": np.array(row[30:33], dtype=np.float64),
        "obj_vel": np.array(row[33:36], dtype=np.float64),
        "pad_contacts": int(round(row[36])),
        "obj_support": int(round(row[37])),
        "walk_busy": row[38] > 0.5,
        "base_vel_body": np.array(row[39:41], dtype=np.float64),
        "base_wyaw": row[41],
        "base_yaw": row[42],
        "base_spd_xy": row[43],
        "pad_force_n": row[44],
        "loco_settled_steps": int(round(row[45])),
        "rel_event_flags": int(round(row[46])),
        "tilt_deg": row[47],
        "obj_quat_wxyz": np.array(row[48:52], dtype=np.float64)
        if len(row) >= 52
        else np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64),
    }


class DeployableObsFilter:
    """Realistic noisy + delayed + frame-drop external object-perception wrapper (non-oracle group).

    Applies deterministic seeded Gaussian noise to object pose/vel, 30 ms camera pipeline delay,
    and 5% vision frame-drop (holding last vision pose) while keeping proprioception & safety
    checks live. Does NOT touch plant physics or safety guards!
    """

    def __init__(
        self,
        seed: int,
        *,
        noise_xy_m: float = 0.0025,
        noise_z_m: float = 0.0015,
        delay_ticks: int = 3,
        drop_prob: float = 0.05,
    ) -> None:
        self.rng = np.random.default_rng(seed)
        self.noise_xy = noise_xy_m
        self.noise_z = noise_z_m
        self.delay_ticks = delay_ticks
        self.drop_prob = drop_prob
        self.buf: deque[tuple[np.ndarray, np.ndarray, np.ndarray]] = deque()
        self.last_vis: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    def apply(self, row: tuple[float, ...]) -> tuple[float, ...]:
        arr = list(row)
        # Only perturb external vision object state (30..36, 48..52); keep internal robot encoders live
        true_pos = np.array(arr[30:33], dtype=np.float64)
        true_vel = np.array(arr[33:36], dtype=np.float64)
        true_quat = np.array(arr[48:52], dtype=np.float64)
        noisy_pos = true_pos + np.array(
            [
                self.rng.normal(0, self.noise_xy),
                self.rng.normal(0, self.noise_xy),
                self.rng.normal(0, self.noise_z),
            ]
        )
        noisy_vel = true_vel + self.rng.normal(0, 0.004, size=3)
        noisy_quat = true_quat + self.rng.normal(0, 0.015, size=4)
        qn = float(np.linalg.norm(noisy_quat))
        if qn > 1e-9:
            noisy_quat /= qn
        self.buf.append((noisy_pos, noisy_vel, noisy_quat))
        if len(self.buf) > self.delay_ticks:
            vis = self.buf.popleft()
            if self.last_vis is None or self.rng.random() >= self.drop_prob:
                self.last_vis = vis
        elif self.last_vis is None:
            self.last_vis = self.buf[0]
        vp, vv, vq = self.last_vis
        arr[30:33] = vp.tolist()
        arr[33:36] = vv.tolist()
        arr[48:52] = vq.tolist()
        # Derive support estimate purely from observable object z + table bounds (no hidden oracle bit!)
        # In deployable mode, infer pad_contacts from gripper width (closed on 36mm cube -> grip_q in [0.011, 0.024])
        # plus contact force > 0.25 N!
        grip_mean = 0.5 * (arr[24] + arr[25])
        pad_f = arr[44]
        arr[36] = 3.0 if (0.009 <= grip_mean <= 0.026 and pad_f > 0.20) else 0.0
        if vp[2] < 0.25:
            arr[37] = 2.0  # floor
        elif vp[2] <= 0.545:
            arr[37] = 1.0 if vp[1] < 0.45 else 4.0
        else:
            arr[37] = 0.0
        return tuple(arr)


def run_cold_episode(
    run_dir: Path,
    scenario: dict[str, Any],
    scene_path: Path,
    controller_factory: Callable[[dict[str, Any], int], Any],
    precompiled_cache: Path | None = None,
) -> dict[str, Any]:
    """Execute one completely isolated cold-start Go2-X5 MuJoCo+OCS2 episode on testbed34."""
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    cache_dir = run_dir / "cache"
    if precompiled_cache is None:
        precompiled_cache = ensure_cache_template()
    if precompiled_cache is not None and precompiled_cache.exists():
        shutil.copytree(precompiled_cache, cache_dir)
    else:
        cache_dir.mkdir()

    (run_dir / "scenario.json").write_text(json.dumps(scenario, indent=2))
    dist_file = run_dir / "disturbances.txt"
    dist_lines = scenario.get("disturbances", [])
    dist_file.write_text("\n".join(dist_lines) + ("\n" if dist_lines else ""))

    token = int(hashlib.sha256(f"{scenario['id']}_{scenario['arm']}".encode()).hexdigest()[:7], 16)
    # STRICT ANTI-LEAKAGE: controller receives ONLY public_task + arm + deadline_ticks, NEVER disturbances/expect_refusal/family!
    public_cfg = dict(
        scenario["public_task"],
        arm=scenario["arm"],
        duration_ticks=scenario["duration_ticks"],
    )
    controller = controller_factory(public_cfg, token)

    obs_filter = None
    if scenario.get("obs_mode") == "deployable":
        obs_seed = int(
            hashlib.sha256(
                f"obs_{scenario.get('scenario_key', scenario['id'])}".encode()
            ).hexdigest()[:8],
            16,
        )
        obs_filter = DeployableObsFilter(obs_seed)

    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(
        os.environ,
        R34_ISLAND="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(cache_dir),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    cmd = [
        str(EXE),
        str(scene_path),
        str(TASK),
        str(cache_dir),
        str(URDF),
        str(scenario["phase"]),
        str(scenario["shift"]),
        str(scenario["duration_ticks"]),
        str(dist_file),
        str(scenario.get("init_grip", 0.044)),
    ]

    t_wall0 = time.monotonic()
    decision_us: list[float] = []
    safety_stop_seen = False

    with (run_dir / "plant.log").open("wb") as logf:
        proc = subprocess.Popen(
            cmd,
            cwd=run_dir,
            env=env,
            pass_fds=[sock_cpp.fileno()],
            stdout=logf,
            stderr=logf,
        )
        sock_cpp.close()
        sock_py.settimeout(60.0)
        try:
            while True:
                raw = sock_py.recv(FEED_STRUCT.size)
                if not raw:
                    break
                row = FEED_STRUCT.unpack(raw)
                if row[29] > 0.5:
                    safety_stop_seen = True
                    controller.on_safety_stop(row)
                    break
                obs_row = obs_filter.apply(row) if obs_filter is not None else row
                d0 = time.perf_counter_ns()
                reply = controller.step(obs_row)
                d1 = time.perf_counter_ns()
                if reply[0] != 0.0:
                    decision_us.append((d1 - d0) / 1000.0)
                sock_py.sendall(CMD_STRUCT.pack(*reply))
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            sock_py.close()
        rc = proc.wait()

    wall_s = time.monotonic() - t_wall0
    report = controller.summary()
    report.update(
        rc=rc,
        wall_s=round(wall_s, 4),
        safety_stop_seen=safety_stop_seen,
        obs_mode=scenario.get("obs_mode", "oracle"),
        decision_us_p50=float(np.median(decision_us)) if decision_us else 0.0,
        decision_us_p95=float(np.percentile(decision_us, 95)) if decision_us else 0.0,
        decision_us_max=float(max(decision_us)) if decision_us else 0.0,
    )
    (run_dir / "agent_report.json").write_text(json.dumps(report, indent=2))
    shutil.rmtree(cache_dir, ignore_errors=True)
    return report
