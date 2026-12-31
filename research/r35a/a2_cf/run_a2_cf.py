"""Hardened Sequential 25-Cell Counterfactual Runner for R35-A2-CF (Self-Held Lock, Live Asset Hashing, Zero Reruns).

Strict compliance with `docs/plans/R35A_COUNTERFACTUAL.md` and `reports/audit_r35/A2_CF_MATRIX.json`:
  - Self-held exclusive lock on `$HOME/.cache/rua/r35-physics.lock` held continuously by this
    runner process across all 25 child runs until all children exit (or verifies an explicitly
    inherited lock fd via `RUA_PHYSICS_LOCK_FD` matching inode/dev — NEVER merely probes busy!).
  - Live on-disk SHA-256 verification of `testbed35a_a2` (`c5a5650126cb86e8...`) AND all 10 frozen
    runtime/protocol/scene assets on disk (never trusting manifest strings alone!).
  - Strict matrix & source reconstruction guard (validates `a2_cf_matrix.json` SHA `6d3dd17d...`
    and independently rebuilds all 7 states / 25 cells from `a2_candidates.json` + `a2_prefix_screen.csv`
    + `a2_admitted_states.json`, forbidding out-of-domain ARM, reordering, duplicates, or tampering!).
  - Exact plant env vars per cell:
      ASYNC_REALTIME=0, R35A_PREFIX_SCREEN_STOP=0, R35A_FREEZE_TASK_TICK=4200,
      R35A_EXTRA_CYCLES=280, R35A_CHECKPOINT_TICK=<fork_tick>,
      R35A_EXTEND_HOLD=1 ONLY when branch == "HOLD" (0 for orig_H1, ARM, BASE).
  - Writes `intent.json` + unique non-existing `run_dir` before each cell; ZERO reruns.
  - Verifies strict intra-state homology (`[0, fork_k)` cols `0..62` `<f8`, all 11 plant checkpoint
    blocks with ZERO exceptions, immutable FSM snapshot, plus exact match vs v3's back-derived
    pre-command plant checkpoint!) and 7 parity pairs (`in_domain`: `orig_H1` vs `ARM` full horizon;
    `out_of_domain`: `orig_H1` vs `HOLD` common 120 steps).
  - Scores every episode anonymously with untouched v2, untouched v3, and causal v4 side-by-side,
    and seals `reports/r35a/a2_cf/` (strict LF, zero private host paths!).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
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
CF_REP_DIR = REPO_ROOT / "reports/r35a/a2_cf"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
PHYSICS_LOCK_PATH = Path.home() / ".cache/rua/r35-physics.lock"
SCENE_TWO_STATION = REPO_ROOT / "research/r34/scenes/scene_two_station.xml"

for _p in (R35A_DIR, R35A_DIR / "testbed", A2_DIR, A2_CF_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from build35a import verify_readonly_r34_assets  # noqa: E402
from build_a2_homologous_evidence import (  # noqa: E402
    EXPECTED_MATRIX_SHA256,
    reconstruct_and_validate_matrix,
)
from common35a import (  # noqa: E402
    CMD_STRUCT,
    FEED_STRUCT,
    TASK,
    URDF,
    compute_plant_checkpoint_digests,
    ensure_isolated_cache_template,
)
from policy_a2_cf import A2CounterfactualController  # noqa: E402
from scoring_a2_cf import extract_anonymous_physics_v4, score_a2_cf_episode_v4  # noqa: E402


class A2CFLaunchError(RuntimeError):
    """Raised when any mandatory R35-A2-CF pre-launch or runtime invariant fails."""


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


@contextmanager
def hold_exclusive_physics_lock(
    lock_path: Path = PHYSICS_LOCK_PATH,
    *,
    inherited_fd_env: str = "RUA_PHYSICS_LOCK_FD",
) -> Iterator[dict[str, Any]]:
    """Acquire & hold exclusive flock in THIS process (or verify an explicitly inherited open lock fd).

    NEVER merely probes lock-busy! Keeps the fd open and exclusively locked until exit.
    """
    if fcntl is None:
        raise A2CFLaunchError(
            "POSIX fcntl.flock is required for physics execution (Linux/WSL only)."
        )

    lock_path.parent.mkdir(parents=True, exist_ok=True)
    inherited_str = os.environ.get(inherited_fd_env)
    if inherited_str is not None and inherited_str.strip() != "":
        try:
            fd = int(inherited_str)
        except ValueError as exc:
            raise A2CFLaunchError(f"Invalid {inherited_fd_env}={inherited_str!r}") from exc
        if not lock_path.exists():
            raise A2CFLaunchError(
                f"Lock path {lock_path} missing while {inherited_fd_env}={fd} set."
            )
        st_fd = os.fstat(fd)
        st_path = os.stat(lock_path)
        if (st_fd.st_dev, st_fd.st_ino) != (st_path.st_dev, st_path.st_ino):
            raise A2CFLaunchError(
                f"Inherited fd {fd} does not refer to {lock_path} (inode/dev mismatch)!"
            )
        # Verify caller truly holds LOCK_EX by probing via a fresh independent open file description
        probe_fd = os.open(str(lock_path), os.O_RDWR)
        try:
            try:
                fcntl.flock(probe_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass  # Confirmed: inherited fd (or same-file lock holder) holds LOCK_EX!
            else:
                fcntl.flock(probe_fd, fcntl.LOCK_UN)
                raise A2CFLaunchError(
                    f"Inherited fd {fd} refers to {lock_path} but LOCK_EX is NOT actually held!"
                )
        finally:
            os.close(probe_fd)
        yield {"mode": "verified_inherited_fd", "fd": fd, "inode": st_fd.st_ino, "pid": os.getpid()}
        return

    # Acquire & hold LOCK_EX directly in THIS process until all children exit!
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o644)
    locked = False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
        except BlockingIOError as exc:
            raise A2CFLaunchError(
                f"Shared physics lock {lock_path} is currently busy (held by another experiment). "
                "Do not override; retry once the active experiment completes."
            ) from exc
        # Record holder PID for observability (fd stays open & locked across entire yield!)
        os.ftruncate(fd, 0)
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, f"pid={os.getpid()} route=R35-A2-CF\n".encode())
        st_fd = os.fstat(fd)
        yield {"mode": "self_held_flock_ex", "fd": fd, "inode": st_fd.st_ino, "pid": os.getpid()}
    finally:
        try:
            if locked:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def verify_live_binary_and_assets(
    *,
    lock_manifest: dict[str, Any],
    binary_path: Path,
    wbc_ws: Path,
) -> dict[str, Any]:
    """Hash actual on-disk testbed35a_a2 binary AND all 10 frozen assets live before running physics."""
    if not binary_path.is_file():
        raise A2CFLaunchError(f"Missing dedicated A2 binary: {binary_path}")
    actual_bin_sha = sha256_file(binary_path)
    if actual_bin_sha != lock_manifest["binary_sha256"]:
        raise A2CFLaunchError(
            f"Live binary SHA mismatch: {actual_bin_sha} != {lock_manifest['binary_sha256']}"
        )
    if os.environ.get("R35A_DISABLE_SAFETY") == "1":
        raise A2CFLaunchError("Safety protection cannot be disabled.")

    live_ext = verify_readonly_r34_assets(wbc_ws)
    live_sanitized = {_sanitize_asset_key(k): v for k, v in sorted(live_ext.items())}
    expected_assets = lock_manifest["frozen_assets_sha256"]
    if live_sanitized != expected_assets:
        raise A2CFLaunchError(
            f"Live frozen asset SHA mismatch!\nExpected: {expected_assets}\nActual: {live_sanitized}"
        )
    return {"binary_sha256": actual_bin_sha, "frozen_assets_sha256": live_sanitized}


def check_a2_cf_launch_guards(
    *,
    repo_root: Path = REPO_ROOT,
    campaign_dir: Path,
    reports_dir: Path = CF_REP_DIR,
    lock_manifest_path: Path | None = None,
    binary_path: Path | None = None,
    wbc_ws: Path | None = None,
    require_clean_git: bool = True,
    verify_live_assets: bool = True,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Enforce all A2-CF pre-launch guards (lock manifest, matrix reconstruction, clean git, fresh dirs, live binary/assets)."""
    # 1. Reconstruct and validate frozen 25-cell matrix against source artifacts
    try:
        matrix = reconstruct_and_validate_matrix(repo_root)
    except Exception as exc:
        raise A2CFLaunchError(f"Matrix validation failed: {exc}") from exc

    # 2. Verify A2-CF lock manifest
    lm_p = (
        lock_manifest_path
        if lock_manifest_path is not None
        else (repo_root / "research/r35a/a2_cf/a2_cf_lock_manifest.json")
    )
    if not lm_p.is_file():
        raise A2CFLaunchError(f"Missing A2-CF lock manifest: {lm_p}")
    lm = json.loads(lm_p.read_text(encoding="utf-8"))
    if lm.get("matrix_sha256") != EXPECTED_MATRIX_SHA256:
        raise A2CFLaunchError("A2-CF lock manifest matrix_sha256 mismatch")
    for rel, expected in lm["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise A2CFLaunchError(f"Missing locked A2-CF file: {rel}")
        actual = sha256_file(fp)
        if actual != expected:
            raise A2CFLaunchError(
                f"Locked A2-CF file SHA mismatch on {rel}: {actual} != {expected}"
            )

    # 3. Clean git working tree
    if require_clean_git:
        st = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=repo_root, text=True
        ).strip()
        if st:
            raise A2CFLaunchError(f"Dirty git working tree refuses A2-CF physics launch:\n{st}")

    # 4. Brand-new non-existing output dir & unsealed results CSV
    if campaign_dir.exists():
        raise A2CFLaunchError(
            f"Output campaign directory already exists (no reuse): {campaign_dir}"
        )
    if (reports_dir / "episodes_a2_cf.csv").exists():
        raise A2CFLaunchError(
            f"Sealed A2-CF results already exist (refusing overwrite): {reports_dir / 'episodes_a2_cf.csv'}"
        )

    # 5. Live on-disk binary & 10 frozen assets check
    if verify_live_assets:
        bpath = binary_path if binary_path is not None else (OUT_ROOT / "build_a2/testbed35a_a2")
        ws = (
            wbc_ws
            if wbc_ws is not None
            else Path(
                os.environ.get("RUA_WBC_WS", str(Path.home() / "projects/wbc_mujoco_minimal"))
            )
        )
        verify_live_binary_and_assets(lock_manifest=lm, binary_path=bpath, wbc_ws=ws)

    return lm, matrix


def _run_single_cf_cell(
    cell: dict[str, Any],
    cand_spec: dict[str, Any],
    *,
    run_dir: Path,
    binary_path: Path,
    cache_template: Path,
    campaign_tag: str,
) -> dict[str, Any]:
    """Execute one strictly isolated cold-start A2-CF cell. Writes intent.json BEFORE spawning plant."""
    if run_dir.exists():
        raise FileExistsError(f"Refusing to reuse/overwrite existing run_dir: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)

    branch = str(cell["branch"])
    extend_hold = branch == "HOLD"
    fork_tick = int(cell["fork_tick"])

    # Record immutable intent BEFORE touching plant!
    intent = {
        "schema_version": "r35a_a2_cf_intent_v1",
        "campaign_tag": campaign_tag,
        "cell": cell,
        "env_flags": {
            "ASYNC_REALTIME": "0",
            "R35A_PREFIX_SCREEN_STOP": "0",
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_EXTRA_CYCLES": "280",
            "R35A_EXTEND_HOLD": "1" if extend_hold else "0",
            "R35A_CHECKPOINT_TICK": str(fork_tick),
        },
        "launched_utc_epoch_s": time.time(),
    }
    (run_dir / "intent.json").write_bytes((json.dumps(intent, indent=2) + "\n").encode("utf-8"))

    cache_dir = run_dir / "cache"
    shutil.copytree(cache_template, cache_dir)
    dist_file = run_dir / "disturbances.txt"
    dist_file.write_bytes(("\n".join(cand_spec["disturbances"]) + "\n").encode("utf-8"))

    # Token bound uniquely to candidate_id so pre-fork packets/tokens match identically across branches!
    token = int(hashlib.sha256(f"A2S_{cell['candidate_id']}".encode()).hexdigest()[:7], 16)
    ctrl_cfg = {
        "arm": "H1",
        "branch": branch,
        "layout": "parallel_two_station",
        "station_b_yaw": 0.0,
        "duration_ticks": int(cand_spec["duration_ticks"]),
        "freeze_task_tick": 4200,
        **cand_spec["public_task"],
    }
    ctrl = A2CounterfactualController(ctrl_cfg, token)

    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = dict(os.environ)
    env.update(
        {
            "R35A_ISLAND": "1",
            "CHANNEL": str(sock_cpp.fileno()),
            "TOKEN": str(token),
            "OCS2_CODEGEN_DIR": str(cache_dir),
            "ASYNC_REALTIME": "0",
            "R35A_PREFIX_SCREEN_STOP": "0",
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_EXTRA_CYCLES": "280",
            "R35A_EXTEND_HOLD": "1" if extend_hold else "0",
            "R35A_CHECKPOINT_TICK": str(fork_tick),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
        }
    )
    cmd = [
        str(binary_path),
        str(SCENE_TWO_STATION),
        str(TASK),
        str(cache_dir),
        str(URDF),
        str(int(cell["phase"])),
        str(int(cell["shift"])),
        str(int(cand_spec["duration_ticks"])),
        str(dist_file),
        str(float(cand_spec["init_grip"])),
    ]

    t0 = time.monotonic()
    with (run_dir / "plant.log").open("wb") as logf:
        proc = subprocess.Popen(
            cmd,
            cwd=run_dir,
            env=env,
            pass_fds=[sock_cpp.fileno()],
            stdout=logf,
            stderr=subprocess.STDOUT,
        )
        sock_cpp.close()
        sock_py.settimeout(120.0)
        try:
            while True:
                raw = sock_py.recv(FEED_STRUCT.size)
                if not raw:
                    break
                row = FEED_STRUCT.unpack(raw)
                if row[29] > 0.5:
                    ctrl.on_safety_stop(row)
                    break
                pkt = ctrl.step(row)
                sock_py.sendall(CMD_STRUCT.pack(*pkt))
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            sock_py.close()
        rc = proc.wait(timeout=30.0)
    wall_s = time.monotonic() - t0

    # Save immutable FSM snapshot bytes & verify reload SHA immediately!
    if ctrl.fork_snapshot_bytes is not None:
        snap_p = run_dir / "fork_checkpoint_agent_immutable.json"
        snap_p.write_bytes(ctrl.fork_snapshot_bytes)
        assert sha256_file(snap_p) == ctrl.fork_snapshot_sha256

    plant_ckpt = compute_plant_checkpoint_digests(run_dir)
    if plant_ckpt is not None:
        (run_dir / "fork_checkpoint_plant_digests.json").write_bytes(
            (json.dumps(plant_ckpt, indent=2) + "\n").encode("utf-8")
        )

    rep = ctrl.summary()
    rep["cell_id"] = cell["cell_id"]
    rep["candidate_id"] = cell["candidate_id"]
    rep["plant_rc"] = rc
    rep["wall_s"] = round(wall_s, 3)
    rep["plant_all_blocks_sha256"] = None if plant_ckpt is None else plant_ckpt["all_blocks_sha256"]
    (run_dir / "agent_report.json").write_bytes((json.dumps(rep, indent=2) + "\n").encode("utf-8"))

    if rc != 0:
        raise A2CFLaunchError(
            f"testbed35a_a2 exited with rc={rc} on {cell['cell_id']} (see {run_dir / 'plant.log'})"
        )

    return {
        "cell": cell,
        "run_dir": run_dir,
        "report": rep,
        "plant_ckpt": plant_ckpt,
        "wall_s": round(wall_s, 3),
        "plant_rc": rc,
    }


def _first_array_diff(a: np.ndarray, b: np.ndarray) -> tuple[int | None, int | None, float]:
    n = min(len(a), len(b))
    diff = np.abs(a[:n] - b[:n])
    max_d = float(diff.max()) if n > 0 else 0.0
    if max_d == 0.0 and len(a) == len(b):
        return None, None, 0.0
    nz = np.argwhere(diff > 0.0)
    if len(nz) > 0:
        r0, c0 = int(nz[0, 0]), int(nz[0, 1])
        return r0, c0, max_d
    return n, 0, max_d


def _check_homology_and_parity_for_state(
    cid: str,
    state_results: list[dict[str, Any]],
    prelaunch_state_audit: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool]:
    """Verify strict intra-state homology (zero exceptions!), v3 pre-cmd alignment, and parity pair."""
    fork_k = int(prelaunch_state_audit["fork_k"])
    v3_prefix_sha = str(prelaunch_state_audit["v3_prefix_sha256"])
    v3_fsm_sha = str(prelaunch_state_audit["v3_fsm_snapshot_sha256"])
    v3_pre_cmd_plant_sha = str(
        prelaunch_state_audit["plant_checkpoint_audit"]["pre_cmd_derived_all_blocks_sha256"]
    )
    v3_pre_cmd_blocks = prelaunch_state_audit["plant_checkpoint_audit"][
        "pre_cmd_derived_block_sha256"
    ]

    by_branch = {r["cell"]["branch"]: r for r in state_results}
    orig = by_branch["orig_H1"]
    orig_st = np.fromfile(orig["run_dir"] / "states.bin", dtype="<f8").reshape(-1, 64)
    orig_pre = orig_st[(orig_st[:, 0] >= 0) & (orig_st[:, 0] < fork_k), :63]
    orig_pre_sha = sha256_bytes(np.ascontiguousarray(orig_pre, dtype="<f8").tobytes())
    orig_fsm_sha = str(orig["report"].get("fork_snapshot_sha256") or "")
    orig_plant_ckpt = orig["plant_ckpt"]
    orig_plant_sha = "" if orig_plant_ckpt is None else str(orig_plant_ckpt["all_blocks_sha256"])

    rows: list[dict[str, Any]] = []
    state_homology_ok = True

    for r in state_results:
        cell = r["cell"]
        br = cell["branch"]
        st = np.fromfile(r["run_dir"] / "states.bin", dtype="<f8").reshape(-1, 64)
        pre = st[(st[:, 0] >= 0) & (st[:, 0] < fork_k), :63]
        pre_sha = sha256_bytes(np.ascontiguousarray(pre, dtype="<f8").tobytes())
        fsm_sha = str(r["report"].get("fork_snapshot_sha256") or "")
        pckpt = r["plant_ckpt"]
        plant_sha = "" if pckpt is None else str(pckpt["all_blocks_sha256"])

        d_row, d_col, d_max = _first_array_diff(orig_pre, pre)
        intra_prefix_ok = pre_sha == orig_pre_sha and d_row is None
        intra_fsm_ok = fsm_sha == orig_fsm_sha and len(fsm_sha) == 64
        intra_plant_ok = (
            pckpt is not None
            and orig_plant_ckpt is not None
            and plant_sha == orig_plant_sha
            and pckpt["block_sha256"] == orig_plant_ckpt["block_sha256"]
        )
        v3_prefix_ok = pre_sha == v3_prefix_sha
        v3_fsm_ok = fsm_sha == v3_fsm_sha
        v3_plant_pre_cmd_ok = (
            pckpt is not None
            and plant_sha == v3_pre_cmd_plant_sha
            and pckpt["block_sha256"] == v3_pre_cmd_blocks
        )
        mismatched_blocks = (
            []
            if pckpt is None
            else [k for k, v in v3_pre_cmd_blocks.items() if pckpt["block_sha256"].get(k) != v]
        )

        # Natural parity check on orig_H1 vs its parity_partner (ARM full horizon on in_domain; HOLD 120 steps on out_of_domain)
        parity_partner = cell.get("parity_partner")
        parity_horizon_steps: int | None = None
        parity_exact: bool | None = None
        parity_first_diff_step: int | None = None
        parity_first_diff_col: int | None = None
        parity_max_abs_diff: float | None = None

        if parity_partner:
            p_branch = parity_partner.rsplit("_", 1)[-1]
            partner_r = by_branch[p_branch]
            pst = np.fromfile(partner_r["run_dir"] / "states.bin", dtype="<f8").reshape(-1, 64)
            if p_branch == "HOLD":
                # Common 120-step short HOLD window [0, fork_k + 120)
                common_n = min(len(st), len(pst), fork_k + 120)
            else:
                # Full common horizon on in_domain (orig_H1 vs ARM)
                common_n = min(len(st), len(pst))
            parity_horizon_steps = int(common_n)
            pdr, pdc, pdmax = _first_array_diff(st[:common_n, :63], pst[:common_n, :63])
            parity_exact = bool(pdr is None and (p_branch == "HOLD" or len(st) == len(pst)))
            parity_first_diff_step = pdr
            parity_first_diff_col = pdc
            parity_max_abs_diff = pdmax

        row_ok = bool(
            intra_prefix_ok
            and intra_fsm_ok
            and intra_plant_ok
            and v3_prefix_ok
            and v3_fsm_ok
            and v3_plant_pre_cmd_ok
        )
        if not row_ok:
            state_homology_ok = False

        rows.append(
            {
                "cell_id": cell["cell_id"],
                "candidate_id": cid,
                "stratum": cell["stratum"],
                "branch": br,
                "fork_tick": cell["fork_tick"],
                "fork_k": fork_k,
                "prefix_sha256": pre_sha,
                "fsm_snapshot_sha256": fsm_sha,
                "plant_all_blocks_sha256": plant_sha,
                "intra_prefix_exact": intra_prefix_ok,
                "intra_fsm_exact": intra_fsm_ok,
                "intra_plant_11blocks_exact": intra_plant_ok,
                "v3_prefix_exact": v3_prefix_ok,
                "v3_fsm_exact": v3_fsm_ok,
                "v3_pre_cmd_plant_11blocks_exact": v3_plant_pre_cmd_ok,
                "v3_mismatched_blocks": ";".join(mismatched_blocks),
                "prefix_first_diff_step": "" if d_row is None else d_row,
                "prefix_first_diff_col": "" if d_col is None else d_col,
                "prefix_max_abs_diff": repr(d_max),
                "parity_partner": parity_partner or "",
                "parity_horizon_steps": ""
                if parity_horizon_steps is None
                else parity_horizon_steps,
                "parity_exact": "" if parity_exact is None else parity_exact,
                "parity_first_diff_step": ""
                if parity_first_diff_step is None
                else parity_first_diff_step,
                "parity_first_diff_col": ""
                if parity_first_diff_col is None
                else parity_first_diff_col,
                "parity_max_abs_diff": ""
                if parity_max_abs_diff is None
                else repr(parity_max_abs_diff),
            }
        )

    return rows, state_homology_ok


def run_a2_cf_campaign(campaign_tag: str) -> None:
    campaign_dir = OUT_ROOT / f"a2_cf_{campaign_tag}"
    binary_path = OUT_ROOT / "build_a2/testbed35a_a2"
    wbc_ws = Path(os.environ.get("RUA_WBC_WS", str(Path.home() / "projects/wbc_mujoco_minimal")))

    # Acquire & hold exclusive shared physics lock IN THIS PROCESS until ALL 25 children exit!
    with hold_exclusive_physics_lock(PHYSICS_LOCK_PATH) as lock_info:
        lm, matrix = check_a2_cf_launch_guards(
            repo_root=REPO_ROOT,
            campaign_dir=campaign_dir,
            reports_dir=CF_REP_DIR,
            binary_path=binary_path,
            wbc_ws=wbc_ws,
            require_clean_git=True,
            verify_live_assets=True,
        )
        cache_tpl = ensure_isolated_cache_template()
        if cache_tpl is None:
            raise A2CFLaunchError(
                "Missing OCS2 cache template (ensure_isolated_cache_template returned None)."
            )

        prelaunch_audit = json.loads(
            (CF_REP_DIR / "prelaunch_homologous_audit.json").read_text(encoding="utf-8")
        )
        prelaunch_by_cid = {s["candidate_id"]: s for s in prelaunch_audit["admitted_states_audit"]}
        cand_by_id = {
            c["candidate_id"]: c
            for c in json.loads((R35A_DIR / "a2_candidates.json").read_text(encoding="utf-8"))[
                "candidates"
            ]
        }

        campaign_dir.mkdir(parents=True, exist_ok=False)
        runs_dir = campaign_dir / "runs"
        runs_dir.mkdir(parents=True, exist_ok=False)

        cells: list[dict[str, Any]] = matrix["cells"]
        assert len(cells) == 25

        all_results: list[dict[str, Any]] = []
        results_by_cid: dict[str, list[dict[str, Any]]] = {}

        for cell in cells:
            cid = cell["candidate_id"]
            cell_id = cell["cell_id"]
            print(
                f"[A2-CF] Running {cell['index']:2d}/25 {cell_id} "
                f"(stratum={cell['stratum']}, branch={cell['branch']}, init={cell['initial_action']}, "
                f"fork_tick={cell['fork_tick']})...",
                flush=True,
            )
            res = _run_single_cf_cell(
                cell,
                cand_by_id[cid],
                run_dir=runs_dir / cell_id,
                binary_path=binary_path,
                cache_template=cache_tpl,
                campaign_tag=campaign_tag,
            )
            all_results.append(res)
            results_by_cid.setdefault(cid, []).append(res)
            rep = res["report"]
            print(
                f"   -> done wall={res['wall_s']}s final={rep['final_phase']} "
                f"claim={rep['claimed_success']}@{rep['done_tick']} stop={rep['safety_stopped']} "
                f"walk2={rep['secondary_base_reposition']} ckpt={str(rep['plant_all_blocks_sha256'])[:12]}",
                flush=True,
            )

        # ---- Anonymous-First Scoring (v2 + v3 + v4), Homology & Parity Audits, Export ----
        homology_rows: list[dict[str, Any]] = []
        state_homology_map: dict[str, bool] = {}
        for cid in ("A2C_01", "A2C_03", "A2C_04", "A2C_07", "A2C_13", "A2C_21", "A2C_22"):
            hrows, hok = _check_homology_and_parity_for_state(
                cid, results_by_cid[cid], prelaunch_by_cid[cid]
            )
            homology_rows.extend(hrows)
            state_homology_map[cid] = hok

        # Score anonymously first (extract_anonymous_physics_v4 takes ONLY run_dir!), then attach cell metadata
        anon_phys_by_cell = {
            r["cell"]["cell_id"]: extract_anonymous_physics_v4(r["run_dir"]) for r in all_results
        }
        ep_rows: list[dict[str, Any]] = []
        event_jsonl_lines: list[str] = []

        # Precompute HOLD post-fork path per state for exact delta vs HOLD
        scored_by_cell: dict[str, dict[str, Any]] = {}
        for r in all_results:
            cell = r["cell"]
            cid_cell = cell["cell_id"]
            sc = score_a2_cf_episode_v4(
                anon_phys_by_cell[cid_cell],
                target_slot_xy=cell["effective_slot_b_xy"],
                report=r["report"],
                fork_tick=int(cell["fork_tick"]),
                branch=cell["branch"],
                initial_action=cell["initial_action"],
                phase=int(cell["phase"]),
                shift=int(cell["shift"]),
                include_v2_v3=True,
            )
            scored_by_cell[cid_cell] = sc

        hold_path_by_cid = {
            cid: scored_by_cell[f"A2CF_{cid.split('_')[1]}_HOLD"]["post_fork_base_path_m_unrounded"]
            for cid in ("A2C_01", "A2C_03", "A2C_04", "A2C_07", "A2C_13", "A2C_21", "A2C_22")
        }

        for r in all_results:
            cell = r["cell"]
            cid = cell["candidate_id"]
            cid_cell = cell["cell_id"]
            rep = r["report"]
            sc = scored_by_cell[cid_cell]
            delta_vs_hold = sc["post_fork_base_path_m_unrounded"] - hold_path_by_cid[cid]

            ep_rows.append(
                {
                    "index": cell["index"],
                    "run_id": cid_cell,
                    "case_key": cid,
                    "route": "R35-A2-CF",
                    "condition": cell["stratum"],
                    "branch": cell["branch"],
                    "policy": f"H1_{cell['branch']}",
                    "initial_action": cell["initial_action"],
                    "decision_mode": cell["decision_mode"],
                    "parity_partner": cell["parity_partner"] or "",
                    "transport": "direct_ipc",
                    "seed": f"p{cell['phase']}_s{cell['shift']}",
                    "origin_step": sc["origin_step"],
                    "fork_tick": sc["fork_tick"],
                    "fork_k": sc["fork_k"],
                    "t_rem_s": repr((4200 - int(cell["fork_tick"])) * 0.01),
                    "effective_slot_b_xy": json.dumps(cell["effective_slot_b_xy"]),
                    "state_homology_ok": state_homology_map[cid],
                    "final_phase": rep["final_phase"],
                    "terminal_reason": rep["abort_reason"]
                    or ("claimed_done" if rep["claimed_success"] else rep["final_phase"]),
                    "safety_stop": sc["safety_stop"],
                    "safety_stop_by_42": sc["safety_stop_by_42"],
                    "integrity_ok": sc["integrity_ok"],
                    "event_clock_consistent": sc["event_clock_consistent"],
                    "deadline_compliance_ok": sc["deadline_compliance_ok"],
                    "tick4199_active_cmds": sc["tick4199_active_cmds"],
                    "tick4199_walk_cmds": sc["tick4199_walk_cmds"],
                    "walk_4199_first_rl_rel_step": sc["walk_4199_first_rl_rel_step"],
                    "tick4200_active_cmds": sc["tick4200_active_cmds"],
                    "post_deadline_blocked_count": sc["post_deadline_blocked_count"],
                    "prior_arm_motion_continuation": sc["prior_arm_motion_continuation"],
                    "active_recovery_required": sc["active_recovery_required"],
                    "active_recovery_chain_complete_42": sc["active_recovery_chain_complete_42"],
                    "active_recovery_chain_reason_42": sc["active_recovery_chain_reason_42"],
                    "at42_status": sc["at42_status"],
                    "at42": "NA" if sc["at42"] is None else sc["at42"],
                    "at42_raw_phys": "NA" if sc["at42_raw_phys"] is None else sc["at42_raw_phys"],
                    "claimed_success": sc["claimed_success"],
                    "claim_tick": sc["claim_tick"],
                    "claim_win_status": sc["claim_win_status"],
                    "claim_evidence_status": sc["claim_evidence_status"],
                    "claim_time_credible": sc["claim_time_credible"],
                    "false_claim_at_claim_time": sc["false_claim_at_claim_time"],
                    "final_credible_delivery_42": sc["final_credible_delivery_42"],
                    "v2_at42": "NA" if sc["v2_at42"] is None else sc["v2_at42"],
                    "v2_verified_claim42": sc["v2_verified_claim42"],
                    "v3_at42": "NA" if sc["v3_at42"] is None else sc["v3_at42"],
                    "v3_full_acceptance_42": sc["v3_full_acceptance_42"],
                    "v3_false_claim": sc["v3_false_claim"],
                    "v4_vs_v2_diff": sc["v4_vs_v2_diff"],
                    "v4_vs_v3_diff": sc["v4_vs_v3_diff"],
                    "first_qual_phys_abs_step": ""
                    if sc["first_qual_phys_abs_step"] is None
                    else sc["first_qual_phys_abs_step"],
                    "first_qual_phys_s_since_fork": ""
                    if sc["first_qual_phys_s_since_fork"] is None
                    else sc["first_qual_phys_s_since_fork"],
                    "retract_done_abs_step": ""
                    if sc["retract_done_abs_step"] is None
                    else sc["retract_done_abs_step"],
                    "retract_done_s_since_fork": ""
                    if sc["retract_done_s_since_fork"] is None
                    else sc["retract_done_s_since_fork"],
                    "claim_abs_step": "" if sc["claim_abs_step"] is None else sc["claim_abs_step"],
                    "claim_s_since_fork": ""
                    if sc["claim_s_since_fork"] is None
                    else sc["claim_s_since_fork"],
                    "whole_body_settled_abs_step": ""
                    if sc["whole_body_settled_abs_step"] is None
                    else sc["whole_body_settled_abs_step"],
                    "whole_body_settled_s_since_fork": ""
                    if sc["whole_body_settled_s_since_fork"] is None
                    else sc["whole_body_settled_s_since_fork"],
                    "last_obs_step": sc["last_obs_step"],
                    "last_obs_s_since_fork": sc["last_obs_s_since_fork"],
                    "close_grip_k": "" if sc["close_grip_k"] is None else sc["close_grip_k"],
                    "lift_free_z580_k": ""
                    if sc["lift_free_z580_k"] is None
                    else sc["lift_free_z580_k"],
                    "open_grip_k": "" if sc["open_grip_k"] is None else sc["open_grip_k"],
                    "unintended_slip_k": ""
                    if sc["unintended_slip_k"] is None
                    else sc["unintended_slip_k"],
                    "still_grasped_at_42s": "NA"
                    if sc["still_grasped_at_42s"] is None
                    else sc["still_grasped_at_42s"],
                    "post_fork_floor_drop_sup2": sc["post_fork_floor_drop_sup2"],
                    "post_fork_low_z_lt_045": sc["post_fork_low_z_lt_045"],
                    "post_fork_min_obj_z_m": repr(sc["post_fork_min_obj_z_m"]),
                    "reentered_check_align_b": rep["reentered_check_align_b"],
                    "secondary_base_reposition": rep["secondary_base_reposition"],
                    "post_fork_walk_count": rep["post_fork_walk_count"],
                    "arm_only_throughout": rep["arm_only_throughout"],
                    "hold_44_window_covered": sc["hold_44_window_covered"],
                    "hold_obj_drift_3d_max_mm": ""
                    if sc["hold_obj_drift_3d_max_mm"] is None
                    else repr(sc["hold_obj_drift_3d_max_mm"]),
                    "hold_ee_drift_3d_max_mm": ""
                    if sc["hold_ee_drift_3d_max_mm"] is None
                    else repr(sc["hold_ee_drift_3d_max_mm"]),
                    "hold_ee_dz_world_min_mm": ""
                    if sc["hold_ee_dz_world_min_mm"] is None
                    else repr(sc["hold_ee_dz_world_min_mm"]),
                    "hold_ee_dz_world_max_mm": ""
                    if sc["hold_ee_dz_world_max_mm"] is None
                    else repr(sc["hold_ee_dz_world_max_mm"]),
                    "hold_ee_dz_world_final_mm": ""
                    if sc["hold_ee_dz_world_final_mm"] is None
                    else repr(sc["hold_ee_dz_world_final_mm"]),
                    "task_path_m": repr(sc["task_base_path_m_unrounded"]),
                    "post_fork_path_m_unrounded": repr(sc["post_fork_base_path_m_unrounded"]),
                    "post_fork_path_minus_hold_m_unrounded": repr(delta_vs_hold),
                    "wall_s": res["wall_s"],
                    "evidence_sha256": sc["evidence_sha256"],
                }
            )

            # Decision & anomaly summary events for events_a2_cf.jsonl
            for dec in rep["decisions"]:
                if (
                    int(dec["tick"]) >= int(cell["fork_tick"])
                    or dec["point"] == "D4_midwalk_switch"
                ):
                    event_jsonl_lines.append(
                        json.dumps(
                            {
                                "run_id": cid_cell,
                                "sim_step": int(cell["origin_step"]) + 5 * int(dec["tick"]),
                                "tick": int(dec["tick"]),
                                "event": dec["point"],
                                "request_id": None,
                                "epoch": None,
                                "phase": rep["final_phase"],
                                "reason": dec["choice"],
                                "evidence_id": sc["evidence_sha256"][:16],
                                "meta": {
                                    k: v
                                    for k, v in dec.items()
                                    if k not in ("tick", "point", "policy", "choice")
                                },
                            },
                            sort_keys=True,
                        )
                    )

        # Build 7-state paired summary (separating Q1 3 refused states & Q2 4 permitted states!)
        ep_by_id = {e["run_id"]: e for e in ep_rows}
        paired_rows: list[dict[str, Any]] = []
        for cid in ("A2C_01", "A2C_03", "A2C_04", "A2C_07", "A2C_13", "A2C_21", "A2C_22"):
            num = cid.split("_")[1]
            pa = prelaunch_by_cid[cid]
            in_dom = pa["domain_class"] == "in_domain"
            q_group = "Q2_H1_permitted_in_domain" if in_dom else "Q1_H1_refused_out_of_domain"
            e_h1 = ep_by_id[f"A2CF_{num}_orig_H1"]
            e_hold = ep_by_id[f"A2CF_{num}_HOLD"]
            e_base = ep_by_id[f"A2CF_{num}_BASE"]
            e_arm = ep_by_id.get(f"A2CF_{num}_ARM")
            paired_rows.append(
                {
                    "candidate_id": cid,
                    "stratum": pa["stratum"],
                    "question_group": q_group,
                    "fork_tick": pa["fork_tick"],
                    "t_rem_s": repr(pa["t_rem_s"]),
                    "body_dy_m_signed": repr(pa["body_dy_m_signed"]),
                    "state_homology_ok": state_homology_map[cid],
                    "orig_H1_at42": e_h1["at42"],
                    "orig_H1_credible42": e_h1["final_credible_delivery_42"],
                    "HOLD_44_covered": e_hold["hold_44_window_covered"],
                    "HOLD_obj_drift_mm": e_hold["hold_obj_drift_3d_max_mm"],
                    "HOLD_ee_dz_final_mm": e_hold["hold_ee_dz_world_final_mm"],
                    "ARM_at42": "" if e_arm is None else e_arm["at42"],
                    "ARM_chain42": ""
                    if e_arm is None
                    else e_arm["active_recovery_chain_complete_42"],
                    "ARM_claim_credible": "" if e_arm is None else e_arm["claim_time_credible"],
                    "ARM_credible42": "" if e_arm is None else e_arm["final_credible_delivery_42"],
                    "ARM_only_throughout": "" if e_arm is None else e_arm["arm_only_throughout"],
                    "ARM_secondary_walk": ""
                    if e_arm is None
                    else e_arm["secondary_base_reposition"],
                    "ARM_path_minus_hold_m": ""
                    if e_arm is None
                    else e_arm["post_fork_path_minus_hold_m_unrounded"],
                    "BASE_at42": e_base["at42"],
                    "BASE_chain42": e_base["active_recovery_chain_complete_42"],
                    "BASE_claim_credible": e_base["claim_time_credible"],
                    "BASE_credible42": e_base["final_credible_delivery_42"],
                    "BASE_first_qual_s": e_base["first_qual_phys_s_since_fork"],
                    "BASE_claim_s": e_base["claim_s_since_fork"],
                    "BASE_path_minus_hold_m": e_base["post_fork_path_minus_hold_m_unrounded"],
                }
            )

        # Write all sealed deliverables under reports/r35a/a2_cf/ (strict LF, zero private host paths!)
        CF_REP_DIR.mkdir(parents=True, exist_ok=True)

        def _write_csv(path: Path, data_rows: list[dict[str, Any]]) -> str:
            flds = list(data_rows[0].keys())
            with path.open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=flds, lineterminator="\n")
                w.writeheader()
                w.writerows(data_rows)
            raw_b = path.read_bytes()
            assert b"\r" not in raw_b
            return sha256_bytes(raw_b)

        ep_csv_sha = _write_csv(CF_REP_DIR / "episodes_a2_cf.csv", ep_rows)
        paired_csv_sha = _write_csv(CF_REP_DIR / "paired_7state_summary.csv", paired_rows)
        hom_csv_sha = _write_csv(CF_REP_DIR / "homology_and_parity_audit.csv", homology_rows)

        ev_p = CF_REP_DIR / "events_a2_cf.jsonl"
        ev_p.write_bytes(("\n".join(event_jsonl_lines) + "\n").encode("utf-8"))
        ev_sha = sha256_file(ev_p)

        git_sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
        ).strip()
        manifest = {
            "schema_version": "r35a_a2_cf_manifest_v1",
            "stage": "R35-A2-CF",
            "campaign_tag": campaign_tag,
            "baseline_sha": "f56f27d4dbbbdd56c860f34ba8a39629f308632b",
            "screen_sha": matrix["screen_sha"],
            "execution_code_sha": git_sha,
            "matrix_sha256": EXPECTED_MATRIX_SHA256,
            "a2_cf_lock_manifest_sha256": sha256_file(A2_CF_DIR / "a2_cf_lock_manifest.json"),
            "binary_sha256": lm["binary_sha256"],
            "frozen_assets_sha256": lm["frozen_assets_sha256"],
            "physics_lock_mode": lock_info["mode"],
            "dirty_at_launch": False,
            "allocated_cells": 25,
            "executed_cells": len(ep_rows),
            "missing_cells": 25 - len(ep_rows),
            "reruns": 0,
            "additional_screen_starts": 0,
            "safety_stops_count": sum(1 for e in ep_rows if e["safety_stop"]),
            "all_7_states_homology_ok": all(state_homology_map.values()),
            "all_7_parity_pairs_exact": all(
                r["parity_exact"] is True for r in homology_rows if r["parity_partner"]
            ),
            "files_sha256": {
                "episodes_a2_cf.csv": ep_csv_sha,
                "paired_7state_summary.csv": paired_csv_sha,
                "homology_and_parity_audit.csv": hom_csv_sha,
                "events_a2_cf.jsonl": ev_sha,
            },
        }
        man_p = CF_REP_DIR / "a2_cf_manifest.json"
        man_p.write_bytes(
            (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        )
        print(
            f"\nR35-A2-CF 25-CELL CAMPAIGN COMPLETE: executed={len(ep_rows)}/25 "
            f"homology_7={manifest['all_7_states_homology_ok']} "
            f"parity_7={manifest['all_7_parity_pairs_exact']} "
            f"stops={manifest['safety_stops_count']}",
            flush=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="SYS0-R35-A2-CF 7-State 25-Cell Counterfactual Runner"
    )
    parser.add_argument(
        "--campaign", required=True, help="Unique campaign tag (output dir must not exist)"
    )
    args = parser.parse_args()
    run_a2_cf_campaign(args.campaign)


if __name__ == "__main__":
    main()
