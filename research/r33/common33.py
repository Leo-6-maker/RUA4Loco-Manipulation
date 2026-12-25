"""Shared infrastructure for SYS0-R33 Mobile Loco-Manipulation on frozen Go2-X5."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path("/home/leon/projects/rua-sys0-r33-mobile")
EXE = ROOT / "outputs/SYS0-R33/build/testbed33"
BUILD_SHA = ROOT / "outputs/SYS0-R33/build/sha.json"
BENCH = Path(
    "/home/leon/projects/rua-native-sys0/outputs/SYS0/bench/20261221T121836.539464Z_696f35ec"
)
SCENE_TWO_STATION = ROOT / "research/r33/scenes/scene_two_station.xml"
SCENE_TWO_STATION_META = ROOT / "research/r33/scenes/scene_two_station.meta.json"
TASK = Path.home() / ".cache/rua-e003-r2/share/go2_x5_ocs2/config/task_floating.info"
URDF = Path(
    "/home/leon/projects/wbc_mujoco_minimal/install/share/go2_x5_description/urdf/arx5_ac1_floating.urdf"
)
OUT_ROOT = ROOT / "outputs/SYS0-R33"
CACHE_TEMPLATE = OUT_ROOT / "cache_template"
R32_CACHE_CANDIDATE = Path(
    "/home/leon/projects/rua-sys0-r32-harness/outputs/SYS0-R32/probes/probeA_3d/cache"
)

CMD_STRUCT = struct.Struct("<12d")
FEED_STRUCT = struct.Struct("<48d")

# Frozen local inverse-Jacobian gain shared identically across ALL arms
GAIN_XYZ = np.array([4.2, 3.6, 1.45], dtype=np.float64)

# Scene geometry constants
TABLE_TOP_Z = 0.500
CUBE_HALF_Z = 0.022
STATION_A_XY = np.array([0.420, 0.000], dtype=np.float64)
STATION_B_XY = np.array([0.420, 0.900], dtype=np.float64)

ALL_ARMS = [
    "F",
    "V",
    "K",
    "T",
    "H_full",
    "H_no_verify",
    "H_no_cancel",
    "H_no_diag",
    "H_no_replan",
    "H_no_base_replan",
]


def sha256_file(p: Path) -> str:
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def verify_frozen_integrity() -> dict[str, str]:
    manifest = json.loads(BUILD_SHA.read_text())
    for path_str, expected in manifest.items():
        actual = sha256_file(Path(path_str))
        if actual != expected:
            raise RuntimeError(f"Frozen integrity mismatch: {path_str}")
    if SCENE_TWO_STATION_META.exists():
        meta = json.loads(SCENE_TWO_STATION_META.read_text())
        assert sha256_file(Path(meta["frozen_go2_xml"])) == meta["frozen_go2_xml_sha256"]
        assert sha256_file(Path(meta["two_station_xml"])) == meta["two_station_xml_sha256"]
    return manifest


def ensure_cache_template() -> Path | None:
    if CACHE_TEMPLATE.exists() and any(CACHE_TEMPLATE.iterdir()):
        return CACHE_TEMPLATE
    if R32_CACHE_CANDIDATE.exists() and any(R32_CACHE_CANDIDATE.iterdir()):
        CACHE_TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(R32_CACHE_CANDIDATE, CACHE_TEMPLATE)
        return CACHE_TEMPLATE
    return None


def noop_pkt(token: int) -> tuple[float, ...]:
    return (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, float(token), 0.0, 0.0, 0.0)


def move_pkt(
    cid: int, epoch: int, ref_xyz: np.ndarray, dur_s: float, token: int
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
        0.0,
        0.0,
        0.0,
    )


def cancel_pkt(cid: int, epoch: int, token: int) -> tuple[float, ...]:
    return (
        2.0,
        float(cid),
        float(epoch),
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        float(token),
        0.0,
        0.0,
        0.0,
    )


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
    return (
        4.0,
        float(cid),
        float(epoch),
        0.0,
        0.0,
        0.0,
        0.0,
        0.0,
        float(token),
        0.0,
        0.0,
        0.0,
    )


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
    }


def run_cold_episode(
    run_dir: Path,
    scenario: dict[str, Any],
    scene_path: Path,
    controller_factory: Callable[[dict[str, Any], int], Any],
    precompiled_cache: Path | None = None,
    keep_cache: bool = False,
) -> dict[str, Any]:
    """Execute one completely isolated cold-start Go2-X5 MuJoCo+OCS2 mobile episode."""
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
    public_cfg = dict(scenario["public_task"], arm=scenario["arm"], id=scenario["id"])
    controller = controller_factory(public_cfg, token)

    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(
        os.environ,
        R33_ISLAND="1",
        CHANNEL=str(sock_cpp.fileno()),
        TOKEN=str(token),
        OCS2_CODEGEN_DIR=str(cache_dir),
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )
    if scenario.get("async_realtime"):
        env["ASYNC_REALTIME"] = "1"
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
        str(scenario.get("init_grip", 0.0)),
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
                d0 = time.perf_counter_ns()
                reply = controller.step(row)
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
    if not CACHE_TEMPLATE.exists() and cache_dir.exists() and any(cache_dir.iterdir()):
        CACHE_TEMPLATE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(cache_dir, CACHE_TEMPLATE)

    report = controller.summary()
    report.update(
        rc=rc,
        wall_s=round(wall_s, 4),
        safety_stop_seen=safety_stop_seen,
        decision_us_p50=float(np.median(decision_us)) if decision_us else 0.0,
        decision_us_p95=float(np.percentile(decision_us, 95)) if decision_us else 0.0,
        decision_us_max=float(max(decision_us)) if decision_us else 0.0,
    )
    (run_dir / "agent_report.json").write_text(json.dumps(report, indent=2))
    if not keep_cache:
        shutil.rmtree(cache_dir, ignore_errors=True)
    return report
