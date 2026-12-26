"""Isolated Cold-Start Runner & Deterministic Perception Wrapper for SYS0-R35-A.

Strict isolation invariants (NEXT.md & docs/plans/R35A_AGY.md):
  - All build/cache/run outputs live OUTSIDE the Git repo (default ~/rua-outputs/r35a).
  - Refuses to overwrite or reuse any existing `run_dir` (raises FileExistsError immediately).
  - Never imports or mutates R34 output paths; reads R34 scene XMLs and frozen assets read-only.
  - Exposes `DeployableObsFilter35A` (bit-identical math & seeding to R34's DeployableObsFilter)
    plus a read-only `state_digest()` for pre-fork hidden-state verification.
"""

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

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
BUILD_DIR = OUT_ROOT / "build"
EXE = BUILD_DIR / "testbed35a"
BUILD_SHA = BUILD_DIR / "sha.json"
CACHE_TEMPLATE = OUT_ROOT / "cache_template"
R34_CACHE_READONLY = Path(
    "/home/leon/projects/rua-sys0-r34-decision/outputs/SYS0-R34/cache_template"
)

TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
URDF = Path(
    "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
)

CMD_STRUCT = struct.Struct("<12d")
FEED_STRUCT = struct.Struct("<52d")
GAIN_XYZ = np.array([4.2, 3.6, 1.45], dtype=np.float64)


def sha256_file(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_r35a_build_and_assets() -> dict[str, str]:
    """Verify every tracked frozen runtime asset, scene XML, R34 protocol, and testbed35a binary."""
    if not BUILD_SHA.exists() or not EXE.exists():
        raise RuntimeError(f"Missing isolated R35-A build at {BUILD_DIR}; run build35a.py first.")
    manifest = json.loads(BUILD_SHA.read_text(encoding="utf-8"))
    for key, expected in manifest.items():
        p = Path(key) if Path(key).is_absolute() else (REPO_ROOT / key)
        actual = sha256_file(p)
        if actual != expected:
            raise RuntimeError(
                f"Asset integrity mismatch for {key}: actual={actual} expected={expected}"
            )
    return manifest


def ensure_isolated_cache_template() -> Path | None:
    """Copy OCS2 CppAD cache template once into R35-A's own outside-repo directory (read-only source)."""
    if CACHE_TEMPLATE.exists() and any(CACHE_TEMPLATE.iterdir()):
        return CACHE_TEMPLATE
    if R34_CACHE_READONLY.exists() and any(R34_CACHE_READONLY.iterdir()):
        CACHE_TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(R34_CACHE_READONLY, CACHE_TEMPLATE)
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
    cid: int, epoch: int, vx: float, vy: float, wyaw: float, dur_s: float, token: int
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


def wrap_angle(a: float) -> float:
    return float((a + np.pi) % (2.0 * np.pi) - np.pi)


def compute_ref_step(
    ee_obs: np.ndarray, target_xyz: np.ndarray, max_ref_norm: float = 0.14
) -> tuple[np.ndarray, float]:
    ref = (target_xyz - ee_obs) * GAIN_XYZ
    norm = float(np.linalg.norm(ref))
    if norm > max_ref_norm:
        ref = ref * (max_ref_norm / norm)
        norm = max_ref_norm
    dur = float(np.clip(norm / 0.11, 0.45, 2.5))
    return ref, dur


def quat_wxyz_to_rotmat(q_wxyz: np.ndarray) -> np.ndarray:
    w, x, y, z = (float(q_wxyz[0]), float(q_wxyz[1]), float(q_wxyz[2]), float(q_wxyz[3]))
    n = np.sqrt(w * w + x * x + y * y + z * z)
    if n < 1e-12:
        return np.eye(3, dtype=np.float64)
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
        "obj_quat_wxyz": np.array(row[48:52], dtype=np.float64),
    }


class DeployableObsFilter35A:
    """Bit-identical to R34 DeployableObsFilter + read-only hidden-state digest for fork verification."""

    def __init__(
        self,
        seed: int,
        *,
        noise_xy_m: float = 0.0025,
        noise_z_m: float = 0.0015,
        delay_ticks: int = 3,
        drop_prob: float = 0.05,
    ) -> None:
        self.seed = seed
        self.rng = np.random.default_rng(seed)
        self.noise_xy = noise_xy_m
        self.noise_z = noise_z_m
        self.delay_ticks = delay_ticks
        self.drop_prob = drop_prob
        self.buf: deque[tuple[np.ndarray, np.ndarray, np.ndarray]] = deque()
        self.last_vis: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    def apply(self, row: tuple[float, ...]) -> tuple[float, ...]:
        arr = list(row)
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
        nq = float(np.linalg.norm(noisy_quat))
        noisy_quat = noisy_quat / max(nq, 1e-12)
        self.buf.append((noisy_pos, noisy_vel, noisy_quat))
        if len(self.buf) > self.delay_ticks:
            vis = self.buf.popleft()
        else:
            vis = self.buf[0]
        if self.last_vis is not None and self.rng.random() < self.drop_prob:
            vis = self.last_vis
        else:
            self.last_vis = vis
        vp, vv, vq = vis
        arr[30:33] = vp.tolist()
        arr[33:36] = vv.tolist()
        arr[48:52] = vq.tolist()
        grip_mean = 0.5 * (arr[24] + arr[25])
        pad_f = arr[44]
        arr[36] = 3.0 if (0.009 <= grip_mean <= 0.026 and pad_f > 0.20) else 0.0
        if vp[2] < 0.25:
            arr[37] = 2.0
        elif vp[2] <= 0.545:
            arr[37] = 1.0 if vp[1] < 0.45 else 4.0
        else:
            arr[37] = 0.0
        return tuple(arr)

    def state_digest(self) -> dict[str, Any]:
        """Pure read-only digest of RNG bit_generator state, delay buffer, and last_vis."""
        payload = {
            "seed": self.seed,
            "rng_state": self.rng.bit_generator.state,
            "buf_len": len(self.buf),
            "buf": [[x.tolist() for x in item] for item in self.buf],
            "last_vis": None if self.last_vis is None else [x.tolist() for x in self.last_vis],
        }
        raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        return {
            "seed": self.seed,
            "buf_len": len(self.buf),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }


def compute_plant_checkpoint_digests(run_dir: Path) -> dict[str, Any] | None:
    """Hash every binary hidden-state block written by plant35a.cpp at fork_tick."""
    meta_p = run_dir / "fork_checkpoint_plant.json"
    bin_p = run_dir / "fork_checkpoint_plant.bin"
    if not meta_p.exists() or not bin_p.exists():
        return None
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    raw = bin_p.read_bytes()
    block_hashes: dict[str, str] = {}
    for name, info in meta["blocks"].items():
        off, nb = int(info["offset"]), int(info["nbytes"])
        chunk = raw[off : off + nb]
        assert len(chunk) == nb, f"Truncated checkpoint block {name}"
        if name == "feed_pre_cmd" and nb == 52 * 8:
            # Zero out wall-clock mono_ns (index 3) so deterministic cross-run SHA matches 100%!
            vals = list(FEED_STRUCT.unpack(chunk))
            vals[3] = 0.0
            chunk = FEED_STRUCT.pack(*vals)
        block_hashes[name] = hashlib.sha256(chunk).hexdigest()
    return {
        "k": meta["k"],
        "origin_step": meta["origin_step"],
        "tick": meta["tick"],
        "drive": meta["drive"],
        "sim_time": meta["sim_time"],
        "block_sha256": block_hashes,
        "all_blocks_sha256": hashlib.sha256(
            json.dumps(block_hashes, sort_keys=True).encode("utf-8")
        ).hexdigest(),
    }


def run_isolated_r35a_episode(
    run_dir: Path,
    scenario: dict[str, Any],
    scene_path: Path,
    controller_factory: Callable[[dict[str, Any], int], Any],
    *,
    extend_hold: bool = False,
    extra_cycles: int = 0,
    freeze_task_tick: int = 0,
    checkpoint_tick: int = -1,
) -> dict[str, Any]:
    """Run one strictly isolated cold-start R35-A episode. REFUSES to overwrite existing run_dir!"""
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite or reuse existing run_dir: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)

    cache_dir = run_dir / "cache"
    tpl = ensure_isolated_cache_template()
    if tpl is not None and tpl.exists():
        shutil.copytree(tpl, cache_dir)
    else:
        cache_dir.mkdir()

    (run_dir / "scenario.json").write_text(json.dumps(scenario, indent=2), encoding="utf-8")
    dist_file = run_dir / "disturbances.txt"
    dist_lines = scenario.get("disturbances", [])
    dist_file.write_text("\n".join(dist_lines) + ("\n" if dist_lines else ""), encoding="utf-8")

    # CRITICAL BIT-EXACT REPRO: match R34 token formula (orig_id + arm) so even command token matches historical anchor!
    token_src = f"{scenario['orig_id']}_{scenario['arm']}"
    token = int(hashlib.sha256(token_src.encode()).hexdigest()[:7], 16)

    public_cfg = dict(
        scenario["public_task"],
        arm=scenario["arm"],
        duration_ticks=scenario["duration_ticks"],
        branch=scenario["branch"],
        expected_fork_tick=scenario.get("expected_fork_tick", -1),
        freeze_task_tick=freeze_task_tick,
    )
    controller = controller_factory(public_cfg, token)

    obs_filter: DeployableObsFilter35A | None = None
    if scenario.get("obs_mode") == "deployable":
        obs_seed = int(hashlib.sha256(f"obs_{scenario['case_key']}".encode()).hexdigest()[:8], 16)
        obs_filter = DeployableObsFilter35A(obs_seed)
    if hasattr(controller, "attach_obs_filter"):
        controller.attach_obs_filter(obs_filter)

    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(
        os.environ,
        R35A_ISLAND="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(cache_dir),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        R35A_EXTEND_HOLD="1" if extend_hold else "0",
        R35A_EXTRA_CYCLES=str(int(extra_cycles)),
        R35A_FREEZE_TASK_TICK=str(int(freeze_task_tick)),
        R35A_CHECKPOINT_TICK=str(int(checkpoint_tick)),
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
        sock_py.settimeout(90.0)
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

    # Save agent checkpoint & plant checkpoint summary
    plant_ckpt = compute_plant_checkpoint_digests(run_dir)
    if plant_ckpt is not None:
        (run_dir / "fork_checkpoint_plant_digests.json").write_text(
            json.dumps(plant_ckpt, indent=2), encoding="utf-8"
        )
    if (
        hasattr(controller, "fork_checkpoint_agent")
        and controller.fork_checkpoint_agent is not None
    ):
        (run_dir / "fork_checkpoint_agent.json").write_text(
            json.dumps(controller.fork_checkpoint_agent, indent=2), encoding="utf-8"
        )

    rep = controller.summary()
    rep.update(
        {
            "run_id": scenario["run_id"],
            "case_key": scenario["case_key"],
            "branch": scenario["branch"],
            "rc": rc,
            "wall_s": round(time.monotonic() - t_wall0, 3),
            "safety_stop_seen": safety_stop_seen,
            "extend_hold": extend_hold,
            "extra_cycles": extra_cycles,
            "freeze_task_tick": freeze_task_tick,
            "checkpoint_tick": checkpoint_tick,
            "decision_us_p50": round(float(np.median(decision_us)), 1) if decision_us else 0.0,
            "decision_us_max": round(float(np.max(decision_us)), 1) if decision_us else 0.0,
            "plant_checkpoint_sha256": None
            if plant_ckpt is None
            else plant_ckpt["all_blocks_sha256"],
        }
    )
    (run_dir / "agent_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return rep
