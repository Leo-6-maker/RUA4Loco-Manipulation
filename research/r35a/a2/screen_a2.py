"""A2-S Sequential Pre-Decision Prefix Screener (<= 36 Candidates, Zero Outcome Peeking, Hard Launch Guards).

Strict compliance with `docs/plans/R35A_SCREEN.md` §A-PRE & §A2-S:
  - Enforces ALL 6 launch guards before touching physics (refuses start on failure!):
      1. Both `a2_lock_manifest.json` (7 old locked files) AND `a2_screen_lock_manifest.json`
         (A-PRE code, binary SHA-256, frozen assets) verified exact.
      2. Clean Git working tree (`git status --porcelain` empty).
      3. Brand-new non-existing output campaign directory & unsealed report dir (never reuses/overwrites!).
      4. Exclusive shared physical lock (`$HOME/.cache/rua/r35-physics.lock`) verified held!
      5. Dedicated `testbed35a_a2` binary SHA-256 verified & safety guards enabled.
      6. Strict `prefix_screen_only` observation boundary (42-cell counterfactual execution FORBIDDEN!).
  - Runs candidates strictly in locked rank order `A2C_01 .. A2C_36`, ONE cold start per candidate.
  - Stops at the FIRST Table-B recovery decision point (before any recovery action executes) via
    `R35A_PREFIX_SCREEN_STOP=1`, dumping immutable plant + FSM snapshots and `disturbance_log.csv`.
  - First-qualified-wins per cell (`T1_in, T1_out, T2_in, T2_out, T3_in, T3_out`, quota 2 each -> max 12);
    stops early ONLY when all 6 cells hit 2/2, otherwise stops after `A2C_36`.
  - Publishes ALL 36 rows to `reports/r35a/a2_screen/a2_prefix_screen.csv`,
    `a2_disturbance_telemetry.csv`, `a2_admitted_states.json`, `a2_screen_manifest.json`,
    and `A2_SCREEN_REPORT.md` (strict LF, zero private host paths!).
"""

from __future__ import annotations

import argparse
import csv

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows non-physics host
    fcntl = None  # type: ignore[assignment]
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
R35A_DIR = REPO_ROOT / "research/r35a"
A2_DIR = R35A_DIR / "a2"
REPORTS_A2_DIR = REPO_ROOT / "reports/r35a/a2_screen"
OUT_ROOT = Path(os.environ.get("R35A_OUT_ROOT", str(Path.home() / "rua-outputs/r35a")))
PHYSICS_LOCK_PATH = Path.home() / ".cache/rua/r35-physics.lock"

if str(R35A_DIR) not in sys.path:
    sys.path.insert(0, str(R35A_DIR))
if str(A2_DIR) not in sys.path:
    sys.path.insert(0, str(A2_DIR))

from common35a import (  # noqa: E402
    CMD_STRUCT,
    FEED_STRUCT,
    TASK,
    URDF,
    ensure_isolated_cache_template,
)

SCENE_TWO_STATION = REPO_ROOT / "research/r34/scenes/scene_two_station.xml"
from policy_a2 import A2PrefixScreenController, reconstruct_effective_slot_b_xy  # noqa: E402
from verify_a2_proposal import verify_a2_proposal  # noqa: E402


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class LaunchGuardError(RuntimeError):
    """Raised when any A-PRE mandatory launch guard fails."""


def check_a_pre_launch_guards(
    *,
    repo_root: Path = REPO_ROOT,
    campaign_dir: Path,
    reports_dir: Path | None = None,
    lock_manifest_path: Path | None = None,
    binary_path: Path | None = None,
    physics_lock_path: Path = PHYSICS_LOCK_PATH,
    require_clean_git: bool = True,
    require_physics_lock: bool = True,
    allow_recovery_branches: bool = False,
) -> dict[str, Any]:
    """Enforce all 6 A-PRE launch guards. Raises LaunchGuardError on any failure."""
    # Guard 6: Observation boundary — 42-cell execution explicitly forbidden in A2-S!
    if allow_recovery_branches:
        raise LaunchGuardError(
            "Observation boundary violation: A2-S allows pre-decision prefix screening ONLY "
            "(42-cell counterfactual execution forbidden)."
        )

    # Guard 1a: Verify original 7-file A2 proposal lock
    try:
        verify_a2_proposal(repo_root=repo_root, quiet=True)
    except Exception as exc:
        raise LaunchGuardError(f"A2 proposal lock verification failed: {exc}") from exc

    # Guard 1b: Verify A-PRE screen lock manifest
    lm_path = (
        lock_manifest_path
        if lock_manifest_path is not None
        else (repo_root / "research/r35a/a2/a2_screen_lock_manifest.json")
    )
    if not lm_path.is_file():
        raise LaunchGuardError(f"Missing A-PRE lock manifest: {lm_path}")
    lm = json.loads(lm_path.read_text(encoding="utf-8"))
    for rel, expected in lm["locked_files_sha256"].items():
        fp = repo_root / rel
        if not fp.is_file():
            raise LaunchGuardError(f"Locked A-PRE file missing: {rel}")
        actual = sha256_file(fp)
        if actual != expected:
            raise LaunchGuardError(
                f"Locked A-PRE file SHA mismatch on {rel}: {actual} != {expected}"
            )

    # Guard 5: Dedicated testbed35a_a2 binary & safety protection intact
    bpath = binary_path if binary_path is not None else (OUT_ROOT / "build_a2/testbed35a_a2")
    if not bpath.is_file():
        raise LaunchGuardError(f"Dedicated A2 binary missing: {bpath}")
    actual_bin_sha = sha256_file(bpath)
    if actual_bin_sha != lm["binary_sha256"]:
        raise LaunchGuardError(
            f"testbed35a_a2 binary SHA mismatch: {actual_bin_sha} != {lm['binary_sha256']}"
        )
    if os.environ.get("R35A_DISABLE_SAFETY") == "1":
        raise LaunchGuardError("Safety protection cannot be disabled.")

    # Guard 2: Clean git working tree
    if require_clean_git:
        st = subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=repo_root, text=True
        ).strip()
        if st:
            raise LaunchGuardError(f"Dirty git working tree refuses physics launch:\n{st}")

    # Guard 3: Output directory must not already exist (nor overwrite sealed screen CSV)
    if campaign_dir.exists():
        raise LaunchGuardError(
            f"Output campaign directory already exists (no reuse): {campaign_dir}"
        )
    rdir = reports_dir if reports_dir is not None else (repo_root / "reports/r35a/a2_screen")
    if (rdir / "a2_prefix_screen.csv").exists():
        raise LaunchGuardError(
            f"Sealed A2-S prefix report already exists (refusing overwrite): {rdir / 'a2_prefix_screen.csv'}"
        )

    # Guard 4: Exclusive shared physical lock must be held by caller (flock -n)
    if require_physics_lock:
        if fcntl is None:
            raise LaunchGuardError(
                "POSIX flock is required to run physical screening (Linux/WSL only)."
            )
        if not physics_lock_path.exists():
            raise LaunchGuardError(f"Shared physical lock file does not exist: {physics_lock_path}")
        fd = os.open(str(physics_lock_path), os.O_RDWR)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass  # Good! Outer flock -n holds the exclusive lock on another open file description.
            else:
                fcntl.flock(fd, fcntl.LOCK_UN)
                raise LaunchGuardError(
                    f"Shared physical lock {physics_lock_path} is NOT held! Wrap command with: "
                    'flock -n "$HOME/.cache/rua/r35-physics.lock" ...'
                )
        finally:
            os.close(fd)

    return lm


def _parse_plant_checkpoint_digests(run_dir: Path) -> dict[str, Any] | None:
    bin_p = run_dir / "fork_checkpoint_plant.bin"
    meta_p = run_dir / "fork_checkpoint_plant.json"
    if not (bin_p.is_file() and meta_p.is_file()):
        return None
    raw = bin_p.read_bytes()
    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    block_shas = {}
    for bname, info in meta["blocks"].items():
        off, nb = int(info["offset"]), int(info["nbytes"])
        block_shas[bname] = sha256_bytes(raw[off : off + nb])
    out = {
        "k": int(meta["k"]),
        "origin_step": int(meta["origin_step"]),
        "tick": int(meta["tick"]),
        "block_sha256": block_shas,
        "all_blocks_sha256": sha256_bytes(raw),
        "total_bytes": len(raw),
    }
    (run_dir / "fork_checkpoint_plant_digests.json").write_bytes(
        (json.dumps(out, indent=2) + "\n").encode("utf-8")
    )
    return out


def _read_disturbance_summary(run_dir: Path) -> list[dict[str, Any]]:
    p = run_dir / "disturbance_log.csv"
    if not p.is_file():
        return []
    with p.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _run_single_prefix_candidate(
    cand: dict[str, Any],
    *,
    run_dir: Path,
    binary_path: Path,
    cache_template: Path,
) -> dict[str, Any]:
    if run_dir.exists():
        raise FileExistsError(f"Refusing to overwrite existing run_dir: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)

    shutil.copytree(cache_template, run_dir / "cache")
    dist_file = run_dir / "disturbances.txt"
    dist_file.write_bytes(("\n".join(cand["disturbances"]) + "\n").encode("utf-8"))
    (run_dir / "candidate.json").write_bytes((json.dumps(cand, indent=2) + "\n").encode("utf-8"))

    token = int(hashlib.sha256(f"A2S_{cand['candidate_id']}".encode()).hexdigest()[:7], 16)
    ctrl_cfg = {
        "arm": "H1",
        "layout": "parallel_two_station",
        "station_b_yaw": 0.0,
        "duration_ticks": int(cand["duration_ticks"]),
        "freeze_task_tick": 4200,
        "prefix_screen_mode": True,
        **cand["public_task"],
    }
    ctrl = A2PrefixScreenController(ctrl_cfg, token)

    sock_dir = Path(tempfile.mkdtemp(prefix="r35a_a2s_"))
    sock_path = sock_dir / "ipc.sock"
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(sock_path))
    srv.listen(1)
    srv.settimeout(90.0)

    env = dict(os.environ)
    env.update(
        {
            "R35A_ISLAND": "1",
            "R35A_SOCK": str(sock_path),
            "R35A_TOKEN": str(token),
            "R35A_FREEZE_TASK_TICK": "4200",
            "R35A_PREFIX_SCREEN_STOP": "1",
            "OMP_NUM_THREADS": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
        }
    )
    cmd = [
        str(binary_path),
        str(SCENE_TWO_STATION),
        str(TASK),
        str(run_dir / "cache"),
        str(URDF),
        str(int(cand["phase"])),
        str(int(cand["shift"])),
        str(int(cand["duration_ticks"])),
        str(dist_file),
        str(float(cand["init_grip"])),
    ]

    t0 = time.monotonic()
    with (run_dir / "plant.log").open("wb") as logf:
        proc = subprocess.Popen(cmd, cwd=run_dir, env=env, stdout=logf, stderr=subprocess.STDOUT)
        try:
            conn, _ = srv.accept()
            conn.settimeout(30.0)
            with conn:
                while True:
                    buf = b""
                    while len(buf) < FEED_STRUCT.size:
                        chunk = conn.recv(FEED_STRUCT.size - len(buf))
                        if not chunk:
                            break
                        buf += chunk
                    if len(buf) < FEED_STRUCT.size:
                        break
                    row = FEED_STRUCT.unpack(buf)
                    if row[29] > 0.5:
                        ctrl.on_safety_stop(row)
                        break
                    pkt = ctrl.step(row)
                    try:
                        conn.sendall(CMD_STRUCT.pack(*pkt))
                    except BrokenPipeError:
                        break
        finally:
            srv.close()
            shutil.rmtree(sock_dir, ignore_errors=True)
        rc = proc.wait(timeout=30.0)
    wall_s = time.monotonic() - t0

    # Save immutable FSM snapshot bytes & verify reload SHA-256 immediately
    if ctrl.fork_snapshot_bytes is not None:
        snap_p = run_dir / "fork_checkpoint_agent_immutable.json"
        snap_p.write_bytes(ctrl.fork_snapshot_bytes)
        assert sha256_file(snap_p) == ctrl.fork_snapshot_sha256

    summary = ctrl.summary()
    summary["plant_rc"] = rc
    summary["wall_s"] = round(wall_s, 3)
    (run_dir / "agent_report.json").write_bytes(
        (json.dumps(summary, indent=2) + "\n").encode("utf-8")
    )

    markers_lines = (run_dir / "markers.csv").read_text(encoding="utf-8").splitlines()[1:]
    origin_step = -1
    stop_markers: list[str] = []
    decision_stop_step: int | None = None
    for ln in markers_lines:
        parts = ln.split(",")
        if len(parts) >= 3 and parts[0].lstrip("-").isdigit():
            k_val, ev = int(parts[0]), parts[2]
            if ev == "origin":
                origin_step = k_val
            elif ev == "PREFIX_SCREEN_DECISION_STOP" and decision_stop_step is None:
                decision_stop_step = k_val
            elif ev.startswith("SAFETY_STOP"):
                stop_markers.append(ev)

    st_all = np.fromfile(run_dir / "states.bin", dtype=np.float64).reshape(-1, 64)
    plant_ckpt = _parse_plant_checkpoint_digests(run_dir)
    dist_rows = _read_disturbance_summary(run_dir)

    if ctrl.decision_point_reached and ctrl.fork_tick_actual is not None and origin_step >= 0:
        fork_k = origin_step + 5 * ctrl.fork_tick_actual
        pre_slice = st_all[(st_all[:, 0] >= 0) & (st_all[:, 0] < fork_k), :63]
        prefix_sha = sha256_bytes(np.ascontiguousarray(pre_slice, dtype="<f8").tobytes())
        indep_slot = reconstruct_effective_slot_b_xy(cand["public_task"], ctrl.fork_tick_actual)
        assert ctrl.fork_record is not None
        assert np.allclose(indep_slot, ctrl.fork_record["effective_slot_b_xy"], atol=1e-9)
    else:
        fork_k = -1
        prefix_sha = sha256_bytes(np.ascontiguousarray(st_all[:, :63], dtype="<f8").tobytes())

    slip_zero_offset_note = ""
    cancel_walk_stop_b = False
    dist_brief: list[str] = []
    for dr in dist_rows:
        kind = dr["kind"]
        ev = dr["trigger_event"]
        cause = dr["trigger_cause"]
        fired = dr["fired"] == "1"
        act_steps = int(dr["actual_active_steps"])
        dur_steps = int(dr["dur_steps"])
        imp_y = float(dr["eff_impulse_y_Ns"])
        if ev == "walk_stop_b" and cause == "cancel_walk":
            cancel_walk_stop_b = True
        if kind == "GRIP_SLIP" and int(dr["offset_steps"]) == 0 and fired:
            slip_zero_offset_note = f"offset0_active={act_steps}/{dur_steps}"
        dist_brief.append(
            f"{kind}:{ev}({cause})@{'fired' if fired else 'unfired'}"
            f"[trig={dr['trigger_abs_step']},act={act_steps}/{dur_steps},body={dr['target_body']},Jy={imp_y:.5f}]"
        )

    return {
        "origin_step": origin_step,
        "fork_k": fork_k,
        "decision_stop_step": decision_stop_step,
        "stop_markers": stop_markers,
        "plant_rc": rc,
        "wall_s": round(wall_s, 3),
        "summary": summary,
        "plant_ckpt": plant_ckpt,
        "prefix_sha256": prefix_sha,
        "dist_rows": dist_rows,
        "dist_telemetry_summary": " | ".join(dist_brief),
        "cancel_caused_walk_stop_b": cancel_walk_stop_b,
        "grip_slip_zero_offset_check": slip_zero_offset_note,
    }


def run_prefix_screen(campaign_tag: str) -> None:
    campaign_dir = OUT_ROOT / f"a2_screen_{campaign_tag}"
    binary_path = OUT_ROOT / "build_a2/testbed35a_a2"
    lm = check_a_pre_launch_guards(
        repo_root=REPO_ROOT,
        campaign_dir=campaign_dir,
        reports_dir=REPORTS_A2_DIR,
        binary_path=binary_path,
        require_clean_git=True,
        require_physics_lock=True,
        allow_recovery_branches=False,
    )

    cand_doc = json.loads((R35A_DIR / "a2_candidates.json").read_text(encoding="utf-8"))
    candidates: list[dict[str, Any]] = cand_doc["candidates"]
    assert len(candidates) == 36

    campaign_dir.mkdir(parents=True, exist_ok=False)
    runs_dir = campaign_dir / "runs"
    runs_dir.mkdir(parents=True, exist_ok=False)
    cache_tpl = ensure_isolated_cache_template()
    if cache_tpl is None:
        raise LaunchGuardError(
            "Missing OCS2 cache template (ensure_isolated_cache_template returned None)."
        )

    quotas = {cell: 0 for cell in ("T1_in", "T1_out", "T2_in", "T2_out", "T3_in", "T3_out")}
    admitted: list[dict[str, Any]] = []
    screen_rows: list[dict[str, Any]] = []
    dist_telemetry_rows: list[dict[str, Any]] = []
    early_stopped = False

    for cand in candidates:
        cid = cand["candidate_id"]
        if all(v >= 2 for v in quotas.values()):
            early_stopped = True
            screen_rows.append(
                {
                    "rank": cand["rank"],
                    "candidate_id": cid,
                    "design_target_cell": cand["design_target_cell"],
                    "scanned": False,
                    "true_stratum_cell": "",
                    "disposition": "not_scanned_early_stop_all_6_cells_full",
                    "admitted": False,
                }
            )
            continue

        print(
            f"[A2-S] Running {cand['rank']:2d}/36 {cid} "
            f"(design={cand['design_target_cell']}, mech={cand['mechanism']})...",
            flush=True,
        )
        res = _run_single_prefix_candidate(
            cand,
            run_dir=runs_dir / cid,
            binary_path=binary_path,
            cache_template=cache_tpl,
        )
        summ = res["summary"]
        fr = summ.get("fork_record")
        pckpt = res["plant_ckpt"]

        for dr in res["dist_rows"]:
            dist_telemetry_rows.append(
                {
                    "rank": cand["rank"],
                    "candidate_id": cid,
                    "design_target_cell": cand["design_target_cell"],
                    **dr,
                }
            )

        if summ["safety_stopped"] or res["stop_markers"]:
            disposition = f"safety_stop:{';'.join(res['stop_markers']) or 'plant_stop'}"
            admitted_flag = False
            true_cell = ""
        elif not summ["decision_point_reached"] or fr is None:
            if summ["claimed_success"]:
                disposition = "placed_no_recovery_needed"
            elif summ["aborted"]:
                disposition = f"aborted_before_table_b:{summ['abort_reason']}"
            else:
                disposition = f"no_table_b_decision:{summ['final_phase']}"
            admitted_flag = False
            true_cell = ""
        else:
            true_cell = fr["true_stratum_cell"]
            if not fr["eligible_for_a2"]:
                disposition = f"ineligible:{fr['ineligible_reason']}"
                admitted_flag = False
            elif quotas[true_cell] >= 2:
                disposition = f"quota_full:{true_cell}"
                admitted_flag = False
            else:
                quotas[true_cell] += 1
                disposition = f"admitted:{true_cell}#{quotas[true_cell]}"
                admitted_flag = True
                admitted.append(
                    {
                        "admit_order": len(admitted) + 1,
                        "candidate_id": cid,
                        "rank": cand["rank"],
                        "design_target_cell": cand["design_target_cell"],
                        "true_stratum_cell": true_cell,
                        "domain_class": fr["domain_class"],
                        "h1_natural_action": fr["h1_natural_action"],
                        "origin_step": res["origin_step"],
                        "fork_tick": fr["fork_tick"],
                        "fork_k": res["fork_k"],
                        "t_rem_s": fr["t_rem_s"],
                        "dx_b_m": fr["dx_b_m"],
                        "dy_b_m_signed": fr["dy_b_m_signed"],
                        "dyaw_rad": fr["dyaw_rad"],
                        "effective_slot_b_xy": fr["effective_slot_b_xy"],
                        "prefix_sha256": res["prefix_sha256"],
                        "fsm_snapshot_sha256": fr["fsm_snapshot_sha256"],
                        "plant_all_blocks_sha256": pckpt["all_blocks_sha256"] if pckpt else "",
                        "planned_next_stage_branches": (
                            ["orig_H1", "HOLD", "ARM", "BASE"]
                            if fr["domain_class"] == "in_domain"
                            else ["orig_H1", "HOLD", "BASE"]
                        ),
                        "candidate_spec": cand,
                    }
                )

        row_out = {
            "rank": cand["rank"],
            "candidate_id": cid,
            "design_target_cell": cand["design_target_cell"],
            "scanned": True,
            "true_stratum_cell": true_cell,
            "disposition": disposition,
            "admitted": admitted_flag,
            "mechanism": cand["mechanism"],
            "phase": cand["phase"],
            "shift": cand["shift"],
            "slot_shifted": summ["slot_shifted"],
            "final_phase": summ["final_phase"],
            "decision_phase": fr["decision_phase"] if fr else "",
            "origin_step": res["origin_step"],
            "first_decision_tick": fr["fork_tick"] if fr else "",
            "first_decision_step": res["fork_k"] if fr else "",
            "effective_slot_b_xy": json.dumps(fr["effective_slot_b_xy"])
            if fr
            else json.dumps(summ["active_slot_b_xy"]),
            "t_rem_s": repr(fr["t_rem_s"]) if fr else "",
            "dx_b_m": repr(fr["dx_b_m"]) if fr else "",
            "dy_b_m_signed": repr(fr["dy_b_m_signed"]) if fr else "",
            "abs_dy_b_m": repr(fr["abs_dy_b_m"]) if fr else "",
            "dyaw_rad": repr(fr["dyaw_rad"]) if fr else "",
            "xy_err_mm": repr(fr["xy_err_mm"]) if fr else "",
            "obj_z_m": repr(fr["obj_z_m"]) if fr else "",
            "obj_spd_ms": repr(fr["obj_spd_ms"]) if fr else "",
            "sup_mask": fr["sup_mask"] if fr else "",
            "pad_contacts": fr["pad_contacts"] if fr else "",
            "feet_mask": fr["feet_mask"] if fr else "",
            "recovery_attempts_before": (
                fr["recovery_attempts_before"] if fr else summ["recovery_attempts"]
            ),
            "d3_t_need_s": fr["d3_t_need_s"] if fr else "",
            "d3_permits": fr["d3_permits"] if fr else "",
            "d1_choice": fr["d1_choice"] if fr else "",
            "d1_reason": fr["d1_reason"] if fr else "",
            "h1_natural_action": fr["h1_natural_action"] if fr else "",
            "domain_class": fr["domain_class"] if fr else "",
            "yaw_only_mismatch": fr["yaw_only_mismatch"] if fr else False,
            "eligible_for_a2": fr["eligible_for_a2"] if fr else False,
            "ineligible_reason": fr["ineligible_reason"] if fr else "",
            "safety_stopped": summ["safety_stopped"],
            "plant_rc": res["plant_rc"],
            "wall_s": res["wall_s"],
            "prefix_sha256": res["prefix_sha256"],
            "fsm_snapshot_sha256": fr["fsm_snapshot_sha256"] if fr else "",
            "plant_all_blocks_sha256": pckpt["all_blocks_sha256"] if pckpt else "",
            "cancel_caused_walk_stop_b": res["cancel_caused_walk_stop_b"],
            "grip_slip_zero_offset_check": res["grip_slip_zero_offset_check"],
            "disturbance_telemetry": res["dist_telemetry_summary"],
        }
        screen_rows.append(row_out)
        print(
            f"   -> {disposition} | tick={row_out['first_decision_tick']} "
            f"rem={row_out['t_rem_s']} dy={row_out['dy_b_m_signed']} "
            f"nat={row_out['h1_natural_action']} cancel_wsb={res['cancel_caused_walk_stop_b']} "
            f"quotas={quotas}",
            flush=True,
        )

    # Write public A2-S outputs under reports/r35a/a2_screen/ (strict LF, zero private host paths!)
    REPORTS_A2_DIR.mkdir(parents=True, exist_ok=True)
    all_fields = list(next(r for r in screen_rows if r["scanned"]).keys())
    csv_p = REPORTS_A2_DIR / "a2_prefix_screen.csv"
    with csv_p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=all_fields, lineterminator="\n")
        w.writeheader()
        for r in screen_rows:
            w.writerow({k: "" if r.get(k) is None else r.get(k) for k in all_fields})
    assert b"\r" not in csv_p.read_bytes()

    dist_csv_p = REPORTS_A2_DIR / "a2_disturbance_telemetry.csv"
    dist_fields = (
        list(dist_telemetry_rows[0].keys())
        if dist_telemetry_rows
        else [
            "rank",
            "candidate_id",
            "design_target_cell",
            "rule_idx",
            "kind",
            "trigger_event",
            "trigger_cause",
            "target_body",
            "fired",
            "offset_steps",
            "dur_steps",
            "trigger_rel_step",
            "trigger_abs_step",
            "first_active_abs_step",
            "last_active_abs_step",
            "actual_active_steps",
            "cmd_fx",
            "cmd_fy",
            "cmd_fz",
            "eff_impulse_x_Ns",
            "eff_impulse_y_Ns",
            "eff_impulse_z_Ns",
        ]
    )
    with dist_csv_p.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=dist_fields, lineterminator="\n")
        w.writeheader()
        for dr in dist_telemetry_rows:
            w.writerow(dr)
    assert b"\r" not in dist_csv_p.read_bytes()

    admitted_doc = {
        "schema_version": "r35a_a2_admitted_states_v1",
        "status": "SCREEN_COMPLETE_STOPPED_BEFORE_42_CELL_EXECUTION",
        "counterfactual_42_cells_executed": False,
        "campaign_tag": campaign_tag,
        "scanned_count": sum(1 for r in screen_rows if r["scanned"]),
        "not_scanned_count": sum(1 for r in screen_rows if not r["scanned"]),
        "early_stopped_all_6_full": early_stopped,
        "cell_quotas_achieved": quotas,
        "admitted_count": len(admitted),
        "max_next_stage_branches": sum(len(a["planned_next_stage_branches"]) for a in admitted),
        "admitted_states": admitted,
    }
    adm_p = REPORTS_A2_DIR / "a2_admitted_states.json"
    adm_p.write_bytes(
        (json.dumps(admitted_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )

    scanned_n = sum(1 for r in screen_rows if r["scanned"])
    full_cov = all(v == 2 for v in quotas.values())
    yaw_mis = sum(1 for r in screen_rows if r.get("yaw_only_mismatch"))
    cancel_wsb_n = sum(1 for r in screen_rows if r.get("cancel_caused_walk_stop_b"))
    slip_z0_n = sum(1 for r in screen_rows if r.get("grip_slip_zero_offset_check"))
    stops_n = sum(1 for r in screen_rows if r.get("safety_stopped"))

    disp_counts: dict[str, int] = {}
    for r in screen_rows:
        d = str(r["disposition"])
        key = d.split(":", 1)[0] if ":" in d else d
        disp_counts[key] = disp_counts.get(key, 0) + 1

    q_lines = [
        "| Stratum Cell | `fork_tick` Interval | Quota | Admitted | Candidate IDs |",
        "|---|---|---:|---:|---|",
    ]
    for cell, tick_rng in [
        ("T1_in", "3001–3120"),
        ("T1_out", "3001–3120"),
        ("T2_in", "2801–3000"),
        ("T2_out", "2801–3000"),
        ("T3_in", "2651–2800"),
        ("T3_out", "2651–2800"),
    ]:
        cids = [a["candidate_id"] for a in admitted if a["true_stratum_cell"] == cell]
        q_lines.append(
            f"| `{cell}` | `{tick_rng}` | 2 | **{quotas[cell]}** | "
            f"{', '.join(f'`{x}`' for x in cids) or '*(empty)*'} |"
        )

    disp_lines = [f"- `{k}`: `{v}`" for k, v in sorted(disp_counts.items())]

    report_md = f"""# SYS0-R35-A2-S Prefix Screening Report ({"Full 12-State Admission" if full_cov else "Feasibility & Partial-Coverage Report"})

**Status**: **PREFIX SCREENING COMPLETE — STOPPED BEFORE 42-CELL COUNTERFACTUAL MATRIX (AWAITING GPT-CHAT AUDIT)**  
**Campaign Tag**: `{campaign_tag}` · **Scanned Candidates**: `{scanned_n}/36` · **Admitted States**: `{len(admitted)}/12` · **42-Cell Branches Executed**: **`0`**  
**Safety Stops**: `{stops_n}` · **`yaw_only_mismatch`**: `{yaw_mis}` · **Cancel-Triggered `walk_stop_b`**: `{cancel_wsb_n}` · **Zero-Offset `GRIP_SLIP` Observed**: `{slip_z0_n}`  
**Machine-Readable Ledgers**: [`a2_prefix_screen.csv`](a2_prefix_screen.csv), [`a2_disturbance_telemetry.csv`](a2_disturbance_telemetry.csv), [`a2_admitted_states.json`](a2_admitted_states.json), [`a2_screen_manifest.json`](a2_screen_manifest.json)

---

## 1. Six-Stratum Coverage Summary (First-Qualified-Wins, Zero Outcome Peeking)

{chr(10).join(q_lines)}

## 2. Disposition Breakdown Across All 36 Locked Candidates

{chr(10).join(disp_lines)}

## 3. Protocol Compliance & Causal Interpretation Boundaries

- **Stop Gate Honored**: Execution halted immediately upon {"reaching 2/2 across all 6 cells" if full_cov else "completing candidate 36/36"}. **ZERO** recovery actions and **ZERO** 42-cell counterfactual branches were executed.
- **Next-Stage Counterfactual Budget If Approved**: `{admitted_doc["max_next_stage_branches"]}` cold-start branches across `{len(admitted)}` admitted states (strictly `<= 42`; `orig_H1` vs. matching natural branch logged strictly as parity check, never counted as independent `n`).
- **Design Coupling Caveat**: Because design strata are correlated with initial phase and nominal impulse, cross-stratum averages MUST NOT be used to infer independent causal effects of geometry or remaining time; only same-state paired counterfactual differences are causal.
- **No Substitution / No Threshold Shifting**: Every scanned and un-scanned candidate is published verbatim in [`a2_prefix_screen.csv`](a2_prefix_screen.csv) and [`a2_disturbance_telemetry.csv`](a2_disturbance_telemetry.csv). Underfilled strata (if any) are left explicitly empty/partial without post-hoc candidate additions or time-window shifts.
"""
    rep_p = REPORTS_A2_DIR / "A2_SCREEN_REPORT.md"
    rep_p.write_bytes(report_md.encode("utf-8"))

    git_sha = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
    ).strip()
    manifest_doc = {
        "schema_version": "r35a_a2_screen_manifest_v1",
        "campaign_tag": campaign_tag,
        "a_pre_code_sha": git_sha,
        "a2_screen_lock_manifest_sha256": sha256_file(A2_DIR / "a2_screen_lock_manifest.json"),
        "a2_proposal_lock_manifest_sha256": sha256_file(R35A_DIR / "a2_lock_manifest.json"),
        "binary_sha256": lm["binary_sha256"],
        "frozen_assets_sha256": lm["frozen_assets_sha256"],
        "scanned_count": scanned_n,
        "admitted_count": len(admitted),
        "cell_quotas": quotas,
        "safety_stops": stops_n,
        "yaw_only_mismatch_count": yaw_mis,
        "cancel_caused_walk_stop_b_count": cancel_wsb_n,
        "grip_slip_zero_offset_count": slip_z0_n,
        "counterfactual_42_cells_executed": False,
        "files_sha256": {
            "a2_prefix_screen.csv": sha256_file(csv_p),
            "a2_disturbance_telemetry.csv": sha256_file(dist_csv_p),
            "a2_admitted_states.json": sha256_file(adm_p),
            "A2_SCREEN_REPORT.md": sha256_file(rep_p),
        },
    }
    man_p = REPORTS_A2_DIR / "a2_screen_manifest.json"
    man_p.write_bytes(
        (json.dumps(manifest_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    )
    print(
        f"A2-S prefix screening COMPLETE: scanned={scanned_n}/36 "
        f"admitted={len(admitted)}/12 quotas={quotas}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="SYS0-R35-A2-S Pre-Decision Prefix Screener")
    parser.add_argument(
        "--campaign", required=True, help="Unique campaign tag (output dir must not exist)"
    )
    args = parser.parse_args()
    run_prefix_screen(args.campaign)


if __name__ == "__main__":
    main()
