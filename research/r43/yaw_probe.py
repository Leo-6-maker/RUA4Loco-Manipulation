"""Isolated R43 Stage Y non-G1 wrist-yaw primitive diagnostic (`dyaw_rad = ±0.05 rad`, 16 cells).

Reuses the exact verified `YawPrimitiveFSM` and `analyze_yaw_cell` from R42-B (`yaw_probe.py`)
under R43's unified `r43-agy-v1` campaign, disjoint `blocks.csv`, and `r43-agy-v1-STOP.json`.
"""

from __future__ import annotations

import csv
import os
import secrets
import socket
import struct
import subprocess
import time
from copy import deepcopy
from pathlib import Path

from research.r35b import xr
from research.r35b.b2.intake import digest, load
from research.r36b.g1 import grade as g1_grade
from research.r37 import authority, deadline, island
from research.r37.records import ROOT, check, save, sha
from research.r37.terminal import WitnessSession
from research.r38 import tail
from research.r41a.runner import _git_head
from research.r42b.yaw_probe import (
    Y_DYAW_MAG_RAD,
    YawPrimitiveFSM,
    analyze_yaw_cell,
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


def run_y_cell(fd: int, root: Path, cell: dict, assets_expected: dict) -> tuple[dict, bool, str]:
    folder = root / cell["run_id"]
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
        # Unprivileged policy MUST pass credential=0; WitnessSession injects `key` inside writer!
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


def run_stage_y(*, require_clean_git: bool = True, base_dir: Path | None = None) -> bool:
    design.verify_blocks_file()
    if require_clean_git:
        check(_git_is_clean(), "R43 Stage Y requires clean git working tree before physics launch")
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = design.expand_stage("Y")
    root = design.target("Y", base=base_dir)
    check(not root.exists(), f"R43 Stage Y output already exists: {root}")

    rows_out: list[dict] = []
    details_out: list[dict] = []
    stop_reason = ""
    with authority.exclusive() as fd:
        win = design.check_window_and_stop("Y", needed_s=120.0, base=base_dir)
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
            flat = {
                k: v
                for k, v in full_s.items()
                if k not in ("seg1_detail", "seg2_detail", "wrists_sampled")
            }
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
    if not run_stage_y():
        raise SystemExit(1)
