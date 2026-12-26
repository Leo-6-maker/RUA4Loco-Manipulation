"""Hardened Sequential 16-Cell Prefix Screen Runner for R35-A2 T1-S2.

Strict compliance with `docs/plans/R35A_T1_REVIEWED.md` §A2 and `t1_s2_matrix.json`
(`SHA-256 = c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef`):
  - Executes ONLY the 16 fixed prefix-screen cells (`T1S2_01..T1S2_16`, 4 Latin-balanced blocks)
    in exact rank order with ZERO quota early stopping, ZERO outcome peeking, ZERO reruns, and
    ZERO counterfactual recovery branches (`counterfactual_starts == 0`).
  - Holds `$HOME/.cache/rua/r35-physics.lock` exclusively inside this runner process until all
    children exit (never outer-wrapped with duplicate `flock`).
  - Verifies live on-disk SHA-256 of `testbed35a_a2` (`c5a5650126cb86e8...`), all 10 frozen
    R34/scene assets, `a2_candidates.json`, and `t1_s2_matrix.json`.
  - Exact plant env vars: `ASYNC_REALTIME=0`, `R35A_PREFIX_SCREEN_STOP=1`,
    `R35A_FREEZE_TASK_TICK=4200`, `R35A_EXTRA_CYCLES=0`, `R35A_EXTEND_HOLD=0`
    (NO `R35A_CHECKPOINT_TICK`!).
  - Logs FULL per-tick `agent_stream.csv` (visible obs, phase, phase_enter_tick, proposed cmd/cid/epoch)
    alongside raw plant outputs without altering frozen `policy_a2.py`.
  - Performs immediate per-block same-distance (`y=1.12` A vs B; `y=1.18` C vs D) pre-`release_b`
    raw prefix comparison and halts + seals on first unexplained divergence or stop condition.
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
T1_DIR = R35A_DIR / "t1_s2"
T1_REP_DIR = REPO_ROOT / "reports/r35a/t1_s2"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
PHYSICS_LOCK_PATH = Path.home() / ".cache/rua/r35-physics.lock"
SCENE_TWO_STATION = REPO_ROOT / "research/r34/scenes/scene_two_station.xml"

for _p in (R35A_DIR, R35A_DIR / "testbed", A2_DIR, T1_DIR):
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
from policy_a2 import A2PrefixScreenController  # noqa: E402

EXPECTED_T1_S2_MATRIX_SHA256 = "c583c9c17699e915842444fab33fd3333af7c0e0aab6322869f4a2360fb75fef"
EXPECTED_TESTBED_SHA256 = "c5a5650126cb86e8fe176da6ff91e82351b71b2de8ccbc9fee5f707485dc236a"
EXPECTED_A2_CANDIDATES_SHA256 = "489afa7eae2564b8836ce96772695717f1dfe8caa839775fb02a581b1cf55f08"

T1_TICK_LO = 3001
T1_TICK_HI = 3120
PRIVATE_MARKERS = ("/" + "home/" + "leon", "C:\\" + "Users\\", "/mnt/c/" + "Users/")

REJECTED_EVENTS = frozenset(
    {
        "bad_token",
        "replayed",
        "wrong_generation",
        "holding",
        "busy",
        "outside",
        "walk_outside",
        "post_deadline_blocked",
    }
)


class T1S2LaunchError(RuntimeError):
    """Raised on any mandatory T1-S2 pre-launch, lock, matrix, or runtime invariant failure."""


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


def classify_t1_s2_tick(
    fork_tick: int | None,
    *,
    domain_class: str,
    eligible_a2_core: bool,
    h1_natural_action: str,
) -> dict[str, Any]:
    """Classify integer `fork_tick` on exact T1 boundaries `3000/3001/3120/3121` + `<10.8s` watchlist.

    - `3001 <= fork_tick <= 3120` (t_rem in [10.80, 11.99]): eligible T1_in / T1_out (if core eligible)
    - `fork_tick <= 3000`: `outside_t1_early` (NEVER T1!)
    - `fork_tick >= 3121` (t_rem <= 10.79 < 10.80): `below_10_8` (NEVER T1!).
      If `domain_class == "in_domain"` and `h1_natural_action == "refuse_HOLD"`, flagged for
      separate `below_10_8_in_domain_watchlist`!
    """
    if fork_tick is None:
        return {
            "t1_band": "no_decision_point",
            "t1_stratum": "none",
            "qualified_for_t1": False,
            "below_10_8_watchlist": False,
        }
    ft = int(fork_tick)
    if T1_TICK_LO <= ft <= T1_TICK_HI:
        if eligible_a2_core and domain_class in ("in_domain", "out_of_domain"):
            st = "T1_in" if domain_class == "in_domain" else "T1_out"
            return {
                "t1_band": "T1_3001_3120",
                "t1_stratum": st,
                "qualified_for_t1": True,
                "below_10_8_watchlist": False,
            }
        return {
            "t1_band": "T1_3001_3120",
            "t1_stratum": "ineligible_in_t1_band",
            "qualified_for_t1": False,
            "below_10_8_watchlist": False,
        }
    if ft <= T1_TICK_LO - 1:
        return {
            "t1_band": "early_le_3000",
            "t1_stratum": "outside_t1_early",
            "qualified_for_t1": False,
            "below_10_8_watchlist": False,
        }
    # ft >= 3121 (t_rem_s < 10.80 s) — NEVER merged into T1!
    watch = bool(
        eligible_a2_core and domain_class == "in_domain" and h1_natural_action == "refuse_HOLD"
    )
    return {
        "t1_band": "below_10_8_ge_3121",
        "t1_stratum": "outside_t1_below_10_8",
        "qualified_for_t1": False,
        "below_10_8_watchlist": watch,
    }


def select_distinct_block_candidates(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Select up to 2 earliest-by-rank candidates with DISTINCT `block` per stratum (`T1_in`, `T1_out`).

    Preserves ALL other qualified rows in full without discarding any data.
    """
    ordered = sorted(rows, key=lambda r: int(r["rank"]))
    selected: dict[str, list[dict[str, Any]]] = {"T1_in": [], "T1_out": []}
    all_qualified: dict[str, list[dict[str, Any]]] = {"T1_in": [], "T1_out": []}
    used_blocks: dict[str, set[int]] = {"T1_in": set(), "T1_out": set()}

    for r in ordered:
        st = str(r.get("t1_stratum", ""))
        if not r.get("qualified_for_t1") or st not in ("T1_in", "T1_out"):
            continue
        all_qualified[st].append(r)
        blk = int(r["block"])
        if len(selected[st]) < 2 and blk not in used_blocks[st]:
            selected[st].append(r)
            used_blocks[st].add(blk)

    return {
        "selected_T1_in": selected["T1_in"],
        "selected_T1_out": selected["T1_out"],
        "all_qualified_T1_in": all_qualified["T1_in"],
        "all_qualified_T1_out": all_qualified["T1_out"],
        "selected_T1_in_ids": [r["candidate_id"] for r in selected["T1_in"]],
        "selected_T1_out_ids": [r["candidate_id"] for r in selected["T1_out"]],
        "extra_qualified_T1_in_ids": [
            r["candidate_id"]
            for r in all_qualified["T1_in"]
            if r["candidate_id"] not in {x["candidate_id"] for x in selected["T1_in"]}
        ],
        "extra_qualified_T1_out_ids": [
            r["candidate_id"]
            for r in all_qualified["T1_out"]
            if r["candidate_id"] not in {x["candidate_id"] for x in selected["T1_out"]}
        ],
    }


def validate_t1_s2_matrix(matrix_path: Path) -> dict[str, Any]:
    """Strictly validate verbatim matrix SHA, 4-block Latin balance, relative RL phases, and limits."""
    actual_sha = sha256_file(matrix_path)
    if actual_sha != EXPECTED_T1_S2_MATRIX_SHA256:
        raise T1S2LaunchError(
            f"T1-S2 matrix SHA mismatch: {actual_sha} != {EXPECTED_T1_S2_MATRIX_SHA256}"
        )
    mat = json.loads(matrix_path.read_text(encoding="utf-8"))
    if mat.get("stage") != "R35-A2-T1-S2" or mat.get("scope") != "conditional_prefix_screen_only":
        raise T1S2LaunchError("Invalid T1-S2 matrix stage/scope")
    if mat.get("testbed_sha256") != EXPECTED_TESTBED_SHA256:
        raise T1S2LaunchError("Unexpected testbed_sha256 in T1-S2 matrix")
    if mat.get("source_candidates_sha256") != EXPECTED_A2_CANDIDATES_SHA256:
        raise T1S2LaunchError("Unexpected source_candidates_sha256 in T1-S2 matrix")
    if (
        mat.get("max_prefix_starts") != 16
        or mat.get("reruns") != 0
        or mat.get("counterfactual_starts") != 0
        or mat.get("independent_phase_shift_blocks") != 4
        or mat.get("deadline_tick") != 4200
        or mat.get("freeze_tick") != 4200
        or mat.get("prefix_screen_stop") is not True
        or mat.get("async_realtime") is not False
        or mat.get("extend_hold") is not False
        or mat.get("extra_cycles") != 0
        or mat.get("eligible_t1_fork_ticks_inclusive") != [3001, 3120]
    ):
        raise T1S2LaunchError("T1-S2 matrix protocol constants violated")

    cells = mat.get("cells", [])
    if len(cells) != 16:
        raise T1S2LaunchError(f"Expected 16 cells, got {len(cells)}")

    expected_blocks = {
        1: (0, -24, 0, 5690, [(1.12, -0.15), (1.12, -0.186), (1.18, -0.186), (1.18, -0.15)]),
        2: (1, 28, 1, 5820, [(1.12, -0.186), (1.18, -0.15), (1.12, -0.15), (1.18, -0.186)]),
        3: (2, 24, 2, 5810, [(1.18, -0.15), (1.18, -0.186), (1.12, -0.186), (1.12, -0.15)]),
        4: (3, -28, 3, 5680, [(1.18, -0.186), (1.12, -0.15), (1.18, -0.15), (1.12, -0.186)]),
    }
    by_block: dict[int, list[dict[str, Any]]] = {b: [] for b in (1, 2, 3, 4)}
    for idx, c in enumerate(cells, 1):
        if int(c["rank"]) != idx or c["candidate_id"] != f"T1S2_{idx:02d}":
            raise T1S2LaunchError(f"Rank/ID mismatch at {idx}: {c}")
        blk = int(c["block"])
        ph, sh, q = int(c["phase"]), int(c["shift"]), int(c["relative_rl_phase"])
        if (ph - sh) % 4 != q:
            raise T1S2LaunchError(f"Relative RL phase formula mismatch on {c['candidate_id']}")
        if int(c["origin_step"]) != (2300 + sh) * 5 // 2:
            raise T1S2LaunchError(f"origin_step mismatch on {c['candidate_id']}")
        by_block[blk].append(c)

    for blk, (ph, sh, q, orig, seq) in expected_blocks.items():
        bcells = by_block[blk]
        if len(bcells) != 4:
            raise T1S2LaunchError(f"Block {blk} expected 4 cells, got {len(bcells)}")
        got_seq = []
        for bc in bcells:
            if (
                int(bc["phase"]),
                int(bc["shift"]),
                int(bc["relative_rl_phase"]),
                int(bc["origin_step"]),
            ) != (
                ph,
                sh,
                q,
                orig,
            ):
                raise T1S2LaunchError(f"Block {blk} parameter mismatch on {bc['candidate_id']}")
            got_seq.append(
                (
                    round(float(bc["public_task"]["slot_b_xy"][1]), 3),
                    round(float(bc["nominal_release_Jy_Ns"]), 3),
                )
            )
        if got_seq != seq:
            raise T1S2LaunchError(f"Block {blk} Latin order mismatch: {got_seq} != {seq}")

    return mat


def build_public_controller_cfg(cell: dict[str, Any]) -> dict[str, Any]:
    """Strictly construct public controller config with ZERO disturbance/outcome/label leakage!"""
    slot_xy = [
        float(cell["public_task"]["slot_b_xy"][0]),
        float(cell["public_task"]["slot_b_xy"][1]),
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
        "prefix_screen_mode": True,
    }


def build_plant_env_for_t1_s2(
    *,
    sock_fd: int,
    token: int,
    cache_dir: Path,
    base_env: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build exact frozen plant env vars (NO R35A_CHECKPOINT_TICK!)."""
    env = dict(os.environ if base_env is None else base_env)
    env.pop("R35A_CHECKPOINT_TICK", None)
    env.update(
        {
            "R35A_ISLAND": "1",
            "CHANNEL": str(sock_fd),
            "TOKEN": str(token),
            "OCS2_CODEGEN_DIR": str(cache_dir),
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "ASYNC_REALTIME": "0",
            "R35A_PREFIX_SCREEN_STOP": "1",
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_EXTRA_CYCLES": "0",
            "R35A_EXTEND_HOLD": "0",
        }
    )
    return env


@contextmanager
def hold_exclusive_physics_lock(
    lock_path: Path = PHYSICS_LOCK_PATH,
    *,
    inherited_fd_env: str = "RUA_PHYSICS_LOCK_FD",
) -> Iterator[dict[str, Any]]:
    """Self-held exclusive shared physics lock held continuously across all child processes."""
    if fcntl is None:  # pragma: no cover
        raise T1S2LaunchError("fcntl is required for POSIX shared physics lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    inherited = os.environ.get(inherited_fd_env, "").strip()
    if inherited:
        fd_num = int(inherited)
        st_fd = os.fstat(fd_num)
        st_p = os.stat(lock_path)
        if (st_fd.st_dev, st_fd.st_ino) != (st_p.st_dev, st_p.st_ino):
            raise T1S2LaunchError(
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
            raise T1S2LaunchError(f"Shared physics lock {lock_path} is currently BUSY!") from exc
        os.ftruncate(fd, 0)
        os.write(
            fd,
            json.dumps({"owner": "r35a_t1_s2", "pid": os.getpid(), "utc_s": time.time()}).encode(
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


def _check_clean_git_tree(repo_root: Path = REPO_ROOT) -> str:
    st = subprocess.check_output(["git", "status", "--porcelain"], cwd=repo_root, text=True).strip()
    if st:
        raise T1S2LaunchError(f"Refusing to run physics on dirty git working tree:\n{st}")
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_root, text=True).strip()


def _verify_live_binary_and_assets() -> tuple[Path, str, dict[str, str]]:
    exe = OUT_ROOT / "build_a2/testbed35a_a2"
    if not exe.is_file():
        raise T1S2LaunchError(f"Frozen testbed35a_a2 missing on disk: {exe}")
    actual_bin = sha256_file(exe)
    if actual_bin != EXPECTED_TESTBED_SHA256:
        raise T1S2LaunchError(
            f"LIVE testbed35a_a2 hash drift: {actual_bin} != {EXPECTED_TESTBED_SHA256}"
        )

    raw_assets = verify_readonly_r34_assets(REPO_ROOT)
    raw_assets["research/r34/scenes/scene_two_station.xml"] = sha256_file(SCENE_TWO_STATION)
    raw_assets["research/r35a/a2_candidates.json"] = sha256_file(R35A_DIR / "a2_candidates.json")
    if raw_assets["research/r35a/a2_candidates.json"] != EXPECTED_A2_CANDIDATES_SHA256:
        raise T1S2LaunchError("a2_candidates.json live hash drift!")

    lm = json.loads((T1_DIR / "t1_s2_lock_manifest.json").read_text(encoding="utf-8"))
    sanitized = {_sanitize_asset_key(k): v for k, v in raw_assets.items()}
    for k, exp in lm["frozen_assets_sha256"].items():
        if sanitized.get(k) != exp:
            raise T1S2LaunchError(f"LIVE frozen asset drift on {k}: {sanitized.get(k)} != {exp}")
    return exe, actual_bin, sanitized


def run_one_t1_s2_cell(
    cell: dict[str, Any],
    *,
    run_dir: Path,
    exe_path: Path,
    campaign_tag: str,
    plant_launcher: Callable[..., subprocess.Popen[bytes]] | None = None,
) -> dict[str, Any]:
    """Execute one isolated T1-S2 prefix cell with FULL per-tick agent_stream.csv logging."""
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing T1-S2 run_dir: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)

    cache_dir = run_dir / "cache"
    tpl = ensure_isolated_cache_template()
    if tpl is not None and tpl.exists() and plant_launcher is None:
        shutil.copytree(tpl, cache_dir)
    else:
        cache_dir.mkdir()

    dist_file = run_dir / "disturbances.txt"
    _write_lf_clean(dist_file, "\n".join(cell["disturbances"]) + "\n")

    token = int(
        hashlib.sha256(f"t1s2_{campaign_tag}_{cell['candidate_id']}".encode()).hexdigest()[:7], 16
    )
    public_cfg = build_public_controller_cfg(cell)

    intent = {
        "schema_version": "r35a_t1_s2_intent_v1",
        "campaign_tag": campaign_tag,
        "candidate_id": cell["candidate_id"],
        "rank": int(cell["rank"]),
        "block": int(cell["block"]),
        "phase": int(cell["phase"]),
        "shift": int(cell["shift"]),
        "relative_rl_phase": int(cell["relative_rl_phase"]),
        "origin_step": int(cell["origin_step"]),
        "public_task": cell["public_task"],
        "nominal_release_Jy_Ns": cell["nominal_release_Jy_Ns"],
        "env_flags": {
            "ASYNC_REALTIME": "0",
            "R35A_PREFIX_SCREEN_STOP": "1",
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_EXTRA_CYCLES": "0",
            "R35A_EXTEND_HOLD": "0",
            "R35A_CHECKPOINT_TICK": None,
        },
        "launched_utc_epoch_s": time.time(),
    }
    _write_lf_clean(run_dir / "intent.json", json.dumps(intent, indent=2) + "\n")

    controller = A2PrefixScreenController(public_cfg, token)
    sock_py, sock_cpp = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    env = build_plant_env_for_t1_s2(sock_fd=sock_cpp.fileno(), token=token, cache_dir=cache_dir)
    cmd = [
        str(exe_path),
        str(SCENE_TWO_STATION),
        str(TASK),
        str(cache_dir),
        str(URDF),
        str(int(cell["phase"])),
        str(int(cell["shift"])),
        "4200",
        str(dist_file),
        "0.044",
    ]

    stream_fields = [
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
    stream_rows: list[dict[str, Any]] = []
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
                stream_rows.append(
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
                sock_py.sendall(CMD_STRUCT.pack(*reply))
        except (EOFError, ConnectionResetError, BrokenPipeError):
            pass
        finally:
            sock_py.close()
        rc = proc.wait()

    wall_s = round(time.monotonic() - t_wall0, 3)
    _write_csv_clean(run_dir / "agent_stream.csv", stream_rows, stream_fields)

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

    rep = controller.summary()
    rep.update(
        {
            "candidate_id": cell["candidate_id"],
            "rank": int(cell["rank"]),
            "block": int(cell["block"]),
            "plant_rc": rc,
            "wall_s": wall_s,
            "safety_stop_seen": safety_stop_seen,
            "agent_stream_ticks": len(stream_rows),
            "agent_stream_sha256": sha256_file(run_dir / "agent_stream.csv"),
            "plant_all_blocks_sha256": None
            if plant_ckpt is None
            else plant_ckpt["all_blocks_sha256"],
        }
    )
    _write_lf_clean(run_dir / "agent_report.json", json.dumps(rep, indent=2) + "\n")

    return {
        "cell": cell,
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


def _extract_disturbance_telemetry(cell: dict[str, Any], run_dir: Path) -> dict[str, Any]:
    """Extract actual fired steps, effective impulse, and open_grip -> release_b -> re-contact timing."""
    dist_p = run_dir / "disturbance_log.csv"
    st_p = run_dir / "states.bin"
    rel_row: dict[str, str] | None = None
    slip_row: dict[str, str] | None = None
    if dist_p.is_file():
        with dist_p.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r["trigger_event"] == "release_b" and r["kind"] == "WRENCH":
                    rel_row = r
                elif r["trigger_event"] == "carry_walk_start" and r["kind"] == "GRIP_SLIP":
                    slip_row = r

    fired = bool(rel_row is not None and int(rel_row["fired"]) == 1)
    open_abs = int(rel_row["trigger_abs_step"]) if fired and rel_row is not None else None
    act_first = int(rel_row["first_active_abs_step"]) if fired and rel_row is not None else None
    act_last = int(rel_row["last_active_abs_step"]) if fired and rel_row is not None else None
    act_steps = int(rel_row["actual_active_steps"]) if fired and rel_row is not None else 0
    eff_jy = float(rel_row["eff_impulse_y_Ns"]) if fired and rel_row is not None else 0.0
    cmd_fy = float(rel_row["cmd_fy"]) if rel_row is not None else float("nan")

    detach_abs: int | None = None
    recontact_pad_abs: int | None = None
    floor_contact_abs: int | None = None
    airborne_then_table_recontact_abs: int | None = None
    min_post_z = float("nan")

    if fired and open_abs is not None and act_first is not None and st_p.is_file():
        st = np.fromfile(st_p, dtype="<f8").reshape(-1, 64)
        k_arr = np.rint(st[:, 0]).astype(np.int64)
        pads = np.rint(st[:, 59]).astype(np.int64)
        sup = st[:, 61].astype(np.int64)
        # First pad==0 after open_abs
        di = np.flatnonzero((k_arr >= open_abs) & (pads == 0))
        if len(di) > 0:
            detach_abs = int(k_arr[di[0]])
        # Post release_b first_active_abs_step analysis
        post_m = k_arr >= act_first
        if np.any(post_m):
            pk = k_arr[post_m]
            pp = pads[post_m]
            ps = sup[post_m]
            min_post_z = float(st[post_m, 51].min())
            rp = np.flatnonzero(pp > 0)
            if len(rp) > 0:
                recontact_pad_abs = int(pk[rp[0]])
            fl = np.flatnonzero((ps & 2) != 0)
            if len(fl) > 0:
                floor_contact_abs = int(pk[fl[0]])
            # Check if cube leaves Table B (sup==0) after disturbance start and later re-contacts Table B (sup&4)
            air_idx = np.flatnonzero(ps == 0)
            if len(air_idx) > 0:
                first_air_k = int(pk[air_idx[0]])
                rc_idx = np.flatnonzero((pk > first_air_k) & ((ps & 4) != 0))
                if len(rc_idx) > 0:
                    airborne_then_table_recontact_abs = int(pk[rc_idx[0]])

    return {
        "rank": int(cell["rank"]),
        "candidate_id": cell["candidate_id"],
        "block": int(cell["block"]),
        "slot_b_y_m": float(cell["public_task"]["slot_b_xy"][1]),
        "nominal_release_Jy_Ns": float(cell["nominal_release_Jy_Ns"]),
        "cmd_fy_N": cmd_fy,
        "carry_grip_slip_fired": bool(slip_row is not None and int(slip_row["fired"]) == 1),
        "release_b_fired": fired,
        "first_open_grip_b_abs_step": "" if open_abs is None else open_abs,
        "pad_detach_abs_step": "" if detach_abs is None else detach_abs,
        "release_b_first_active_abs_step": "" if act_first is None else act_first,
        "release_b_last_active_abs_step": "" if act_last is None else act_last,
        "release_b_actual_active_steps": act_steps,
        "open_to_release_b_steps": ""
        if (open_abs is None or act_first is None)
        else (act_first - open_abs),
        "eff_impulse_y_Ns": round(eff_jy, 6),
        "post_release_b_pad_recontact_abs_step": ""
        if recontact_pad_abs is None
        else recontact_pad_abs,
        "post_release_b_floor_contact_abs_step": ""
        if floor_contact_abs is None
        else floor_contact_abs,
        "post_release_b_table_recontact_after_air_abs_step": (
            "" if airborne_then_table_recontact_abs is None else airborne_then_table_recontact_abs
        ),
        "post_release_b_min_obj_z_m": "" if not np.isfinite(min_post_z) else round(min_post_z, 4),
    }


def compare_same_distance_pair_pre_release_b(
    res_weak: dict[str, Any],
    res_strong: dict[str, Any],
    tel_weak: dict[str, Any],
    tel_strong: dict[str, Any],
) -> dict[str, Any]:
    """Compare same-block same-distance pair (-1.25N vs -1.55N) strictly before release_b activates."""
    cw, cs = res_weak["cell"], res_strong["cell"]
    dw, ds = res_weak["run_dir"], res_strong["run_dir"]
    fw = tel_weak["release_b_first_active_abs_step"]
    fs = tel_strong["release_b_first_active_abs_step"]

    st_w = np.fromfile(dw / "states.bin", dtype="<f8").reshape(-1, 64)
    st_s = np.fromfile(ds / "states.bin", dtype="<f8").reshape(-1, 64)
    tk_w = np.fromfile(dw / "ticks.bin", dtype="<f8").reshape(-1, 24)
    tk_s = np.fromfile(ds / "ticks.bin", dtype="<f8").reshape(-1, 24)

    if fw != "" and fs != "":
        limit_k = min(int(fw), int(fs))
        scope = "pre_release_b_first_active"
    elif fw != "":
        limit_k = int(fw)
        scope = "pre_weak_release_b_only"
    elif fs != "":
        limit_k = int(fs)
        scope = "pre_strong_release_b_only"
    else:
        limit_k = min(len(st_w), len(st_s))
        scope = "full_common_no_release_b_fired"

    tk_cols = [0, 1, 2] + list(range(4, 24))
    stw_pre = st_w[st_w[:, 0] < limit_k, :63]
    sts_pre = st_s[st_s[:, 0] < limit_k, :63]
    tkw_pre = tk_w[tk_w[:, 0] < limit_k][:, tk_cols]
    tks_pre = tk_s[tk_s[:, 0] < limit_k][:, tk_cols]

    sdr, sdc, sdm = _first_array_diff(stw_pre, sts_pre)
    tdr, tdc, tdm = _first_array_diff(tkw_pre, tks_pre)

    def _ev_pre(p: Path) -> tuple[list[tuple[str, ...]], list[int]]:
        with p.open(encoding="utf-8", newline="") as f:
            rows = [r for r in csv.DictReader(f) if int(r["step"]) < limit_k]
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
        uids = sorted(
            {
                int(r["id"])
                for r in rows
                if r["event"] not in REJECTED_EVENTS and not r["event"].startswith("safety_stop")
            }
        )
        return nw, uids

    ev_w, u_w = _ev_pre(dw / "events.csv")
    ev_s, u_s = _ev_pre(ds / "events.csv")

    origin = int(cw["origin_step"])
    limit_tick = (limit_k - origin) // 5 if limit_k > origin else 0

    def _stream_pre(p: Path) -> list[dict[str, str]]:
        with p.open(encoding="utf-8", newline="") as f:
            return [r for r in csv.DictReader(f) if int(r["tick"]) < limit_tick]

    str_w = _stream_pre(dw / "agent_stream.csv")
    str_s = _stream_pre(ds / "agent_stream.csv")
    stream_exact = str_w == str_s
    stream_first_diff_tick: int | str = ""
    if not stream_exact:
        for i in range(max(len(str_w), len(str_s))):
            if i >= len(str_w) or i >= len(str_s) or str_w[i] != str_s[i]:
                stream_first_diff_tick = (
                    int(str_w[i]["tick"]) if i < len(str_w) else int(str_s[i]["tick"])
                )
                break

    all_exact = bool(sdr is None and tdr is None and ev_w == ev_s and u_w == u_s and stream_exact)
    return {
        "block": int(cw["block"]),
        "slot_b_y_m": float(cw["public_task"]["slot_b_xy"][1]),
        "weak_candidate_id": cw["candidate_id"],
        "strong_candidate_id": cs["candidate_id"],
        "pending_release_b_diff": f"{cw['nominal_release_Jy_Ns']}Ns (-1.25N) vs {cs['nominal_release_Jy_Ns']}Ns (-1.55N)",
        "compare_scope": scope,
        "limit_abs_step_excl": limit_k,
        "limit_tick_excl": limit_tick,
        "weak_release_b_first_active_step": fw,
        "strong_release_b_first_active_step": fs,
        "states_pre_exact": sdr is None,
        "states_first_diff_step": "" if sdr is None else sdr,
        "states_first_diff_col": "" if sdc is None else sdc,
        "states_max_abs_diff": sdm,
        "ticks_pre_exact": tdr is None,
        "ticks_first_diff_row": "" if tdr is None else tdr,
        "ticks_max_abs_diff": tdm,
        "events_pre_exact": ev_w == ev_s,
        "used_ids_pre_set_exact": u_w == u_s,
        "used_ids_pre_count": len(u_w),
        "agent_stream_pre_exact": stream_exact,
        "agent_stream_first_diff_tick": stream_first_diff_tick,
        "pair_prefix_all_exact": all_exact,
    }


def run_t1_s2_campaign(
    campaign_tag: str,
    *,
    matrix_path: Path = T1_DIR / "t1_s2_matrix.json",
    out_root: Path = OUT_ROOT,
    rep_dir: Path = T1_REP_DIR,
    lock_path: Path = PHYSICS_LOCK_PATH,
    skip_git_clean_check: bool = False,
    skip_live_asset_check: bool = False,
    exe_override: Path | None = None,
    plant_launcher: Callable[..., subprocess.Popen[bytes]] | None = None,
) -> dict[str, Any]:
    """Run all 16 T1-S2 cells in fixed rank order, check per-block prefixes, and seal reports."""
    mat = validate_t1_s2_matrix(matrix_path)
    code_sha = (
        subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
        if skip_git_clean_check
        else _check_clean_git_tree(REPO_ROOT)
    )

    receipt_p = out_root / "t1_s2_consumption_receipt.json"
    if receipt_p.exists():
        raise T1S2LaunchError(
            f"Single-consumption receipt ALREADY EXISTS ({receipt_p}); zero reruns permitted!"
        )
    camp_dir = out_root / f"t1_s2_{campaign_tag}"
    if camp_dir.exists():
        raise T1S2LaunchError(f"Campaign output dir already exists: {camp_dir}")

    if skip_live_asset_check:
        assert exe_override is not None
        exe_path = exe_override
        live_bin_sha = EXPECTED_TESTBED_SHA256
        live_assets: dict[str, str] = {}
    else:
        exe_path, live_bin_sha, live_assets = _verify_live_binary_and_assets()

    with hold_exclusive_physics_lock(lock_path) as lock_info:
        camp_dir.mkdir(parents=True, exist_ok=False)
        (camp_dir / "runs").mkdir()
        _write_lf_clean(
            receipt_p,
            json.dumps(
                {
                    "schema_version": "r35a_t1_s2_consumption_receipt_v1",
                    "campaign_tag": campaign_tag,
                    "code_sha": code_sha,
                    "matrix_sha256": EXPECTED_T1_S2_MATRIX_SHA256,
                    "lock_info": lock_info,
                    "started_utc_s": time.time(),
                },
                indent=2,
            )
            + "\n",
        )

        screen_rows: list[dict[str, Any]] = []
        dist_rows: list[dict[str, Any]] = []
        pair_rows: list[dict[str, Any]] = []
        watchlist_rows: list[dict[str, Any]] = []

        results_by_cid: dict[str, dict[str, Any]] = {}
        tel_by_cid: dict[str, dict[str, Any]] = {}
        stop_reason = "completed_all_16_cells"
        first_failure: dict[str, Any] | None = None

        for cell in mat["cells"]:
            cid = cell["candidate_id"]
            rdir = camp_dir / "runs" / cid
            print(
                f"[T1-S2] Running {cid} (rank={cell['rank']}/16 block={cell['block']} y={cell['public_task']['slot_b_xy'][1]} Jy={cell['nominal_release_Jy_Ns']})...",
                flush=True,
            )
            try:
                res = run_one_t1_s2_cell(
                    cell,
                    run_dir=rdir,
                    exe_path=exe_path,
                    campaign_tag=campaign_tag,
                    plant_launcher=plant_launcher,
                )
            except Exception as exc:
                stop_reason = f"technical_abort:{cid}:{type(exc).__name__}"
                first_failure = {"candidate_id": cid, "reason": str(exc)}
                break

            results_by_cid[cid] = res
            rep = res["report"]
            tel = _extract_disturbance_telemetry(cell, rdir)
            tel_by_cid[cid] = tel
            dist_rows.append(tel)

            # Extract trajectory summary & safety stops
            st_p = rdir / "states.bin"
            st = (
                np.fromfile(st_p, dtype="<f8").reshape(-1, 64)
                if st_p.is_file()
                else np.zeros((0, 64))
            )
            ev_sha = (
                sha256_bytes(np.ascontiguousarray(st[:, :63], dtype="<f8").tobytes())
                if len(st) > 0
                else ""
            )
            mk_lines = (
                (rdir / "markers.csv").read_text(encoding="utf-8").splitlines()[1:]
                if (rdir / "markers.csv").is_file()
                else []
            )
            safety_markers = [ln for ln in mk_lines if "SAFETY_STOP" in ln]
            safety_stop = bool(res["safety_stop_seen"] or len(safety_markers) > 0)

            fr = rep.get("fork_record")
            reached = bool(rep.get("decision_point_reached") and fr is not None)
            fork_tick = int(rep["fork_tick_actual"]) if reached else None
            fork_k = (int(cell["origin_step"]) + 5 * fork_tick) if fork_tick is not None else None
            t_rem_s = round((4200 - fork_tick) * 0.01, 2) if fork_tick is not None else None
            domain_cls = str(fr["domain_class"]) if reached else "none"
            h1_act = str(fr["h1_natural_action"]) if reached else "none"

            # Core A2 eligibility (independent of time bin, matching policy_a2.py verbatim!)
            eligible_core = bool(
                reached
                and not safety_stop
                and not bool(fr.get("yaw_only_mismatch", False))
                and bool(fr.get("base_dock_feasible", False))
                and bool(fr.get("screen_attempts_ok", False))
                and float(fr.get("xy_err_mm", 0.0)) > 15.0
                and int(fr.get("feet_mask", 0)) == 15
                and (int(fr.get("sup_mask", 0)) & 4) != 0
                and int(fr.get("pad_contacts", -1)) == 0
                and float(fr.get("obj_z_m", 0.0)) >= 0.45
            )
            # In T1 band (3001..3120), also require natural action consistency matching policy_a2.py
            if reached and fork_tick is not None and T1_TICK_LO <= fork_tick <= T1_TICK_HI:
                eligible_core = bool(eligible_core and bool(fr.get("eligible_for_a2", False)))
            cls = classify_t1_s2_tick(
                fork_tick,
                domain_class=domain_cls,
                eligible_a2_core=eligible_core,
                h1_natural_action=h1_act,
            )

            # Extract exact signed base_yaw_rad from immutable fork snapshot if available
            signed_base_yaw = ""
            snap_p = rdir / "fork_checkpoint_agent_immutable.json"
            if reached and snap_p.is_file():
                snap_doc = json.loads(snap_p.read_text(encoding="utf-8"))
                signed_base_yaw = f"{float(snap_doc['obs']['base_yaw']):.6f}"

            # Determine disposition
            if safety_stop:
                disp = "safety_stop"
            elif reached:
                disp = (
                    cls["t1_stratum"]
                    if cls["qualified_for_t1"]
                    else (
                        "below_10_8_in_domain_refusal"
                        if cls["below_10_8_watchlist"]
                        else cls["t1_stratum"]
                    )
                )
            elif rep.get("claimed_success"):
                disp = "normal_delivery_no_d3"
            elif rep.get("aborted"):
                disp = f"aborted:{rep.get('abort_reason', 'unknown')}"
            else:
                disp = f"other:{rep.get('final_phase', 'unknown')}"

            prefix_sha = ""
            if fork_k is not None and len(st) > 0:
                pre = st[(st[:, 0] >= 0) & (st[:, 0] < fork_k), :63]
                prefix_sha = sha256_bytes(np.ascontiguousarray(pre, dtype="<f8").tobytes())

            srow: dict[str, Any] = {
                "rank": int(cell["rank"]),
                "candidate_id": cid,
                "block": int(cell["block"]),
                "phase": int(cell["phase"]),
                "shift": int(cell["shift"]),
                "relative_rl_phase": int(cell["relative_rl_phase"]),
                "origin_step": int(cell["origin_step"]),
                "slot_b_x_m": float(cell["public_task"]["slot_b_xy"][0]),
                "slot_b_y_m": float(cell["public_task"]["slot_b_xy"][1]),
                "nominal_release_Jy_Ns": float(cell["nominal_release_Jy_Ns"]),
                "eff_release_Jy_Ns": tel["eff_impulse_y_Ns"],
                "plant_rc": int(res["plant_rc"]),
                "wall_s": f"{float(res['wall_s']):.3f}",
                "safety_stop": safety_stop,
                "final_phase": str(rep.get("final_phase", "")),
                "abort_reason": str(rep.get("abort_reason", "")),
                "disposition": disp,
                "decision_point_reached": reached,
                "fork_tick": "" if fork_tick is None else fork_tick,
                "fork_k": "" if fork_k is None else fork_k,
                "t_rem_s": "" if t_rem_s is None else f"{t_rem_s:.2f}",
                "body_dx_m": "" if not reached else f"{float(fr['dx_b_m']):.6f}",
                "body_dy_m_signed": "" if not reached else f"{float(fr['dy_b_m_signed']):.6f}",
                "base_yaw_rad": signed_base_yaw,
                "dyaw_rad": "" if not reached else f"{float(fr['dyaw_rad']):.6f}",
                "effective_slot_b_xy": json.dumps(
                    fr["effective_slot_b_xy"] if reached else cell["public_task"]["slot_b_xy"]
                ),
                "xy_err_mm": "" if not reached else f"{float(fr['xy_err_mm']):.3f}",
                "obj_support": "" if not reached else int(fr["sup_mask"]),
                "pad_contacts": "" if not reached else int(fr["pad_contacts"]),
                "feet_mask": "" if not reached else int(fr["feet_mask"]),
                "recovery_attempts_before": ""
                if not reached
                else int(fr["recovery_attempts_before"]),
                "domain_class": domain_cls,
                "yaw_only_mismatch": "" if not reached else bool(fr["yaw_only_mismatch"]),
                "d3_t_need_s": "" if not reached else f"{float(fr['d3_t_need_s']):.2f}",
                "d3_permits": "" if not reached else bool(fr["d3_permits"]),
                "h1_natural_action": h1_act,
                "eligible_a2_core": eligible_core,
                "t1_band": cls["t1_band"],
                "t1_stratum": cls["t1_stratum"],
                "qualified_for_t1": cls["qualified_for_t1"],
                "below_10_8_watchlist": cls["below_10_8_watchlist"],
                "prefix_sha256": prefix_sha,
                "fsm_snapshot_sha256": str(rep.get("fork_snapshot_sha256") or ""),
                "plant_all_blocks_sha256": str(rep.get("plant_all_blocks_sha256") or ""),
                "agent_stream_ticks": int(rep["agent_stream_ticks"]),
                "agent_stream_sha256": str(rep["agent_stream_sha256"]),
                "evidence_sha256": ev_sha,
            }
            screen_rows.append(srow)
            if cls["below_10_8_watchlist"]:
                watchlist_rows.append(srow)

            # Stop immediately on plant non-zero rc or safety stop!
            if int(res["plant_rc"]) != 0 or safety_stop:
                stop_reason = f"stop_condition:{cid}:rc={res['plant_rc']},safety_stop={safety_stop}"
                first_failure = {
                    "candidate_id": cid,
                    "plant_rc": res["plant_rc"],
                    "safety_stop": safety_stop,
                }
                break

            # Immediate per-block check upon completing all 4 cells of current block!
            blk = int(cell["block"])
            blk_cells = [c for c in mat["cells"] if int(c["block"]) == blk]
            if all(c["candidate_id"] in results_by_cid for c in blk_cells):
                for y_val in (1.12, 1.18):
                    pair_cs = [
                        c
                        for c in blk_cells
                        if abs(float(c["public_task"]["slot_b_xy"][1]) - y_val) < 1e-6
                    ]
                    c_weak = next(
                        c
                        for c in pair_cs
                        if abs(float(c["nominal_release_Jy_Ns"]) - (-0.15)) < 1e-6
                    )
                    c_strong = next(
                        c
                        for c in pair_cs
                        if abs(float(c["nominal_release_Jy_Ns"]) - (-0.186)) < 1e-6
                    )
                    prow = compare_same_distance_pair_pre_release_b(
                        results_by_cid[c_weak["candidate_id"]],
                        results_by_cid[c_strong["candidate_id"]],
                        tel_by_cid[c_weak["candidate_id"]],
                        tel_by_cid[c_strong["candidate_id"]],
                    )
                    pair_rows.append(prow)
                    if not prow["pair_prefix_all_exact"]:
                        stop_reason = f"prefix_divergence:block{blk}_y{y_val}"
                        first_failure = prow
                        break
                if first_failure is not None:
                    break

    # Seal reports under rep_dir!
    rep_dir.mkdir(parents=True, exist_ok=True)
    cand_sel = select_distinct_block_candidates(screen_rows)

    screen_csv_p = rep_dir / "t1_s2_prefix_screen.csv"
    dist_csv_p = rep_dir / "t1_s2_disturbance_telemetry.csv"
    pair_csv_p = rep_dir / "t1_s2_pair_prefix_audit.csv"
    watch_csv_p = rep_dir / "t1_s2_below10_8_watchlist.csv"
    sel_json_p = rep_dir / "t1_s2_candidates_selected.json"
    rep_md_p = rep_dir / "T1_S2_REPORT.md"
    man_json_p = rep_dir / "t1_s2_manifest.json"

    screen_fields = (
        list(screen_rows[0].keys())
        if screen_rows
        else ["rank", "candidate_id", "block", "disposition"]
    )
    dist_fields = (
        list(dist_rows[0].keys())
        if dist_rows
        else ["rank", "candidate_id", "block", "release_b_fired"]
    )
    _write_csv_clean(screen_csv_p, screen_rows, screen_fields)
    _write_csv_clean(dist_csv_p, dist_rows, dist_fields)
    pair_fields = (
        list(pair_rows[0].keys())
        if pair_rows
        else [
            "block",
            "slot_b_y_m",
            "weak_candidate_id",
            "strong_candidate_id",
            "pending_release_b_diff",
            "compare_scope",
            "limit_abs_step_excl",
            "limit_tick_excl",
            "weak_release_b_first_active_step",
            "strong_release_b_first_active_step",
            "states_pre_exact",
            "states_first_diff_step",
            "states_first_diff_col",
            "states_max_abs_diff",
            "ticks_pre_exact",
            "ticks_first_diff_row",
            "ticks_max_abs_diff",
            "events_pre_exact",
            "used_ids_pre_set_exact",
            "used_ids_pre_count",
            "agent_stream_pre_exact",
            "agent_stream_first_diff_tick",
            "pair_prefix_all_exact",
        ]
    )
    _write_csv_clean(pair_csv_p, pair_rows, pair_fields)
    _write_csv_clean(watch_csv_p, watchlist_rows, screen_fields)

    sel_doc = {
        "schema_version": "r35a_t1_s2_candidates_selected_v1",
        "campaign_tag": campaign_tag,
        "stop_reason": stop_reason,
        "counterfactual_starts": 0,
        "selection_rule": "max 2 earliest-by-rank qualified states with distinct block per stratum (T1_in, T1_out); all other qualified rows preserved",
        "selected_T1_in_ids": cand_sel["selected_T1_in_ids"],
        "selected_T1_out_ids": cand_sel["selected_T1_out_ids"],
        "extra_qualified_T1_in_ids": cand_sel["extra_qualified_T1_in_ids"],
        "extra_qualified_T1_out_ids": cand_sel["extra_qualified_T1_out_ids"],
        "below_10_8_watchlist_ids": [r["candidate_id"] for r in watchlist_rows],
        "selected_T1_in": cand_sel["selected_T1_in"],
        "selected_T1_out": cand_sel["selected_T1_out"],
        "all_qualified_T1_in": cand_sel["all_qualified_T1_in"],
        "all_qualified_T1_out": cand_sel["all_qualified_T1_out"],
    }
    _write_lf_clean(sel_json_p, json.dumps(sel_doc, indent=2, ensure_ascii=False) + "\n")

    # Block summary & Report
    blk_lines = [
        "| Block | `(phase, shift, q)` | Executed | `T1_in` Qualified | `T1_out` Qualified | `<10.8s` In-Domain Watchlist | Pre-`release_b` Pair Prefix |",
        "|---:|---|---:|---:|---:|---:|---|",
    ]
    for b in (1, 2, 3, 4):
        brows = [r for r in screen_rows if int(r["block"]) == b]
        bpairs = [p for p in pair_rows if int(p["block"]) == b]
        ph_str = (
            f"({brows[0]['phase']}, {brows[0]['shift']:+d}, q={brows[0]['relative_rl_phase']})"
            if brows
            else "—"
        )
        n_in = sum(1 for r in brows if r["t1_stratum"] == "T1_in")
        n_out = sum(1 for r in brows if r["t1_stratum"] == "T1_out")
        n_w = sum(1 for r in brows if r["below_10_8_watchlist"])
        p_ok = (
            f"{sum(1 for p in bpairs if p['pair_prefix_all_exact'])}/{len(bpairs)} exact"
            if bpairs
            else "—"
        )
        blk_lines.append(
            f"| `{b}` | `{ph_str}` | `{len(brows)}/4` | `{n_in}` | `{n_out}` | `{n_w}` | `{p_ok}` |"
        )

    row_lines = [
        "| Rank | ID | Block | `y_B` | `Jy` (nom/eff) | `fork_tick` | `t_rem` | `dx` / `dy` (mm) | Domain | Natural H1 | Disposition |",
        "|---:|---|---:|---:|---|---:|---:|---|---|---|---|",
    ]
    for r in screen_rows:
        dxy = (
            f"{float(r['body_dx_m']) * 1000:.1f} / {float(r['body_dy_m_signed']) * 1000:+.1f}"
            if r["body_dx_m"] != ""
            else "—"
        )
        row_lines.append(
            f"| `{r['rank']}` | `{r['candidate_id']}` | `{r['block']}` | `{r['slot_b_y_m']:.2f}` | "
            f"`{r['nominal_release_Jy_Ns']:.3f} / {r['eff_release_Jy_Ns']:.3f}` | "
            f"`{r['fork_tick'] or '—'}` | `{r['t_rem_s'] or '—'}` | `{dxy}` | "
            f"`{r['domain_class']}` | `{r['h1_natural_action']}` | `{r['disposition']}` |"
        )

    rep_md = f"""# SYS0-R35-A2 T1-S2 Natural-Budget Prefix Screening Report

**Status**: **PREFIX SCREENING STOPPED — ZERO COUNTERFACTUAL BRANCHES EXECUTED (AWAITING GPT-CHAT AUDIT)**  
**Campaign Tag**: `{campaign_tag}` · **Executed**: `{len(screen_rows)}/16` · **Reruns**: **`0`** · **Counterfactual Branches**: **`0`**  
**Stop Reason**: `{stop_reason}` · **Safety Stops**: `{sum(1 for r in screen_rows if r["safety_stop"])}`  
**Official Matrix SHA-256**: `{EXPECTED_T1_S2_MATRIX_SHA256}` · **Frozen Binary SHA-256**: `{live_bin_sha}`  
**Selected Distinct-Block Candidates (Future Review Only)**:
- **`T1_in`** (`3001..3120`, max 2 distinct blocks): `{cand_sel["selected_T1_in_ids"] or "[] (EMPTY)"}` (all qualified: `{len(cand_sel["all_qualified_T1_in"])}`)
- **`T1_out`** (`3001..3120`, max 2 distinct blocks): `{cand_sel["selected_T1_out_ids"] or "[] (EMPTY)"}` (all qualified: `{len(cand_sel["all_qualified_T1_out"])}`)
- **Separate `< 10.8 s` (`fork_tick >= 3121`) In-Domain Natural Refusal Watchlist** (NEVER merged into T1!): `{[r["candidate_id"] for r in watchlist_rows] or "[] (EMPTY)"}`

---

## 1. Four-Block Summary (Not 16 Independent Seeds)

{chr(10).join(blk_lines)}

---

## 2. All 16 Fixed Cells in Rank Order

{chr(10).join(row_lines)}

---

## 3. Protocol Compliance & Audit Artifacts

- **Machine-Readable Ledgers**: [`t1_s2_prefix_screen.csv`](t1_s2_prefix_screen.csv), [`t1_s2_disturbance_telemetry.csv`](t1_s2_disturbance_telemetry.csv), [`t1_s2_pair_prefix_audit.csv`](t1_s2_pair_prefix_audit.csv), [`t1_s2_below10_8_watchlist.csv`](t1_s2_below10_8_watchlist.csv), [`t1_s2_candidates_selected.json`](t1_s2_candidates_selected.json), [`t1_s2_manifest.json`](t1_s2_manifest.json).
- **Pre-`release_b` Same-Distance Pair Prefix Checks**: `{sum(1 for p in pair_rows if p["pair_prefix_all_exact"])}/{len(pair_rows)}` exact across `states.bin` 0..62, `ticks.bin` non-wall, `events.csv` non-wall, exact `used_ids` SET, and full per-tick `agent_stream.csv` visible obs + proposals.
- **First Failure / Stop Detail**: `{json.dumps(first_failure) if first_failure else "none"}`.
"""
    _write_lf_clean(rep_md_p, rep_md)

    lm_p = T1_DIR / "t1_s2_lock_manifest.json"
    manifest = {
        "schema_version": "r35a_t1_s2_manifest_v1",
        "campaign_tag": campaign_tag,
        "code_sha": code_sha,
        "t1_s2_matrix_sha256": EXPECTED_T1_S2_MATRIX_SHA256,
        "t1_s2_lock_manifest_sha256": sha256_file(lm_p) if lm_p.is_file() else "",
        "binary_sha256": live_bin_sha,
        "frozen_assets_sha256": live_assets,
        "allocated_cells": 16,
        "executed_cells": len(screen_rows),
        "missing_cells": 16 - len(screen_rows),
        "reruns": 0,
        "counterfactual_starts": 0,
        "safety_stops": sum(1 for r in screen_rows if r["safety_stop"]),
        "stop_reason": stop_reason,
        "first_failure": first_failure,
        "all_pair_prefixes_exact": all(p["pair_prefix_all_exact"] for p in pair_rows),
        "selected_T1_in_ids": cand_sel["selected_T1_in_ids"],
        "selected_T1_out_ids": cand_sel["selected_T1_out_ids"],
        "all_qualified_T1_in_count": len(cand_sel["all_qualified_T1_in"]),
        "all_qualified_T1_out_count": len(cand_sel["all_qualified_T1_out"]),
        "below_10_8_watchlist_ids": [r["candidate_id"] for r in watchlist_rows],
        "files_sha256": {
            "t1_s2_prefix_screen.csv": sha256_file(screen_csv_p),
            "t1_s2_disturbance_telemetry.csv": sha256_file(dist_csv_p),
            "t1_s2_pair_prefix_audit.csv": sha256_file(pair_csv_p),
            "t1_s2_below10_8_watchlist.csv": sha256_file(watch_csv_p),
            "t1_s2_candidates_selected.json": sha256_file(sel_json_p),
            "T1_S2_REPORT.md": sha256_file(rep_md_p),
        },
    }
    _write_lf_clean(man_json_p, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    print(
        f"[T1-S2] COMPLETE: executed={len(screen_rows)}/16 stop={stop_reason} "
        f"T1_in={cand_sel['selected_T1_in_ids']} T1_out={cand_sel['selected_T1_out_ids']} "
        f"watchlist={manifest['below_10_8_watchlist_ids']} cf_starts=0"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="SYS0-R35-A2 T1-S2 16-Cell Prefix Screen Runner")
    parser.add_argument("--campaign", required=True, help="Unique campaign tag (e.g. v1_20261226)")
    args = parser.parse_args()
    run_t1_s2_campaign(args.campaign)


if __name__ == "__main__":
    main()
