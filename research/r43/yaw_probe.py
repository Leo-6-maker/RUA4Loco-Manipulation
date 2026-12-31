"""Isolated R43 Stage Y non-G1 wrist-yaw primitive diagnostic (`dyaw_rad = ±0.05 rad`, 16 cells).

Implements a self-contained R43 Stage Y runner & offline analyzer (fixing numpy truth-value
lookup in `analyze_yaw_cell` without touching locked `research/r42b/yaw_probe.py`) under R43's
unified `r43-agy-v1` campaign, disjoint `blocks.csv`, and `r43-agy-v1-STOP.json`.
"""

from __future__ import annotations

import csv
import os
import secrets
import socket
import struct
import subprocess
import sys
import time
from copy import deepcopy
from pathlib import Path

import numpy as np

from research.r35b import xr
from research.r35b.b2.intake import digest, load
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, deadline, island
from research.r37.records import ROOT, check, save, sha
from research.r37.terminal import WitnessSession
from research.r38 import tail
from research.r40 import windup
from research.r41a.runner import _git_head
from research.r42b import docking_guard
from research.r42b.yaw_probe import (
    Y_DYAW_MAG_RAD,
    Y_SEG_DUR_S,
    YawPrimitiveFSM,
    _quat_wxyz_to_rotmat,
    quat_world_z_delta_rad,
    relative_yaw_delta_rad,
)
from rua.backends.go2x5_wire import FrameError, SafetyStop
from rua.harness.receipts import Withdrawn

from . import design

Y_CONTRACT = "R43/yaw-primitive-diagnostic-v1"

__all__ = [
    "Y_CONTRACT",
    "Y_DYAW_MAG_RAD",
    "YawPrimitiveFSM",
    "analyze_yaw_cell",
    "quat_world_z_delta_rad",
    "relative_yaw_delta_rad",
    "run_stage_y",
]


def _git_is_clean() -> bool:
    out = subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()
    return out == ""


def analyze_yaw_cell(folder: Path, cell: dict, fsm_meta: dict) -> dict:
    """Independent offline audit binding CID -> wire pkt[9] -> targets.csv ref7 -> states.bin."""
    origin = int(cell["origin_step"])
    st = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    ev_rows = list(csv.DictReader((folder / "events.csv").open(encoding="utf-8", newline="")))
    tgt_rows = list(csv.DictReader((folder / "targets.csv").open(encoding="utf-8", newline="")))
    nose_info = docking_guard.compute_both_station_nose_clearances(st, origin)

    sub_all = st[st[:, 0] >= origin]
    safety_stop = int(
        (sub_all[:, 5] > 0.5).any()
        or (sub_all[:, 6] > 0.5).any()
        or any(e["event"].startswith("safety_stop") for e in ev_rows)
    )
    fd_struct = struct.Struct("<52dQ")
    min_wrist_a = None
    if (folder / "feed.bin").is_file():
        feed_rows = list(fd_struct.iter_unpack((folder / "feed.bin").read_bytes()))
        min_wrist_a = min(
            (
                float(w)
                for r in feed_rows
                if (w := windup.wrist_lower_box(r[8:11], r[11:15], windup.TABLE_A_BOX)) is not None
            ),
            default=None,
        )

    ev_by_cid = {int(e["id"]): e for e in ev_rows if int(e["id"]) > 0}
    by_step = {int(st[i, 0]): st[i] for i in range(len(st))}

    def _measure_segment(cid: int | None, expected_dyaw: float) -> dict:
        if cid is None or cid not in ev_by_cid:
            return dict(executed=False, cid=cid, expected_dyaw_rad=expected_dyaw)
        ev = ev_by_cid[cid]
        apply_step = int(ev["step"])
        t_start_sim = float(ev["sim_time"])
        t_end_sim = t_start_sim + Y_SEG_DUR_S
        seg_tgts = [
            tr for tr in tgt_rows if t_start_sim - 0.01 <= float(tr["time"]) <= t_end_sim + 0.05
        ]
        ref_dyaw = None
        if len(seg_tgts) >= 2:
            q0 = np.array([float(seg_tgts[0][k]) for k in ("qx", "qy", "qz", "qw")])
            q1 = np.array([float(seg_tgts[-1][k]) for k in ("qx", "qy", "qz", "qw")])
            ref_dyaw = round(quat_world_z_delta_rad(q0, q1), 6)

        s0_row = by_step.get(apply_step)
        s1_step = apply_step + int(round(Y_SEG_DUR_S / 0.002)) + 25
        s1_row = by_step.get(s1_step, st[-1])
        if s0_row is None:
            return dict(executed=False, cid=cid, expected_dyaw_rad=expected_dyaw)

        r_base0 = _quat_wxyz_to_rotmat(s0_row[11:15])
        r_ee0 = s0_row[18:27].reshape(3, 3)
        r_rel0 = r_base0.T @ r_ee0

        r_base1 = _quat_wxyz_to_rotmat(s1_row[11:15])
        r_ee1 = s1_row[18:27].reshape(3, 3)
        r_rel1 = r_base1.T @ r_ee1

        world_ee_dyaw = relative_yaw_delta_rad(r_ee0, r_ee1)
        base_dyaw = relative_yaw_delta_rad(r_base0, r_base1)
        body_rel_ee_dyaw = relative_yaw_delta_rad(r_rel0, r_rel1)
        lat_drift_mm = float(np.linalg.norm(s1_row[15:17] - s0_row[15:17])) * 1000.0
        z_drift_mm = float(abs(s1_row[17] - s0_row[17])) * 1000.0

        mask_seg = (st[:, 0] >= apply_step) & (st[:, 0] <= s1_step)
        sub_seg = st[mask_seg]
        dq_joints = (s1_row[27:33] - s0_row[27:33]).tolist()
        max_tau = np.max(np.abs(sub_seg[:, 39:45]), axis=0).tolist() if len(sub_seg) else [0.0] * 6

        delay_ms = None
        for sr in sub_seg:
            rb = _quat_wxyz_to_rotmat(sr[11:15])
            re = sr[18:27].reshape(3, 3)
            if abs(relative_yaw_delta_rad(r_rel0, rb.T @ re)) >= 0.005:
                delay_ms = round((int(sr[0]) - apply_step) * 2.0, 1)
                break

        return dict(
            executed=True,
            cid=cid,
            apply_step=apply_step,
            expected_dyaw_rad=round(expected_dyaw, 6),
            targets_ref_world_z_dyaw_rad=ref_dyaw,
            ref_matches_cmd=bool(ref_dyaw is not None and abs(ref_dyaw - expected_dyaw) <= 0.002),
            world_ee_dyaw_rad=round(world_ee_dyaw, 6),
            base_dyaw_rad=round(base_dyaw, 6),
            body_rel_ee_dyaw_rad=round(body_rel_ee_dyaw, 6),
            tcp_lateral_drift_mm=round(lat_drift_mm, 3),
            tcp_z_drift_mm=round(z_drift_mm, 3),
            onset_delay_ms=delay_ms,
            joint_deltas_rad=[round(v, 5) for v in dq_joints],
            max_abs_joint_tau_nm=[round(v, 3) for v in max_tau],
        )

    sign = int(cell["yaw_sign"])
    exp1 = (Y_DYAW_MAG_RAD * sign) if cell["arm"] == "Y1" else 0.0
    exp2 = (-Y_DYAW_MAG_RAD * sign) if cell["arm"] == "Y1" else 0.0
    seg1 = _measure_segment(fsm_meta.get("seg1_cid"), exp1)
    seg2 = _measure_segment(fsm_meta.get("seg2_cid"), exp2)

    return_residual_rad = None
    if seg1.get("executed") and seg2.get("executed"):
        s_start = by_step.get(seg1["apply_step"])
        s_end_step = seg2["apply_step"] + int(round(Y_SEG_DUR_S / 0.002)) + 25
        s_end = by_step.get(s_end_step, st[-1])
        if s_start is not None:
            r0 = _quat_wxyz_to_rotmat(s_start[11:15]).T @ s_start[18:27].reshape(3, 3)
            r2 = _quat_wxyz_to_rotmat(s_end[11:15]).T @ s_end[18:27].reshape(3, 3)
            return_residual_rad = round(relative_yaw_delta_rad(r0, r2), 6)

    return dict(
        order=cell["order"],
        stage="Y",
        block_id=cell["block_id"],
        position=cell["position"],
        arm=cell["arm"],
        template=cell["template"],
        delay_ms=cell["delay_ms"],
        yaw_sign=sign,
        vision_seed=cell["vision_seed"],
        origin_step=origin,
        run_id=cell["run_id"],
        non_g1_diagnostic=1,
        safety_stop=safety_stop,
        final_phase=fsm_meta.get("final_phase", ""),
        skip_reason=fsm_meta.get("skip_reason", ""),
        min_nose_a_raw_mm=nose_info["min_nose_a_raw_mm"],
        min_wrist_a_mm=round(min_wrist_a, 3) if min_wrist_a is not None else "NA",
        seg1_executed=int(seg1.get("executed", False)),
        seg1_ref_dyaw_rad=seg1.get("targets_ref_world_z_dyaw_rad", "NA"),
        seg1_ref_matches=int(seg1.get("ref_matches_cmd", False)),
        seg1_body_rel_dyaw_rad=seg1.get("body_rel_ee_dyaw_rad", "NA"),
        seg1_onset_delay_ms=seg1.get("onset_delay_ms", "NA"),
        seg1_lat_drift_mm=seg1.get("tcp_lateral_drift_mm", "NA"),
        seg2_executed=int(seg2.get("executed", False)),
        seg2_ref_dyaw_rad=seg2.get("targets_ref_world_z_dyaw_rad", "NA"),
        seg2_ref_matches=int(seg2.get("ref_matches_cmd", False)),
        seg2_body_rel_dyaw_rad=seg2.get("body_rel_ee_dyaw_rad", "NA"),
        seg2_lat_drift_mm=seg2.get("tcp_lateral_drift_mm", "NA"),
        return_residual_rad=return_residual_rad if return_residual_rad is not None else "NA",
        seg1_detail=seg1,
        seg2_detail=seg2,
    )


def run_y_cell(fd: int, root: Path, cell: dict, assets_expected: dict) -> tuple[dict, bool, str]:
    folder = root / cell["run_id"]
    if (
        folder.is_dir()
        and (folder / "y_record.json").is_file()
        and (folder / "states.bin").is_file()
    ):
        # Reuse already-completed immutable physical cell without re-running physics!
        yrec = load(folder / "y_record.json")
        summary = analyze_yaw_cell(folder, cell, yrec)
        summary["cost_s"] = 0.0
        summary["exit_code"] = yrec.get("exit_code")
        summary["integrity_fault"] = int(yrec.get("exit_code") != 0)
        if not (folder / "y_summary.json").exists():
            save(folder / "y_summary.json", summary)
        halt = bool(summary["safety_stop"] or summary["integrity_fault"])
        reason = (
            "native_safety_protection"
            if summary["safety_stop"]
            else ("y_integrity_fault" if summary["integrity_fault"] else "")
        )
        return summary, (not halt), reason

    g1_grade._write(
        g1_grade._ticket(folder),
        dict(
            matrix=digest(root / "assigned.json"),
            run_id=folder.name,
            cell=g1_grade._hash(cell),
            start_ns=time.monotonic_ns(),
            git_sha=_git_head(),
        ),
    )
    folder.mkdir(mode=0o700, exist_ok=False)
    t0 = time.monotonic()
    cell_y = dict(cell, duration_ticks=650)

    def work(bound):
        bound()
        cmd, assets = island.linux.prepare(folder, cell_y)
        check(assets == assets_expected, "frozen controller asset drift")
        cmd[0] = str(tail.PLANT)
        check(sha(Path(cmd[0])) == tail.BINARY_SHA, "frozen testbed34 binary drift")
        g1_grade._write(
            folder / "inputs.json",
            dict(
                cell=cell_y,
                assets=assets,
                actual_testbed=tail.BINARY_SHA,
                git_sha=_git_head(),
                contract=Y_CONTRACT,
            ),
        )
        key = secrets.randbelow(2**27) + 1
        channel, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        fsm = YawPrimitiveFSM(cell["arm"], int(cell["yaw_sign"]), 0)
        sent_packets: list[dict] = []
        exit_code = None
        err = ""
        s = None
        proc = None
        try:
            with channel, child:
                s = WitnessSession(channel, key, folder, cell_y)
                host = s.host = xr.XRHost(s.dispatch_callback)
                with host:
                    s.bind(cell["run_id"])
                    g1_grade._write(
                        folder / "dispatch.json",
                        dict(
                            run_id=folder.name,
                            ns=time.monotonic_ns(),
                            utc=deadline.utc(time.time()),
                            inputs=sha(folder / "inputs.json"),
                        ),
                    )
                    env = dict(
                        os.environ,
                        R34_ISLAND="1",
                        CHANNEL=str(child.fileno()),
                        TOKEN=str(key),
                        OCS2_CODEGEN_DIR=str(folder / "cache"),
                        ASYNC_REALTIME="1",
                    )
                    with (folder / "plant.log").open("xb") as log:
                        proc = subprocess.Popen(
                            cmd,
                            cwd=folder,
                            pass_fds=[child.fileno()],
                            env=env,
                            stdin=subprocess.DEVNULL,
                            stdout=log,
                            stderr=subprocess.STDOUT,
                        )
                    child.close()
                    while True:
                        try:
                            row = s.observe()
                        except (EOFError, SafetyStop, FrameError):
                            break
                        if row[29]:
                            break
                        snap = deepcopy(fsm)
                        ph, pkt = fsm.step(row)
                        try:
                            s.propose(row, pkt, ph)
                        except Withdrawn as exc:
                            fsm = snap
                            fsm.log.append(
                                dict(
                                    tick=int(round(row[0])),
                                    stage="withdrawn",
                                    phase=ph,
                                    cid=int(pkt[1]),
                                    reason=str(exc),
                                )
                            )
                            continue
                        if pkt[0] != 0:
                            sent_packets.append(
                                dict(
                                    tick=int(round(row[0])),
                                    phase=ph,
                                    cid=int(pkt[1]),
                                    pkt_redacted=list(pkt[:8]) + [0.0] + list(pkt[9:]),
                                )
                            )
                if proc is not None:
                    exit_code = proc.wait(timeout=30)
                fd_pack = struct.Struct("<52dQ")
                with (folder / "feed.bin").open("wb") as fh:
                    for r_row, r_ns in s.rows:
                        fh.write(fd_pack.pack(*r_row, r_ns))
                s.close()
                s = None
                save(
                    folder / "y_record.json",
                    dict(
                        contract=Y_CONTRACT,
                        arm=cell["arm"],
                        yaw_sign=int(cell["yaw_sign"]),
                        final_phase=fsm.phase,
                        skip_reason=fsm.skip_reason,
                        preset_cid=fsm.preset_cid,
                        seg1_cid=fsm.seg1_cid,
                        seg2_cid=fsm.seg2_cid,
                        log=fsm.log,
                        sent_packets=sent_packets,
                        xr_requests=host.evidence.get("requests", []),
                        exit_code=exit_code,
                    ),
                )
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    exit_code = proc.wait(timeout=10)
                except Exception:
                    proc.kill()
            save(folder / "y_error.json", dict(error=err, exit_code=exit_code))
        finally:
            if s is not None:
                s.close()
        return err == "" and exit_code == 0

    ok = island._enter(folder, fd, work)
    cost_s = round(time.monotonic() - t0, 3)
    yrec = load(folder / "y_record.json") if (folder / "y_record.json").exists() else {}
    summary = analyze_yaw_cell(folder, cell, yrec)
    summary["cost_s"] = cost_s
    summary["exit_code"] = yrec.get("exit_code")
    summary["integrity_fault"] = int(not ok or not yrec)
    save(folder / "y_summary.json", summary)
    halt = bool(summary["safety_stop"] or summary["integrity_fault"])
    reason = (
        "native_safety_protection"
        if summary["safety_stop"]
        else ("y_integrity_fault" if summary["integrity_fault"] else "")
    )
    return summary, (not halt), reason


def run_stage_y(
    *, require_clean_git: bool = True, resume: bool = False, base_dir: Path | None = None
) -> bool:
    design.verify_blocks_file()
    if require_clean_git:
        check(_git_is_clean(), "R43 Stage Y requires clean git working tree before physics launch")
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage("Y")
    root = design.target("Y", base=base_dir)
    if not resume:
        check(not root.exists(), f"R43 Stage Y output already exists: {root}")

    rows_out: list[dict] = []
    details_out: list[dict] = []
    stop_reason = ""
    with authority.exclusive() as fd:
        win = design.check_window_and_stop("Y", needed_s=120.0, base=base_dir)
        if not root.exists():
            root.mkdir(mode=0o700, parents=True, exist_ok=False)
            save(root / "assigned.json", cells)
            save(
                root / "preflight.json",
                dict(
                    stage="Y",
                    campaign=design.CAMPAIGN,
                    contract=Y_CONTRACT,
                    parent_r42b_sha=design.PARENT_R42B,
                    parent_r42b_stop_intact=(
                        (base_dir or design.experiments_root()) / "r42b-agy-v1-STOP.json"
                    ).exists(),
                    exec_git_sha=_git_head(),
                    git_clean=_git_is_clean(),
                    blocks_sha256=design.BLOCKS_SHA256,
                    utc=deadline.utc(time.time()),
                    window_check=win,
                    binary_sha=tail.BINARY_SHA,
                    assets=assets_expected,
                    n_cells=len(cells),
                ),
            )
        ok_all = True
        for c in cells:
            design.check_window_and_stop("Y", needed_s=60.0, base=base_dir)
            island.old.lock_fd(fd)
            print(
                f"[R43-Y {c['order']:02d}/{len(cells)}] {c['block_id']} arm={c['arm']} "
                f"sign={c['yaw_sign']:+d} delay={c['delay_ms']}ms ...",
                flush=True,
            )
            full_s, proceed, halt_reason = run_y_cell(fd, root, c, assets_expected)
            details_out.append(full_s)
            flat = {k: v for k, v in full_s.items() if k not in ("seg1_detail", "seg2_detail")}
            rows_out.append(flat)
            print(
                f"  -> stop={flat['safety_stop']} seg1_ref={flat['seg1_ref_dyaw_rad']} "
                f"seg1_meas={flat['seg1_body_rel_dyaw_rad']} seg2_meas={flat['seg2_body_rel_dyaw_rad']} "
                f"ret_res={flat['return_residual_rad']} noseA={flat['min_nose_a_raw_mm']} "
                f"wrA={flat['min_wrist_a_mm']} ph={flat['final_phase']} ({flat['cost_s']}s)",
                flush=True,
            )
            with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()), lineterminator="\n")
                w.writeheader()
                w.writerows(rows_out)
            if not proceed:
                stop_reason = halt_reason
                ok_all = False
                save(
                    design.stop_marker(base=base_dir),
                    dict(
                        campaign=design.CAMPAIGN,
                        stage="Y",
                        order=c["order"],
                        block_id=c["block_id"],
                        arm=c["arm"],
                        run_id=c["run_id"],
                        reason=halt_reason,
                        safety_stop=flat["safety_stop"],
                        integrity_fault=flat["integrity_fault"],
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(f"  !! R43 GLOBAL HARD STOP on Y #{c['order']}: {halt_reason}", flush=True)
                break
        save(root / "y_all_details.json", details_out)
        save(
            root / "batch-summary.json",
            dict(
                stage="Y",
                campaign=design.CAMPAIGN,
                complete=ok_all and len(rows_out) == len(cells),
                stopped=not ok_all,
                stop_reason=stop_reason,
                started=len(rows_out),
                planned=len(cells),
                utc=deadline.utc(time.time()),
                ledger_sha256=sha(root / "ledger.csv") if rows_out else None,
            ),
        )
    check(authority.assert_free(), "shared lock not released")
    return ok_all


if __name__ == "__main__":
    resume_flag = "--resume" in sys.argv[1:]
    if not run_stage_y(resume=resume_flag):
        raise SystemExit(1)
