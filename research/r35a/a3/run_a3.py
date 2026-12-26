"""Hardened Sequential 8-Cell Counterfactual Runner for R35-A3 Closeout.

Strict compliance with `docs/plans/R35A_CLOSEOUT.md` and `reports/audit_r35/A3_APPROVAL.json`
(`grant_id = r35-a3-t1-03-05-v1`, raw SHA-256 `b513785b...`):
  - Verifies clean git working tree, `HEAD == origin/research/r35a-agy`, ancestor `b51db13c...`,
    verbatim `origin/main:reports/audit_r35/A3_APPROVAL.json`, live `testbed35a_a2` (`c5a56501...`)
    and 10 frozen assets + `a2_candidates.json`.
  - Self-held exclusive lock on `$HOME/.cache/rua/r35-physics.lock` held across all 8 children.
  - INSIDE THE LOCK: re-reads grant & atomically creates cross-directory single-consumption receipt
    `$HOME/.local/state/rua/r35a-consumed-v1/r35-a3-t1-03-05-v1.json` via `O_CREAT | O_EXCL` + `fsync`
    + parent directory `fsync`!
  - Executes 8 cells in exact order:
      1..4: A3_T1S2_03_{orig_H1, ARM, BASE, HOLD}
      5..8: A3_T1S2_05_{orig_H1, ARM, BASE, HOLD}
  - Logs FULL loss-free per-tick `feed_raw_52d.bin`, `obs_visible_52d.bin`, `proposals_raw_12d.bin`
    (masking credentials on comparison/hash), `fsm_stream.csv`, and T1-S2-compatible `agent_stream_proj.csv`.
  - Scores every cell anonymously with hardened plant-exact judge v6 (+ v4/v5 side-by-side), verifies
    full `[0, fork_k)` homology & `orig_H1` vs `ARM` full-horizon parity, halts on any stop condition,
    and seals strict-LF zero-private-path ledgers under `reports/r35a/a3/`.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_DIR = R35A_DIR / "a2"
A2_CF_DIR = R35A_DIR / "a2_cf"
A3_DIR = R35A_DIR / "a3"
A3_REP_DIR = REPO_ROOT / "reports/r35a/a3"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
T1_S2_RUNS = OUT_ROOT / "t1_s2_v1_20261226/runs"
PHYSICS_LOCK_PATH = Path.home() / ".cache/rua/r35-physics.lock"
CONSUMED_RECEIPT_PATH = Path.home() / ".local/state/rua/r35a-consumed-v1/r35-a3-t1-03-05-v1.json"
SCENE_TWO_STATION = REPO_ROOT / "research/r34/scenes/scene_two_station.xml"

for _p in (R35A_DIR, R35A_DIR / "testbed", A2_DIR, A2_CF_DIR, A3_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from build35a import verify_readonly_r34_assets  # noqa: E402
from common35a import (  # noqa: E402
    CMD_STRUCT,
    FEED_STRUCT,
    TASK,
    URDF,
    compute_plant_checkpoint_digests,
    ensure_isolated_cache_template,
    unpack_feed,
)
from policy_a2_cf import A2CounterfactualController  # noqa: E402
from scoring_a3_v6 import (  # noqa: E402
    ALL_POST_USED_IDS_EVENTS,
    extract_anonymous_physics_v6,
    score_a3_episode_v6,
)

EXPECTED_APPROVAL_SHA256 = "b513785bd7af2ea9e286e698cacea89175092e896ac30d1b5e70219dfc2760b9"
EXPECTED_TESTBED_SHA256 = "c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a"
EXPECTED_BASE_SHA = "b51db13c5cb7a3ead4ec42137d5cb2811cf00643"
EXPECTED_GRANT_ID = "r35-a3-t1-03-05-v1"
PRIVATE_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")


class A3LaunchError(RuntimeError):
    """Raised on any mandatory R35-A3 pre-launch, approval, lock, consumption, or runtime invariant failure."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sanitize_asset_key(k: str) -> str:
    if k.startswith("research/"):
        return k
    p = Path(k)
    if p.name == "policy.pt":
        return f"frozen:{p.parent.name}/{p.name}"
    return f"frozen:{p.name}"


def _write_lf_clean(path: Path, text: str) -> None:
    raw = text.replace("\r\n", "\n").encode("utf-8")
    assert b"\r" not in raw, f"CR detected in {path}"
    for m in PRIVATE_MARKERS:
        assert m.encode("utf-8") not in raw, f"Private path {m!r} leaked in {path}"
    path.write_bytes(raw)


def _write_csv_clean(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    _write_lf_clean(path, buf.getvalue())


def validate_a3_approval(approval_path: Path) -> tuple[dict[str, Any], str]:
    """Validate local verbatim copy of `A3_APPROVAL.json` against grant constraints."""
    raw = approval_path.read_bytes()
    sha = sha256_bytes(raw)
    if sha != EXPECTED_APPROVAL_SHA256:
        raise A3LaunchError(f"A3 approval SHA mismatch: {sha} != {EXPECTED_APPROVAL_SHA256}")
    doc = json.loads(raw.decode("utf-8"))
    if (
        doc.get("stage") != "R35-A3"
        or doc.get("decision") != "APPROVE_CONDITIONAL_ONCE"
        or doc.get("grant_id") != EXPECTED_GRANT_ID
        or doc.get("simulation_only") is not True
        or doc.get("base_sha") != EXPECTED_BASE_SHA
        or doc.get("testbed35a_a2_sha256") != EXPECTED_TESTBED_SHA256
        or doc.get("count") != 8
        or doc.get("reruns") != 0
        or doc.get("additional_screens") != 0
        or doc.get("deadline_tick") != 4200
        or doc.get("read_only_until_tick") != 4400
    ):
        raise A3LaunchError("A3 approval invariants violated!")

    expected_order = [
        (1, "T1S2_03", "orig_H1", "A3_T1S2_03_orig_H1"),
        (2, "T1S2_03", "ARM", "A3_T1S2_03_ARM"),
        (3, "T1S2_03", "BASE", "A3_T1S2_03_BASE"),
        (4, "T1S2_03", "HOLD", "A3_T1S2_03_HOLD"),
        (5, "T1S2_05", "orig_H1", "A3_T1S2_05_orig_H1"),
        (6, "T1S2_05", "ARM", "A3_T1S2_05_ARM"),
        (7, "T1S2_05", "BASE", "A3_T1S2_05_BASE"),
        (8, "T1S2_05", "HOLD", "A3_T1S2_05_HOLD"),
    ]
    got = [(int(c["order"]), c["candidate_id"], c["branch"], c["cell_id"]) for c in doc["cells"]]
    if got != expected_order:
        raise A3LaunchError(f"A3 cell execution order mismatch: {got}")
    return doc, sha


def build_a3_public_controller_cfg(state_cfg: dict[str, Any], branch: str) -> dict[str, Any]:
    """Strictly construct public controller config: ZERO fork_tick, candidate_id, disturbances, or labels!"""
    slot_xy = [
        float(state_cfg["public_task"]["slot_b_xy"][0]),
        float(state_cfg["public_task"]["slot_b_xy"][1]),
    ]
    return {
        "arm": "H1",
        "skill": "G1",
        "layout": "parallel",
        "station_b_yaw": 0.0,
        "slot_b_xy": slot_xy,
        "slot_shift_tick": -1,
        "slot_shift_xy": None,
        "duration_ticks": 4200,
        "freeze_task_tick": 4200,
        "branch": branch,
    }


def build_a3_plant_env(
    *,
    sock_fd: int,
    token: int,
    cache_dir: Path,
    fork_tick: int,
    branch: str,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Exact frozen plant env flags per R35A_CLOSEOUT.md §2.5 (checkpoint tick for plant judge ONLY!)."""
    env = dict(os.environ if base_env is None else base_env)
    env.update(
        {
            "R35A_ISLAND": "1",
            "CHANNEL": str(sock_fd),
            "TOKEN": str(token),
            "OCS2_CODEGEN_DIR": str(cache_dir),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "ASYNC_REALTIME": "0",
            "R35A_PREFIX_SCREEN_STOP": "0",
            "R35A_CHECKPOINT_TICK": str(int(fork_tick)),
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_EXTRA_CYCLES": "280",
            "R35A_EXTEND_HOLD": "1" if branch == "HOLD" else "0",
        }
    )
    return env


@contextmanager
def hold_exclusive_physics_lock(
    lock_path: Path = PHYSICS_LOCK_PATH,
    *,
    inherited_fd_env: str = "RUA_PHYSICS_LOCK_FD",
) -> Iterator[dict[str, Any]]:
    """Self-held exclusive shared physics lock held continuously across all 8 child processes."""
    if fcntl is None:  # pragma: no cover
        raise A3LaunchError("fcntl is required for POSIX shared physics lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    inherited = os.environ.get(inherited_fd_env, "").strip()
    if inherited:
        fd_num = int(inherited)
        st_fd = os.fstat(fd_num)
        st_p = os.stat(lock_path)
        if (st_fd.st_dev, st_fd.st_ino) != (st_p.st_dev, st_p.st_ino):
            raise A3LaunchError(
                f"Inherited {inherited_fd_env}={fd_num} inode mismatch vs {lock_path}"
            )
        yield {"mode": "inherited_verified_fd", "pid": os.getpid()}
        return

    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o666)
    locked = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except BlockingIOError as exc:
            os.close(fd)
            raise A3LaunchError(f"Shared physics lock {lock_path} is currently BUSY!") from exc
        os.ftruncate(fd, 0)
        os.write(
            fd,
            json.dumps({"owner": "r35a_a3", "pid": os.getpid(), "utc_s": time.time()}).encode(
                "utf-8"
            ),
        )
        yield {"mode": "self_held_flock_ex", "pid": os.getpid()}
    finally:
        if locked:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)


def atomically_consume_grant_in_lock(receipt_path: Path, payload: dict[str, Any]) -> None:
    """Atomically consume the single-use grant across ALL output dirs via O_CREAT|O_EXCL + fsync."""
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    try:
        fd = os.open(str(receipt_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError as exc:
        raise A3LaunchError(
            f"Grant {EXPECTED_GRANT_ID} ALREADY CONSUMED ({receipt_path}); ZERO reruns permitted!"
        ) from exc
    try:
        os.write(fd, raw)
        os.fsync(fd)
    finally:
        os.close(fd)
    # Also fsync parent directory for crash durability
    if hasattr(os, "O_RDONLY"):
        try:
            dfd = os.open(str(receipt_path.parent), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass


def _verify_git_and_origin_approval(repo_root: Path, approval_path: Path) -> dict[str, str]:
    """Verify clean tree, HEAD == origin/research/r35a-agy, ancestor b51db13c, and origin/main approval bytes."""
    st = subprocess.check_output(["git", "status", "--porcelain"], cwd=repo_root, text=True).strip()
    if st:
        raise A3LaunchError(f"Refusing to run physics on dirty git tree:\n{st}")
    head_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=repo_root, text=True
    ).strip()
    remote_sha = subprocess.check_output(
        ["git", "rev-parse", "origin/research/r35a-agy"], cwd=repo_root, text=True
    ).strip()
    if head_sha != remote_sha:
        raise A3LaunchError(
            f"HEAD ({head_sha}) != origin/research/r35a-agy ({remote_sha}); push & await CI first!"
        )
    anc = subprocess.run(
        ["git", "merge-base", "--is-ancestor", EXPECTED_BASE_SHA, head_sha], cwd=repo_root
    )
    if anc.returncode != 0:
        raise A3LaunchError(f"HEAD ({head_sha}) is not descended from {EXPECTED_BASE_SHA}!")
    main_sha = subprocess.check_output(
        ["git", "rev-parse", "origin/main"], cwd=repo_root, text=True
    ).strip()
    origin_app_raw = subprocess.check_output(
        ["git", "show", "origin/main:reports/audit_r35/A3_APPROVAL.json"], cwd=repo_root
    )
    if origin_app_raw != approval_path.read_bytes():
        raise A3LaunchError(
            "Local a3_approval.json differs from origin/main:reports/audit_r35/A3_APPROVAL.json!"
        )
    return {"head_sha": head_sha, "origin_main_sha": main_sha}


def _verify_live_binary_and_assets() -> tuple[Path, str, dict[str, str]]:
    exe = OUT_ROOT / "build_a2/testbed35a_a2"
    if not exe.is_file():
        raise A3LaunchError(f"Frozen testbed35a_a2 missing on disk: {exe}")
    actual_bin = sha256_file(exe)
    if actual_bin != EXPECTED_TESTBED_SHA256:
        raise A3LaunchError(
            f"LIVE testbed35a_a2 hash drift: {actual_bin} != {EXPECTED_TESTBED_SHA256}"
        )

    raw_assets = verify_readonly_r34_assets(REPO_ROOT)
    raw_assets["research/r34/scenes/scene_two_station.xml"] = sha256_file(SCENE_TWO_STATION)
    raw_assets["research/r35a/a2_candidates.json"] = sha256_file(R35A_DIR / "a2_candidates.json")
    sanitized = {_sanitize_asset_key(k): v for k, v in raw_assets.items()}

    lm = json.loads((A3_DIR / "a3_lock_manifest.json").read_text(encoding="utf-8"))
    for k, exp in lm["frozen_assets_sha256"].items():
        if sanitized.get(k) != exp:
            raise A3LaunchError(f"LIVE frozen asset drift on {k}: {sanitized.get(k)} != {exp}")
    return exe, actual_bin, sanitized


def run_one_a3_cell(
    cell_cfg: dict[str, Any],
    state_cfg: dict[str, Any],
    *,
    run_dir: Path,
    exe_path: Path,
    campaign_tag: str,
    plant_launcher: Callable[..., subprocess.Popen[bytes]] | None = None,
) -> dict[str, Any]:
    """Execute one isolated A3 counterfactual cell with FULL 52d FEED & 12d proposal raw binary logging."""
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing A3 run_dir: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)

    cache_dir = run_dir / "cache"
    tpl = ensure_isolated_cache_template()
    if tpl is not None and tpl.exists() and plant_launcher is None:
        shutil.copytree(tpl, cache_dir)
    else:
        cache_dir.mkdir()

    dist_file = run_dir / "disturbances.txt"
    _write_lf_clean(dist_file, "\n".join(state_cfg["disturbances"]) + "\n")

    cid_cell = str(cell_cfg["cell_id"])
    branch = str(cell_cfg["branch"])
    token = int(hashlib.sha256(f"a3_{campaign_tag}_{cid_cell}".encode()).hexdigest()[:7], 16)
    public_cfg = build_a3_public_controller_cfg(state_cfg, branch)

    intent = {
        "schema_version": "r35a_a3_intent_v1",
        "grant_id": EXPECTED_GRANT_ID,
        "campaign_tag": campaign_tag,
        "order": int(cell_cfg["order"]),
        "cell_id": cid_cell,
        "candidate_id": state_cfg["candidate_id"],
        "branch": branch,
        "origin_step": int(state_cfg["origin_step"]),
        "fork_tick": int(state_cfg["fork_tick"]),
        "fork_k": int(state_cfg["fork_k"]),
        "phase": int(state_cfg["phase"]),
        "shift": int(state_cfg["shift"]),
        "public_task": state_cfg["public_task"],
        "env_flags": {
            "ASYNC_REALTIME": "0",
            "R35A_PREFIX_SCREEN_STOP": "0",
            "R35A_CHECKPOINT_TICK": str(int(state_cfg["fork_tick"])),
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_EXTRA_CYCLES": "280",
            "R35A_EXTEND_HOLD": "1" if branch == "HOLD" else "0",
        },
        "launched_utc_epoch_s": time.time(),
    }
    _write_lf_clean(run_dir / "intent.json", json.dumps(intent, indent=2) + "\n")

    controller = A2CounterfactualController(public_cfg, token)
    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = build_a3_plant_env(
        sock_fd=sock_cpp.fileno(),
        token=token,
        cache_dir=cache_dir,
        fork_tick=int(state_cfg["fork_tick"]),
        branch=branch,
    )
    cmd = [
        str(exe_path),
        str(SCENE_TWO_STATION),
        str(TASK),
        str(cache_dir),
        str(URDF),
        str(int(state_cfg["phase"])),
        str(int(state_cfg["shift"])),
        "4200",
        str(dist_file),
        "0.044",
    ]

    proj_fields = [
        "tick",
        "sim_t",
        "obs_t",
        "plant_mode",
        "plant_epoch",
        "plant_active_cid",
        "arm_busy",
        "walk_busy",
        "phase_before",
        "phase_enter_tick_before",
        "phase_after",
        "phase_enter_tick_after",
        "obj_x",
        "obj_y",
        "obj_z",
        "obj_vx",
        "obj_vy",
        "obj_vz",
        "base_x",
        "base_y",
        "base_z",
        "base_yaw",
        "ee_x",
        "ee_y",
        "ee_z",
        "pad_contacts",
        "obj_support",
        "feet_mask",
        "cmd_op",
        "cmd_cid",
        "cmd_epoch",
        "cmd_v0",
        "cmd_v1",
        "cmd_v2",
        "cmd_v3",
        "cmd_grip",
    ]
    fsm_fields = [
        "tick",
        "phase_before",
        "phase_enter_tick_before",
        "phase_after",
        "phase_enter_tick_after",
        "sub_iters",
        "recovery_attempts",
        "base_reposition_count",
        "cid",
    ]

    feed_chunks: list[bytes] = []
    obs_chunks: list[bytes] = []
    prop_chunks: list[bytes] = []
    proj_rows: list[dict[str, Any]] = []
    fsm_rows: list[dict[str, Any]] = []
    t_wall0 = time.monotonic()
    safety_stop_seen = False

    with (run_dir / "plant.log").open("wb") as logf:
        if plant_launcher is not None:
            proc = plant_launcher(cmd=cmd, cwd=run_dir, env=env, sock_cpp=sock_cpp, logf=logf)
        else:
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
                f = unpack_feed(row)
                if row[29] > 0.5:
                    safety_stop_seen = True
                    controller.on_safety_stop(row)
                    break
                ph_before = str(controller.phase)
                enter_before = int(controller.phase_enter_tick)
                reply = controller.step(row)
                ph_after = str(controller.phase)
                enter_after = int(controller.phase_enter_tick)
                packed_reply = CMD_STRUCT.pack(*reply)

                feed_chunks.append(raw)
                obs_chunks.append(raw)  # oracle mode: visible obs == raw 52d feed
                prop_chunks.append(packed_reply)

                fsm_rows.append(
                    {
                        "tick": int(f["tick"]),
                        "phase_before": ph_before,
                        "phase_enter_tick_before": enter_before,
                        "phase_after": ph_after,
                        "phase_enter_tick_after": enter_after,
                        "sub_iters": int(controller.sub_iters),
                        "recovery_attempts": int(controller.recovery_attempts),
                        "base_reposition_count": int(controller.base_reposition_count),
                        "cid": int(controller.cid),
                    }
                )
                proj_rows.append(
                    {
                        "tick": int(f["tick"]),
                        "sim_t": f"{float(f['sim_t']):.6f}",
                        "obs_t": f"{float(f['obs_t']):.6f}",
                        "plant_mode": int(round(float(row[4]))),
                        "plant_epoch": int(f["epoch"]),
                        "plant_active_cid": int(round(float(row[6]))),
                        "arm_busy": int(bool(f["arm_busy"])),
                        "walk_busy": int(bool(f["walk_busy"])),
                        "phase_before": ph_before,
                        "phase_enter_tick_before": enter_before,
                        "phase_after": ph_after,
                        "phase_enter_tick_after": enter_after,
                        "obj_x": f"{float(f['obj_pos'][0]):.9f}",
                        "obj_y": f"{float(f['obj_pos'][1]):.9f}",
                        "obj_z": f"{float(f['obj_pos'][2]):.9f}",
                        "obj_vx": f"{float(f['obj_vel'][0]):.9f}",
                        "obj_vy": f"{float(f['obj_vel'][1]):.9f}",
                        "obj_vz": f"{float(f['obj_vel'][2]):.9f}",
                        "base_x": f"{float(f['base_pos'][0]):.9f}",
                        "base_y": f"{float(f['base_pos'][1]):.9f}",
                        "base_z": f"{float(f['base_pos'][2]):.9f}",
                        "base_yaw": f"{float(f['base_yaw']):.9f}",
                        "ee_x": f"{float(f['ee'][0]):.9f}",
                        "ee_y": f"{float(f['ee'][1]):.9f}",
                        "ee_z": f"{float(f['ee'][2]):.9f}",
                        "pad_contacts": int(f["pad_contacts"]),
                        "obj_support": int(f["obj_support"]),
                        "feet_mask": int(f["feet"]),
                        "cmd_op": int(round(float(reply[0]))),
                        "cmd_cid": int(round(float(reply[1]))),
                        "cmd_epoch": int(round(float(reply[2]))),
                        "cmd_v0": f"{float(reply[3]):.9f}",
                        "cmd_v1": f"{float(reply[4]):.9f}",
                        "cmd_v2": f"{float(reply[5]):.9f}",
                        "cmd_v3": f"{float(reply[6]):.9f}",
                        "cmd_grip": f"{float(reply[7]):.6f}",
                    }
                )
                sock_py.sendall(packed_reply)
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            sock_py.close()
        rc = proc.wait()

    wall_s = round(time.monotonic() - t_wall0, 3)
    (run_dir / "feed_raw_52d.bin").write_bytes(b"".join(feed_chunks))
    (run_dir / "obs_visible_52d.bin").write_bytes(b"".join(obs_chunks))
    (run_dir / "proposals_raw_12d.bin").write_bytes(b"".join(prop_chunks))
    _write_csv_clean(run_dir / "fsm_stream.csv", fsm_rows, fsm_fields)
    _write_csv_clean(run_dir / "agent_stream_proj.csv", proj_rows, proj_fields)

    if controller.fork_snapshot_bytes is not None:
        (run_dir / "fork_checkpoint_agent_immutable.json").write_bytes(
            controller.fork_snapshot_bytes
        )

    plant_ckpt = compute_plant_checkpoint_digests(run_dir)
    if plant_ckpt is not None:
        _write_lf_clean(
            run_dir / "fork_checkpoint_plant_digests.json",
            json.dumps(plant_ckpt, indent=2) + "\n",
        )

    # Compute masked raw 52d (zero mono_ns col 3) & 12d (zero token col 8) hashes (never publish raw token!)
    feed_arr = (
        np.frombuffer(b"".join(feed_chunks), dtype="<f8").reshape(-1, 52).copy()
        if feed_chunks
        else np.zeros((0, 52))
    )
    prop_arr = (
        np.frombuffer(b"".join(prop_chunks), dtype="<f8").reshape(-1, 12).copy()
        if prop_chunks
        else np.zeros((0, 12))
    )
    if len(feed_arr) > 0:
        feed_arr[:, 3] = 0.0
    if len(prop_arr) > 0:
        prop_arr[:, 8] = 0.0

    rep = controller.summary()
    rep.update(
        {
            "cell_id": cid_cell,
            "candidate_id": state_cfg["candidate_id"],
            "order": int(cell_cfg["order"]),
            "plant_rc": rc,
            "wall_s": wall_s,
            "safety_stop_seen": safety_stop_seen,
            "raw_stream_ticks": len(feed_chunks),
            "feed_52d_masked_sha256": sha256_bytes(
                np.ascontiguousarray(feed_arr, dtype="<f8").tobytes()
            ),
            "proposals_12d_masked_sha256": sha256_bytes(
                np.ascontiguousarray(prop_arr, dtype="<f8").tobytes()
            ),
            "plant_all_blocks_sha256": None
            if plant_ckpt is None
            else plant_ckpt["all_blocks_sha256"],
        }
    )
    _write_lf_clean(run_dir / "agent_report.json", json.dumps(rep, indent=2) + "\n")

    return {
        "cell": cell_cfg,
        "state": state_cfg,
        "run_dir": run_dir,
        "report": rep,
        "plant_ckpt": plant_ckpt,
        "wall_s": wall_s,
        "plant_rc": rc,
        "safety_stop_seen": safety_stop_seen,
    }


def _first_array_diff(a: np.ndarray, b: np.ndarray) -> tuple[int | None, int | None, float]:
    n = min(len(a), len(b))
    if n == 0:
        return (None, None, 0.0) if len(a) == len(b) else (0, 0, 0.0)
    diff = np.abs(a[:n] - b[:n])
    max_d = float(diff.max())
    if max_d == 0.0 and len(a) == len(b):
        return None, None, 0.0
    nz = np.argwhere(diff > 0.0)
    if len(nz) > 0:
        return int(nz[0, 0]), int(nz[0, 1]), max_d
    return n, 0, max_d


def _load_events_nonwall(
    p: Path, max_step_excl: int | None = None
) -> tuple[list[tuple[str, ...]], list[int]]:
    with p.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    if max_step_excl is not None:
        rows = [r for r in rows if int(r["step"]) < max_step_excl]
    nw = [
        (
            r["tick"],
            r["step"],
            r["sim_time"],
            r["event"],
            r["id"],
            r["epoch"],
            r["dx"],
            r["dy"],
            r["dz"],
            r["dur"],
            r["grip"],
        )
        for r in rows
    ]
    uids = sorted({int(r["id"]) for r in rows if r["event"] in ALL_POST_USED_IDS_EVENTS})
    return nw, uids


def _audit_a3_homology_and_parity(
    state_cfg: dict[str, Any],
    state_results: list[dict[str, Any]],
    prelaunch_state: dict[str, Any] | None,
    screen_runs_dir: Path | None,
) -> tuple[list[dict[str, Any]], bool, bool]:
    """Verify full [0, fork_k) raw homology (including 52d/12d streams) & full-horizon orig_H1==ARM parity."""
    fork_k = int(state_cfg["fork_k"])
    fork_tick = int(state_cfg["fork_tick"])
    cid = str(state_cfg["candidate_id"])
    tk_cols = [0, 1, 2] + list(range(4, 24))

    by_br = {r["cell"]["branch"]: r for r in state_results}
    orig = by_br["orig_H1"]
    orig_dir = orig["run_dir"]

    orig_st = np.fromfile(orig_dir / "states.bin", dtype="<f8").reshape(-1, 64)
    orig_tk = np.fromfile(orig_dir / "ticks.bin", dtype="<f8").reshape(-1, 24)
    orig_st_pre = orig_st[orig_st[:, 0] < fork_k, :63]
    orig_tk_pre = orig_tk[orig_tk[:, 0] < fork_k][:, tk_cols]
    orig_ev_pre, orig_u_pre = _load_events_nonwall(orig_dir / "events.csv", fork_k)
    orig_feed = np.fromfile(orig_dir / "feed_raw_52d.bin", dtype="<f8").reshape(-1, 52).copy()
    orig_prop = np.fromfile(orig_dir / "proposals_raw_12d.bin", dtype="<f8").reshape(-1, 12).copy()
    if len(orig_feed) > 0:
        orig_feed[:, 3] = 0.0
    if len(orig_prop) > 0:
        orig_prop[:, 8] = 0.0
    orig_feed_pre = orig_feed[orig_feed[:, 0] < fork_tick] if len(orig_feed) > 0 else orig_feed
    orig_prop_pre = orig_prop[: len(orig_feed_pre)]
    orig_ckpt = orig["plant_ckpt"]
    orig_fsm_sha = str(orig["report"].get("fork_snapshot_sha256") or "")

    # Optional screen archive reference (present in real runs; None in unit mock tests)
    scr_dir = (
        (screen_runs_dir / cid)
        if (screen_runs_dir is not None and (screen_runs_dir / cid).is_dir())
        else None
    )
    scr_st_pre = scr_tk_pre = scr_ev_pre = scr_u_pre = scr_stream_pre = None
    scr_dist_raw = None
    if scr_dir is not None:
        s_st = np.fromfile(scr_dir / "states.bin", dtype="<f8").reshape(-1, 64)
        s_tk = np.fromfile(scr_dir / "ticks.bin", dtype="<f8").reshape(-1, 24)
        scr_st_pre = s_st[s_st[:, 0] < fork_k, :63]
        scr_tk_pre = s_tk[s_tk[:, 0] < fork_k][:, tk_cols]
        scr_ev_pre, scr_u_pre = _load_events_nonwall(scr_dir / "events.csv", fork_k)
        scr_dist_raw = (scr_dir / "disturbance_log.csv").read_bytes()
        with (scr_dir / "agent_stream.csv").open(encoding="utf-8", newline="") as f:
            scr_stream_pre = [row for row in csv.DictReader(f) if int(row["tick"]) < fork_tick]

    pre_cmd_plant_blocks = (
        prelaunch_state["plant_checkpoint_audit"]["pre_cmd_derived_block_sha256"]
        if prelaunch_state is not None
        else None
    )

    rows: list[dict[str, Any]] = []
    hom_ok = True
    parity_ok = True

    for r in state_results:
        br = str(r["cell"]["branch"])
        rdir = r["run_dir"]
        st = np.fromfile(rdir / "states.bin", dtype="<f8").reshape(-1, 64)
        tk = np.fromfile(rdir / "ticks.bin", dtype="<f8").reshape(-1, 24)
        st_pre = st[st[:, 0] < fork_k, :63]
        tk_pre = tk[tk[:, 0] < fork_k][:, tk_cols]
        ev_pre, u_pre = _load_events_nonwall(rdir / "events.csv", fork_k)
        feed = np.fromfile(rdir / "feed_raw_52d.bin", dtype="<f8").reshape(-1, 52).copy()
        prop = np.fromfile(rdir / "proposals_raw_12d.bin", dtype="<f8").reshape(-1, 12).copy()
        if len(feed) > 0:
            feed[:, 3] = 0.0
        if len(prop) > 0:
            prop[:, 8] = 0.0
        feed_pre = feed[feed[:, 0] < fork_tick] if len(feed) > 0 else feed
        prop_pre = prop[: len(feed_pre)]
        pckpt = r["plant_ckpt"]
        fsm_sha = str(r["report"].get("fork_snapshot_sha256") or "")

        intra_st_d = _first_array_diff(orig_st_pre, st_pre)
        intra_tk_d = _first_array_diff(orig_tk_pre, tk_pre)
        intra_f_d = _first_array_diff(orig_feed_pre, feed_pre)
        intra_p_d = _first_array_diff(orig_prop_pre, prop_pre)
        intra_plant_ok = bool(
            pckpt is not None
            and orig_ckpt is not None
            and pckpt["block_sha256"] == orig_ckpt["block_sha256"]
        )
        intra_fsm_ok = bool(fsm_sha == orig_fsm_sha and len(fsm_sha) == 64)

        scr_st_ok = (
            True if scr_st_pre is None else (_first_array_diff(scr_st_pre, st_pre)[0] is None)
        )
        scr_tk_ok = (
            True if scr_tk_pre is None else (_first_array_diff(scr_tk_pre, tk_pre)[0] is None)
        )
        scr_ev_ok = True if scr_ev_pre is None else (ev_pre == scr_ev_pre and u_pre == scr_u_pre)
        scr_dist_ok = (
            True
            if scr_dist_raw is None
            else ((rdir / "disturbance_log.csv").read_bytes() == scr_dist_raw)
        )
        if scr_stream_pre is not None:
            with (rdir / "agent_stream_proj.csv").open(encoding="utf-8", newline="") as f:
                proj_pre = [row for row in csv.DictReader(f) if int(row["tick"]) < fork_tick]
            scr_stream_ok = proj_pre == scr_stream_pre
        else:
            scr_stream_ok = True
        scr_plant_ok = (
            True
            if pre_cmd_plant_blocks is None
            else bool(pckpt is not None and pckpt["block_sha256"] == pre_cmd_plant_blocks)
        )
        scr_fsm_ok = (
            True if prelaunch_state is None else (fsm_sha == prelaunch_state["fsm_snapshot_sha256"])
        )

        # Full-horizon parity check on orig_H1 vs ARM
        p_exact: bool | str = ""
        p_horizon: int | str = ""
        if br == "orig_H1" and "ARM" in by_br:
            arm_dir = by_br["ARM"]["run_dir"]
            ast = np.fromfile(arm_dir / "states.bin", dtype="<f8").reshape(-1, 64)
            atk = np.fromfile(arm_dir / "ticks.bin", dtype="<f8").reshape(-1, 24)
            aev, au = _load_events_nonwall(arm_dir / "events.csv")
            oev, ou = _load_events_nonwall(orig_dir / "events.csv")
            af = np.fromfile(arm_dir / "feed_raw_52d.bin", dtype="<f8").reshape(-1, 52).copy()
            ap = np.fromfile(arm_dir / "proposals_raw_12d.bin", dtype="<f8").reshape(-1, 12).copy()
            if len(af) > 0:
                af[:, 3] = 0.0
            if len(ap) > 0:
                ap[:, 8] = 0.0
            p_exact = bool(
                _first_array_diff(orig_st[:, :63], ast[:, :63])[0] is None
                and _first_array_diff(orig_tk[:, tk_cols], atk[:, tk_cols])[0] is None
                and oev == aev
                and ou == au
                and _first_array_diff(orig_feed, af)[0] is None
                and _first_array_diff(orig_prop, ap)[0] is None
            )
            p_horizon = len(orig_st)
            if not p_exact:
                parity_ok = False

        cell_hom_ok = bool(
            intra_st_d[0] is None
            and intra_tk_d[0] is None
            and ev_pre == orig_ev_pre
            and u_pre == orig_u_pre
            and intra_f_d[0] is None
            and intra_p_d[0] is None
            and (intra_plant_ok if pckpt is not None else True)
            and (intra_fsm_ok if fsm_sha else True)
            and scr_st_ok
            and scr_tk_ok
            and scr_ev_ok
            and scr_dist_ok
            and scr_stream_ok
            and scr_plant_ok
            and scr_fsm_ok
        )
        if not cell_hom_ok:
            hom_ok = False

        rows.append(
            {
                "order": int(r["cell"]["order"]),
                "cell_id": r["cell"]["cell_id"],
                "candidate_id": cid,
                "branch": br,
                "fork_tick": fork_tick,
                "fork_k": fork_k,
                "intra_states_pre_exact": intra_st_d[0] is None,
                "intra_ticks_pre_exact": intra_tk_d[0] is None,
                "intra_events_and_usedids_pre_exact": ev_pre == orig_ev_pre and u_pre == orig_u_pre,
                "intra_feed_52d_pre_exact": intra_f_d[0] is None,
                "intra_proposals_12d_pre_exact": intra_p_d[0] is None,
                "intra_plant_11blocks_raw_exact": intra_plant_ok,
                "intra_fsm_snapshot_exact": intra_fsm_ok,
                "screen_states_pre_exact": scr_st_ok,
                "screen_ticks_pre_exact": scr_tk_ok,
                "screen_events_and_usedids_pre_exact": scr_ev_ok,
                "screen_disturbance_log_exact": scr_dist_ok,
                "screen_agent_stream_proj_exact": scr_stream_ok,
                "screen_plant_pre_cmd_derived_exact": scr_plant_ok,
                "screen_fsm_snapshot_exact": scr_fsm_ok,
                "used_ids_pre_count": len(u_pre),
                "prefix_sha256": sha256_bytes(np.ascontiguousarray(st_pre, dtype="<f8").tobytes()),
                "fsm_snapshot_sha256": fsm_sha,
                "plant_all_blocks_sha256": "" if pckpt is None else str(pckpt["all_blocks_sha256"]),
                "feed_52d_masked_sha256": r["report"]["feed_52d_masked_sha256"],
                "proposals_12d_masked_sha256": r["report"]["proposals_12d_masked_sha256"],
                "parity_partner": f"A3_{cid}_ARM" if br == "orig_H1" else "",
                "parity_horizon_steps": p_horizon,
                "parity_exact": p_exact,
                "cell_homology_ok": cell_hom_ok,
            }
        )
    return rows, hom_ok, parity_ok


def run_a3_campaign(
    campaign_tag: str,
    *,
    approval_path: Path = A3_DIR / "a3_approval.json",
    out_root: Path = OUT_ROOT,
    rep_dir: Path = A3_REP_DIR,
    lock_path: Path = PHYSICS_LOCK_PATH,
    receipt_path: Path = CONSUMED_RECEIPT_PATH,
    screen_runs_dir: Path | None = T1_S2_RUNS,
    skip_git_checks: bool = False,
    skip_live_asset_check: bool = False,
    exe_override: Path | None = None,
    plant_launcher: Callable[..., subprocess.Popen[bytes]] | None = None,
) -> dict[str, Any]:
    """Execute the single-use conditionally approved 8-cell R35-A3 counterfactual batch."""
    approval, app_sha = validate_a3_approval(approval_path)

    if skip_git_checks:
        git_info = {"head_sha": "mock_head", "origin_main_sha": "mock_main"}
    else:
        git_info = _verify_git_and_origin_approval(REPO_ROOT, approval_path)

    camp_dir = out_root / f"a3_{campaign_tag}"
    if camp_dir.exists():
        raise A3LaunchError(f"Campaign output dir already exists: {camp_dir}")

    if skip_live_asset_check:
        assert exe_override is not None
        exe_path = exe_override
        live_bin_sha = EXPECTED_TESTBED_SHA256
        live_assets: dict[str, str] = {}
        prelaunch_by_cid: dict[str, dict[str, Any]] = {}
    else:
        exe_path, live_bin_sha, live_assets = _verify_live_binary_and_assets()
        pre_doc = json.loads((rep_dir / "prelaunch_a3_audit.json").read_text(encoding="utf-8"))
        prelaunch_by_cid = {x["candidate_id"]: x for x in pre_doc["states_audit"]}

    state_by_cid = {s["candidate_id"]: s for s in approval["states"]}
    all_results: list[dict[str, Any]] = []
    stop_reason = "completed_all_8_cells"
    first_failure: dict[str, Any] | None = None

    with hold_exclusive_physics_lock(lock_path) as lock_info:
        # INSIDE THE LOCK: re-read & verify grant bytes + atomically consume cross-dir receipt!
        _, app_sha_in_lock = validate_a3_approval(approval_path)
        assert app_sha_in_lock == app_sha
        atomically_consume_grant_in_lock(
            receipt_path,
            {
                "schema_version": "r35a_a3_consumed_grant_v1",
                "grant_id": EXPECTED_GRANT_ID,
                "campaign_tag": campaign_tag,
                "execution_sha": git_info["head_sha"],
                "origin_main_sha": git_info["origin_main_sha"],
                "approval_sha256": app_sha,
                "lock_info": lock_info,
                "consumed_utc_s": time.time(),
            },
        )

        camp_dir.mkdir(parents=True, exist_ok=False)
        (camp_dir / "runs").mkdir()

        for cell_cfg in approval["cells"]:
            cid = cell_cfg["candidate_id"]
            st_cfg = state_by_cid[cid]
            rdir = camp_dir / "runs" / cell_cfg["cell_id"]
            print(
                f"[R35-A3] Running {cell_cfg['order']}/8: {cell_cfg['cell_id']} "
                f"(fork_tick={st_cfg['fork_tick']} t_rem={st_cfg['remaining_ticks'] * 0.01:.2f}s branch={cell_cfg['branch']})...",
                flush=True,
            )
            try:
                res = run_one_a3_cell(
                    cell_cfg,
                    st_cfg,
                    run_dir=rdir,
                    exe_path=exe_path,
                    campaign_tag=campaign_tag,
                    plant_launcher=plant_launcher,
                )
            except Exception as exc:
                stop_reason = f"technical_abort:{cell_cfg['cell_id']}:{type(exc).__name__}"
                first_failure = {"cell_id": cell_cfg["cell_id"], "reason": str(exc)}
                break
            all_results.append(res)

            # Check immediate stop conditions (crash / safety stop)
            mk_lines = (
                (rdir / "markers.csv").read_text(encoding="utf-8").splitlines()[1:]
                if (rdir / "markers.csv").is_file()
                else []
            )
            has_stop = res["safety_stop_seen"] or any("SAFETY_STOP" in ln for ln in mk_lines)
            if int(res["plant_rc"]) != 0 or has_stop:
                stop_reason = f"stop_condition:{cell_cfg['cell_id']}:rc={res['plant_rc']},safety_stop={has_stop}"
                first_failure = {
                    "cell_id": cell_cfg["cell_id"],
                    "plant_rc": res["plant_rc"],
                    "safety_stop": has_stop,
                }
                break

    # Score all completed cells anonymously with hardened v6 (+ v4/v5) & run homology/parity checks
    rep_dir.mkdir(parents=True, exist_ok=True)
    hom_rows: list[dict[str, Any]] = []
    all_hom_ok = True
    all_parity_ok = True
    for st_cfg in approval["states"]:
        cid = st_cfg["candidate_id"]
        st_res = [r for r in all_results if r["state"]["candidate_id"] == cid]
        if st_res and any(r["cell"]["branch"] == "orig_H1" for r in st_res):
            h_r, h_ok, p_ok = _audit_a3_homology_and_parity(
                st_cfg, st_res, prelaunch_by_cid.get(cid), screen_runs_dir
            )
            hom_rows.extend(h_r)
            all_hom_ok = all_hom_ok and h_ok
            all_parity_ok = all_parity_ok and p_ok

    scored_by_cell: dict[str, dict[str, Any]] = {}
    for r in all_results:
        c = r["cell"]
        s = r["state"]
        br = c["branch"]
        init_act = "ARM" if br in ("orig_H1", "ARM") else br
        ph = extract_anonymous_physics_v6(r["run_dir"])
        sc = score_a3_episode_v6(
            ph,
            target_slot_xy=s["public_task"]["slot_b_xy"],
            report=r["report"],
            fork_tick=int(s["fork_tick"]),
            branch=br,
            initial_action=init_act,
            phase=int(s["phase"]),
            shift=int(s["shift"]),
            include_v4_v5=not skip_live_asset_check,
        )
        scored_by_cell[c["cell_id"]] = sc

    hold_path_by_cid = {
        r["state"]["candidate_id"]: scored_by_cell[r["cell"]["cell_id"]][
            "post_fork_base_path_m_unrounded"
        ]
        for r in all_results
        if r["cell"]["branch"] == "HOLD"
    }

    ep_rows: list[dict[str, Any]] = []
    ev_jsonl: list[dict[str, Any]] = []
    hom_by_cell = {h["cell_id"]: h["cell_homology_ok"] for h in hom_rows}

    for r in all_results:
        c = r["cell"]
        s = r["state"]
        cid = s["candidate_id"]
        cid_cell = c["cell_id"]
        br = c["branch"]
        init_act = "ARM" if br in ("orig_H1", "ARM") else br
        rep = r["report"]
        sc = scored_by_cell[cid_cell]
        fork_k = int(s["fork_k"])
        delta_hold = (
            sc["post_fork_base_path_m_unrounded"] - hold_path_by_cid[cid]
            if cid in hold_path_by_cid
            else 0.0
        )

        def _s_rel(k_val: int | None, fk: int = fork_k) -> str:
            return "" if k_val is None else f"{(int(k_val) - fk) * 0.002:.3f}"

        ep_rows.append(
            {
                "order": int(c["order"]),
                "run_id": cid_cell,
                "case_key": cid,
                "route": "R35-A3",
                "condition": "T1_in",
                "branch": br,
                "policy": f"H1_{br}",
                "initial_action": init_act,
                "transport": "direct_ipc",
                "seed": f"p{s['phase']}_s{s['shift']}",
                "block": int(s["block"]),
                "origin_step": int(s["origin_step"]),
                "fork_tick": int(s["fork_tick"]),
                "fork_k": fork_k,
                "t_rem_s": f"{int(s['remaining_ticks']) * 0.01:.2f}",
                "effective_slot_b_xy": json.dumps(s["public_task"]["slot_b_xy"]),
                "cell_homology_ok": hom_by_cell.get(cid_cell, False),
                "final_phase": rep["final_phase"],
                "terminal_reason": rep["abort_reason"]
                or ("claimed_done" if rep["claimed_success"] else rep["final_phase"]),
                "wall_s": f"{float(r['wall_s']):.3f}",
                "safety_stop": sc["safety_stop"],
                "safety_stop_by_42": sc["safety_stop_by_42"],
                "prefix_coverage_ok": sc["prefix_coverage_ok"],
                "integrity_ok": sc["integrity_ok"],
                "event_clock_consistent": sc["event_clock_consistent"],
                "event_epoch_consistent": sc["event_epoch_consistent"],
                "event_cid_consistent": sc["event_cid_consistent"],
                "raw_stream_audit_status": sc["raw_stream_audit_status"],
                "deadline_compliance_ok": sc["deadline_compliance_ok"],
                "tick4198_walk_cmds": sc["tick4198_walk_cmds"],
                "tick4199_active_cmds": sc["tick4199_active_cmds"],
                "tick4200_active_cmds": sc["tick4200_active_cmds"],
                "walk_4198_first_rl_rel_step": sc["walk_4198_first_rl_rel_step"],
                "walk_4199_first_rl_rel_step": sc["walk_4199_first_rl_rel_step"],
                "walk_past_deadline_applied_count": sc["walk_past_deadline_applied_count"],
                "prior_arm_motion_continuation": sc["prior_arm_motion_continuation"],
                "at42_status": sc["at42_status"],
                "at42": "NA" if sc["at42"] is None else sc["at42"],
                "active_recovery_chain_complete_42": sc["active_recovery_chain_complete_42"],
                "active_recovery_chain_reason_42": sc["active_recovery_chain_reason_42"],
                "primary_phys_delivery_42": sc["primary_phys_delivery_42"],
                "claimed_success": sc["claimed_success"],
                "claim_tick": sc["claim_tick"],
                "claim_evidence_status": sc["claim_evidence_status"],
                "claim_time_credible": sc["claim_time_credible"],
                "false_claim_at_claim_time": sc["false_claim_at_claim_time"],
                "verified_claim42": sc["final_credible_delivery_42"],
                "final_credible_delivery_42": sc["final_credible_delivery_42"],
                "close_grip_k": "" if sc["close_grip_k"] is None else sc["close_grip_k"],
                "close_grip_s": _s_rel(sc["close_grip_k"]),
                "lift_free_z580_k": ""
                if sc["lift_free_z580_k"] is None
                else sc["lift_free_z580_k"],
                "lift_free_z580_s": _s_rel(sc["lift_free_z580_k"]),
                "open_grip_k": "" if sc["open_grip_k"] is None else sc["open_grip_k"],
                "open_grip_s": _s_rel(sc["open_grip_k"]),
                "release_free_k": "" if sc["release_free_k"] is None else sc["release_free_k"],
                "release_free_s": _s_rel(sc["release_free_k"]),
                "first_100step_stable_place_k": ""
                if sc["first_100step_stable_place_k"] is None
                else sc["first_100step_stable_place_k"],
                "first_100step_stable_place_s": _s_rel(sc["first_100step_stable_place_k"]),
                "exit_retract_k": "" if sc["exit_retract_k"] is None else sc["exit_retract_k"],
                "exit_retract_s": _s_rel(sc["exit_retract_k"]),
                "claim_abs_step": "" if sc["claim_abs_step"] is None else sc["claim_abs_step"],
                "claim_s": _s_rel(sc["claim_abs_step"]),
                "first_100step_low_speed_k": ""
                if sc["first_100step_low_speed_k"] is None
                else sc["first_100step_low_speed_k"],
                "first_100step_low_speed_s": _s_rel(sc["first_100step_low_speed_k"]),
                "at42_pad_contacts": ""
                if sc["at42_pad_contacts"] is None
                else sc["at42_pad_contacts"],
                "at42_obj_support": ""
                if sc["at42_obj_support"] is None
                else sc["at42_obj_support"],
                "at42_obj_z_m": "" if sc["at42_obj_z_m"] is None else f"{sc['at42_obj_z_m']:.4f}",
                "at42_xy_err_mm": ""
                if sc["at42_xy_err_mm"] is None
                else f"{sc['at42_xy_err_mm']:.3f}",
                "post_fork_floor_drop": sc["post_fork_floor_drop"],
                "post_fork_min_obj_z_m": ""
                if not np.isfinite(sc["post_fork_min_obj_z_m"])
                else f"{sc['post_fork_min_obj_z_m']:.4f}",
                "task_path_m": f"{sc['task_base_path_m_unrounded']:.6f}",
                "post_fork_path_m": f"{sc['post_fork_base_path_m_unrounded']:.6f}",
                "post_fork_path_minus_hold_m": f"{delta_hold:.6f}",
                "hold_obj_drift_3d_max_mm": ""
                if sc["hold_obj_drift_3d_max_mm"] is None
                else f"{sc['hold_obj_drift_3d_max_mm']:.3f}",
                "hold_ee_drift_3d_max_mm": ""
                if sc["hold_ee_drift_3d_max_mm"] is None
                else f"{sc['hold_ee_drift_3d_max_mm']:.3f}",
                "hold_ee_dz_world_final_mm": ""
                if sc["hold_ee_dz_world_final_mm"] is None
                else f"{sc['hold_ee_dz_world_final_mm']:.3f}",
                "v6_vs_v5_diff": sc.get("v6_vs_v5_diff", "NA"),
                "evidence_sha256": sc["evidence_sha256"],
            }
        )

        # Decision events with true decision_tick_phase & raw plant request_id/epoch (NOT final_phase!)
        trace = rep.get("trace") or []
        with (r["run_dir"] / "events.csv").open(encoding="utf-8", newline="") as f:
            pevs_by_tk: dict[int, list[dict[str, str]]] = {}
            for pe in csv.DictReader(f):
                pevs_by_tk.setdefault(int(pe["tick"]), []).append(pe)
        for d in rep.get("decisions", []):
            tk = int(d["tick"])
            if tk < int(s["fork_tick"]) and d["point"] != "D4_midwalk_switch":
                continue
            before = [x for x in trace if int(x[0]) < tk]
            dec_ph = str(before[-1][1]) if before else (str(trace[0][1]) if trace else "")
            enter_tk = int(before[-1][0]) if before else 0
            pe_match = None
            if d["point"] == "refusal":
                pe_match = next(
                    (p for p in pevs_by_tk.get(tk, []) if p["event"] == "release"), None
                )
            elif d["point"] == "D1_station_b" and d["choice"] == "arm_only":
                pe_match = next((p for p in pevs_by_tk.get(tk, []) if p["event"] == "submit"), None)
            elif d["point"] == "D2_pre_release" and d["choice"] == "inhand_polish":
                pe_match = next((p for p in pevs_by_tk.get(tk, []) if p["event"] == "submit"), None)
            ev_jsonl.append(
                {
                    "run_id": cid_cell,
                    "sim_step": int(pe_match["step"])
                    if pe_match
                    else (int(s["origin_step"]) + 5 * tk),
                    "tick": tk,
                    "event": str(d["point"]),
                    "request_id": int(pe_match["id"]) if pe_match else None,
                    "epoch": int(pe_match["epoch"]) if pe_match else None,
                    "phase": dec_ph,
                    "phase_enter_tick": enter_tk,
                    "reason": str(d["choice"]),
                    "evidence_id": sc["evidence_sha256"][:16],
                }
            )

    # Paired 2-state summary (rebuilt directly from ep_rows!)
    ep_by_key = {(e["case_key"], e["branch"]): e for e in ep_rows}
    paired_rows: list[dict[str, Any]] = []
    for s in approval["states"]:
        cid = s["candidate_id"]
        arm_e = ep_by_key.get((cid, "ARM"))
        base_e = ep_by_key.get((cid, "BASE"))
        orig_e = ep_by_key.get((cid, "orig_H1"))
        hold_e = ep_by_key.get((cid, "HOLD"))

        def _delta(
            field: str,
            ae: dict[str, Any] | None = arm_e,
            be: dict[str, Any] | None = base_e,
        ) -> str:
            if ae and be and ae[field] != "" and be[field] != "":
                return f"{float(be[field]) - float(ae[field]):.3f}"
            return ""

        paired_rows.append(
            {
                "candidate_id": cid,
                "block": int(s["block"]),
                "t_rem_s": f"{int(s['remaining_ticks']) * 0.01:.2f}",
                "orig_H1_phys42": "" if not orig_e else orig_e["primary_phys_delivery_42"],
                "orig_H1_cred42": "" if not orig_e else orig_e["final_credible_delivery_42"],
                "ARM_phys42": "" if not arm_e else arm_e["primary_phys_delivery_42"],
                "ARM_cred42": "" if not arm_e else arm_e["final_credible_delivery_42"],
                "BASE_phys42": "" if not base_e else base_e["primary_phys_delivery_42"],
                "BASE_cred42": "" if not base_e else base_e["final_credible_delivery_42"],
                "ARM_close_s": "" if not arm_e else arm_e["close_grip_s"],
                "BASE_close_s": "" if not base_e else base_e["close_grip_s"],
                "BASE_minus_ARM_close_s": _delta("close_grip_s"),
                "ARM_place100_s": "" if not arm_e else arm_e["first_100step_stable_place_s"],
                "BASE_place100_s": "" if not base_e else base_e["first_100step_stable_place_s"],
                "BASE_minus_ARM_place100_s": _delta("first_100step_stable_place_s"),
                "ARM_extra_path_vs_hold_m": ""
                if not arm_e
                else arm_e["post_fork_path_minus_hold_m"],
                "BASE_extra_path_vs_hold_m": ""
                if not base_e
                else base_e["post_fork_path_minus_hold_m"],
                "HOLD_obj_drift_mm": "" if not hold_e else hold_e["hold_obj_drift_3d_max_mm"],
                "HOLD_ee_drift_mm": "" if not hold_e else hold_e["hold_ee_drift_3d_max_mm"],
                "HOLD_ee_dz_final_mm": "" if not hold_e else hold_e["hold_ee_dz_world_final_mm"],
            }
        )

    ep_p = rep_dir / "episodes_a3.csv"
    pair_p = rep_dir / "paired_2state_summary.csv"
    hom_p = rep_dir / "homology_and_parity_a3.csv"
    ev_p = rep_dir / "events_a3.jsonl"
    md_p = rep_dir / "A3_REPORT.md"
    man_p = rep_dir / "a3_manifest.json"

    _write_csv_clean(ep_p, ep_rows, list(ep_rows[0].keys()) if ep_rows else ["order", "run_id"])
    _write_csv_clean(pair_p, paired_rows, list(paired_rows[0].keys()))
    _write_csv_clean(
        hom_p, hom_rows, list(hom_rows[0].keys()) if hom_rows else ["order", "cell_id"]
    )
    _write_lf_clean(
        ev_p,
        ("\n".join(json.dumps(x, sort_keys=True) for x in ev_jsonl) + "\n") if ev_jsonl else "",
    )

    arm_phys = sum(1 for p in paired_rows if p["ARM_phys42"] is True)
    arm_cred = sum(1 for p in paired_rows if p["ARM_cred42"] is True)
    base_phys = sum(1 for p in paired_rows if p["BASE_phys42"] is True)
    base_cred = sum(1 for p in paired_rows if p["BASE_cred42"] is True)

    tbl_lines = [
        "| Order | Run | `t_rem` | `phys42` | `cred42` | `close` | `lift` | `open` | `place100` | `exit_RET` | `claim` | `low100` | Final Phase | 42 s `(p, s, xy_mm)` |",
        "|---:|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|",
    ]
    for e in ep_rows:
        tbl_lines.append(
            f"| `{e['order']}` | `{e['run_id']}` | `{e['t_rem_s']}` | `{e['primary_phys_delivery_42']}` | "
            f"`{e['final_credible_delivery_42']}` | `{e['close_grip_s'] or '—'}` | `{e['lift_free_z580_s'] or '—'}` | "
            f"`{e['open_grip_s'] or '—'}` | `{e['first_100step_stable_place_s'] or '—'}` | `{e['exit_retract_s'] or '—'}` | "
            f"`{e['claim_s'] or '—'}` | `{e['first_100step_low_speed_s'] or '—'}` | `{e['final_phase']}` | "
            f"`({e['at42_pad_contacts']}, {e['at42_obj_support']}, {e['at42_xy_err_mm']})` |"
        )

    rep_md = f"""# SYS0-R35-A3 Critical-Budget (~11.7 s) Counterfactual Closeout Report

**Grant ID**: `{EXPECTED_GRANT_ID}` · **Approval SHA-256**: `{app_sha}`  
**Execution SHA**: `{git_info["head_sha"]}` · **Origin Main SHA**: `{git_info["origin_main_sha"]}`  
**Executed**: `{len(ep_rows)}/8` · **Reruns**: **`0`** · **Safety Stops**: `{sum(1 for e in ep_rows if e["safety_stop"])}` · **Stop Reason**: `{stop_reason}`  
**Homology (`[0, fork_k)` + 52d/12d + 11 blocks)**: `{all_hom_ok}` · **Natural Parity (`orig_H1 == ARM`, 2/2)**: `{all_parity_ok}`

---

## 1. Primary Endpoint (42 s Physical Delivery) & Credible Claim Summary (2 In-Domain `T1_in` States)

- **ARM (natural H1 choice)**: **`{arm_phys}/2`** 42 s physical delivery · **`{arm_cred}/2`** credible claim by 42 s
- **BASE (forced single intervention)**: **`{base_phys}/2`** 42 s physical delivery · **`{base_cred}/2`** credible claim by 42 s
- *Scope caveat*: Only 2 strong-disturbance (`-0.186 N·s`) in-domain `T1_in` states (`T1S2_03` at `11.72 s`, `T1S2_05` at `11.78 s`, 6 distinct state-action pairs; `orig_H1` and `ARM` are natural duplicates). No out-of-domain or `< 10.8 s` states; does not estimate universal success or premature-refusal rates.

---

## 2. All 8 Cold-Start Cells (Strict Execution Order)

{chr(10).join(tbl_lines)}

---

## 3. Ledgers & Verification

- Ledgers: [`episodes_a3.csv`](episodes_a3.csv), [`paired_2state_summary.csv`](paired_2state_summary.csv), [`homology_and_parity_a3.csv`](homology_and_parity_a3.csv), [`events_a3.jsonl`](events_a3.jsonl), [`a3_manifest.json`](a3_manifest.json).
- First Failure / Stop Detail: `{json.dumps(first_failure) if first_failure else "none"}`.
- Pure-stdlib verification: `python3 -I -B research/r35a/a3/verify_a3.py --require-results`.
"""
    _write_lf_clean(md_p, rep_md)

    lm_p = A3_DIR / "a3_lock_manifest.json"
    manifest = {
        "schema_version": "r35a_a3_manifest_v1",
        "grant_id": EXPECTED_GRANT_ID,
        "campaign_tag": campaign_tag,
        "base_sha": EXPECTED_BASE_SHA,
        "execution_sha": git_info["head_sha"],
        "origin_main_sha": git_info["origin_main_sha"],
        "approval_sha256": app_sha,
        "a3_lock_manifest_sha256": sha256_file(lm_p) if lm_p.is_file() else "",
        "binary_sha256": live_bin_sha,
        "frozen_assets_sha256": live_assets,
        "allocated_cells": 8,
        "executed_cells": len(ep_rows),
        "missing_cells": 8 - len(ep_rows),
        "reruns": 0,
        "additional_screens": 0,
        "safety_stops": sum(1 for e in ep_rows if e["safety_stop"]),
        "stop_reason": stop_reason,
        "first_failure": first_failure,
        "all_homology_ok": all_hom_ok,
        "all_parity_ok": all_parity_ok,
        "arm_phys42": arm_phys,
        "arm_cred42": arm_cred,
        "base_phys42": base_phys,
        "base_cred42": base_cred,
        "files_sha256": {
            "episodes_a3.csv": sha256_file(ep_p),
            "paired_2state_summary.csv": sha256_file(pair_p),
            "homology_and_parity_a3.csv": sha256_file(hom_p),
            "events_a3.jsonl": sha256_file(ev_p),
            "A3_REPORT.md": sha256_file(md_p),
        },
    }
    _write_lf_clean(man_p, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(
        f"[R35-A3] COMPLETE: executed={len(ep_rows)}/8 stop={stop_reason} "
        f"hom={all_hom_ok} parity={all_parity_ok} "
        f"ARM(phys={arm_phys}/2 cred={arm_cred}/2) BASE(phys={base_phys}/2 cred={base_cred}/2)"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SYS0-R35-A3 8-Cell Counterfactual Closeout Runner"
    )
    parser.add_argument("--campaign", required=True, help="Unique campaign tag (e.g. v1_20261226)")
    args = parser.parse_args()
    run_a3_campaign(args.campaign)


if __name__ == "__main__":
    main()
