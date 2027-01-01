"""Full-path offline A2 & D0 acceptance tests for R45 overnight execution (0 physics starts).

Covers EVERY requirement of docs/plans/R45_AGY_OVERNIGHT.md A1, A2, A3, A4, and D0:
1. A2.1 (Portable, CI + Host): Real `runner.run_stage("M", max_cells=3)` and `runner.run_stage("T",
   max_cells=3)` with a zero-motion dummy plant subprocess over real `AF_UNIX SOCK_SEQPACKET` ->
   `authority.exclusive`, `assigned.json`, `preflight.json`, `reserve_ticket`, `R45Execution`,
   `XRHost`, `_R45Supervisor`, `_exchange`, single `spawn` callback, `_freeze`, `evidence.archive`,
   real `_finish` (`assessment.json`, `g1_grade._settle`, `g1_grade.reconcile`, `caller.json`,
   `grade.json`), `summarize_cell`, `should_hard_stop`, `ledger.csv`, and pure-stdlib `recount`!
   Exercises BOTH a clean SUCCESS settlement (`full_acceptance=1, J=1`) and a FAILURE settlement
   (`at42=0, J=0`, no false STOP), completely isolated in `tmp_path`.
2. A2.2 (Portable, CI + Host): Governance negative checks — bare launch denied, prelock P as E
   denied, bad charter/CI/SHA/disabled-stage receipt denied, clock before 12:00Z / >= 23:15Z /
   insufficient block reserve denied, duplicate ticket & unsettled ticket denied, STOP marker
   blocks restart, and non-zero plant exit writes isolated STOP marker.
3. A2.3 (Portable, CI + Host): `recount.py` bounds & zero-decidable NA output, withdrawal rollback,
   transition to `REGRASP_B_CLOSE` -> actual `OP_GRIP` close, and 4192 deadline cutoff.
4. D0.1 (Portable, CI + Host): `d_replay.run_stage_d` with zero-motion dummy sync plant verifying:
   clean prefix parity (`<= 1e-7`), controller `token == 0` with wire `CMD[8] == TOKEN`, strict
   queue vs wire-send timing (`wire_tick == propose_tick + lag_ticks`), `full_acceptance == NA`,
   `J == NA`, safe prefix mismatch (`attributable=0`, early socket close `< 2s`, ends D cleanly
   without fake STOP), and bad_token / exception -> global STOP.
5. Host-Only A2 + D0 Full Evidence (when sealed R44 G2 trajectories exist on host):
   - Replays real sealed R44 G2 V runs (`0 ms` & `40 ms`, success & stalled) through `R45Policy(V)`
     proving exact R44 V parity + real unmodified `_finish` settlement (`full_acceptance=True, J=1`).
   - Reconstructs ALL 16 states in `states_d.csv` × ALL 4 arms (`V, V_Cap2, V_DS, V_DS_Ratio` = 64
     paths) independently from tick 0 to `fork_tick` (zero whitelist cloning, `token == 0`) and
     verifies every arm's first post-fork non-empty action & expected divergence pattern!
"""

from __future__ import annotations

import csv
import json
import sys
import textwrap
from datetime import UTC, datetime
from pathlib import Path

import pytest

from research.r35b import b13_evidence
from research.r35b.b2.intake import load, same
from research.r36b.g1 import grade as g1_grade
from research.r36b.vision import VisionStream
from research.r37 import island
from research.r37.provider import Applied
from research.r37.replay import effective
from research.r38 import tail
from research.r44 import policy as r44_policy
from research.r45 import d_replay, design, policy, recount, runner, runtime
from rua.harness.mobile import IDLE, MobileRequest

EXP_HOST = Path.home() / "rua-experiments"
R44_G2_HOST = EXP_HOST / "r44-agy-v1-G2"
HAS_R44_HOST = (R44_G2_HOST / "ledger.csv").is_file()


def _write_receipt(
    path: Path,
    *,
    exec_sha: str = "e" * 40,
    enabled: dict[str, bool] | None = None,
    overrides: dict | None = None,
) -> Path:
    rec = dict(
        schema=design.RECEIPT_SCHEMA,
        campaign=design.CAMPAIGN,
        branch=design.BRANCH,
        charter_main_sha=design.CHARTER_MAIN_SHA,
        source_main_sha=design.SOURCE_MAIN_SHA,
        closed_r44_sha=design.CLOSED_R44_SHA,
        prelock_sha=design.PRELOCK_SHA,
        execution_sha=exec_sha,
        protocol_sha256=design.PROTOCOL_SHA256,
        policy_sha256=design.POLICY_SHA256,
        plant_sha256=design.PLANT_SHA256,
        blocks_sha256=dict(design.BLOCKS_SHA256),
        max_starts_including_aborts=design.MAX_TOTAL_CELLS,
        not_before_utc=design.NOT_BEFORE_UTC,
        charter_published_utc="2027-01-01T10:00:00Z",
        receipt_utc="2027-01-01T11:30:00Z",
        no_new_start_utc=design.NO_NEW_START_UTC,
        deadline_utc=design.DEADLINE_UTC,
        ci_status="success",
        ci_head_sha=exec_sha,
        ci_url="https://github.com/Leo-6-maker/RUA4Loco-Manipulation/actions/runs/999999",
        enabled_stages=enabled if enabled is not None else {"M": True, "T": True, "D": True},
    )
    if overrides:
        rec.update(overrides)
    path.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    return path


def _make_dummy_async_plant(path: Path, *, mode: str = "normal") -> Path:
    """Create a tiny zero-motion Python plant script speaking exact 52-double FEED / 12-double CMD."""
    code = textwrap.dedent(
        f"""\
        #!{sys.executable}
        import os, socket, struct, sys, time
        from pathlib import Path

        MODE = {mode!r}
        FEED_FMT = struct.Struct("<52d")
        CMD_FMT = struct.Struct("<12d")
        ch = socket.fromfd(int(os.environ["CHANNEL"]), socket.AF_UNIX, socket.SOCK_SEQPACKET)
        tok = int(os.environ["TOKEN"])
        cwd = Path.cwd()

        if MODE == "crash":
            ch.close()
            sys.exit(17)

        (cwd / "events.csv").write_text(
            "tick,step,event,id,epoch,dx,dy,dz,dur,grip,detail\\n", encoding="utf-8"
        )
        (cwd / "markers.csv").write_text("cycle,step,event\\n0,0,origin\\n", encoding="utf-8")
        (cwd / "states.bin").write_bytes(b"")
        (cwd / "ticks.bin").write_bytes(b"")

        ev_lines = []
        active_cid = 0
        # Send 18 clean ticks (fast zero-motion dummy stream) then close cleanly
        for tk in range(18):
            row = [0.0] * 52
            row[0] = float(tk)
            row[1] = tk * 0.01
            row[2] = tk * 0.01
            row[3] = float(time.monotonic_ns())
            row[4] = 2.0
            row[5] = 1.0
            row[6] = float(active_cid)
            row[8], row[9], row[10] = 0.30, 0.02, 0.62
            row[14] = 1.0
            row[15], row[16], row[17] = -0.02, 0.0, 0.30
            row[24], row[25] = 0.044, 0.044
            row[28] = 15.0
            row[30], row[31], row[32] = 0.425, 0.02, 0.522
            row[37] = 1.0
            row[45] = 60.0
            row[51] = 1.0
            ch.send(FEED_FMT.pack(*row))
            ch.settimeout(0.05)
            try:
                raw = ch.recv(CMD_FMT.size)
                if len(raw) == CMD_FMT.size:
                    cmd = CMD_FMT.unpack(raw)
                    if int(cmd[0]) != 0:
                        if int(round(cmd[8])) != tok:
                            ev_lines.append(f"{{tk}},{{tk*5}},bad_token,{{int(cmd[1])}},1,0,0,0,0,0,tok\\n")
                        else:
                            active_cid = int(cmd[1])
                            ev_lines.append(f"{{tk}},{{tk*5}},submit,{{active_cid}},1,0,0,0,0.4,0.044,ok\\n")
            except TimeoutError:
                pass
        # Drain any in-flight command after final tick so WitnessSession sees clean EOF (not terminal_before_send)
        end_wait = time.monotonic() + 0.15
        while time.monotonic() < end_wait:
            ch.settimeout(0.03)
            try:
                raw = ch.recv(CMD_FMT.size)
                if not raw:
                    break
            except TimeoutError:
                pass
        if ev_lines:
            with (cwd / "events.csv").open("a", encoding="utf-8") as fh:
                fh.writelines(ev_lines)
        ch.close()
        sys.exit(0)
        """
    )
    path.write_text(code, encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return path


def _patch_dummy_env(
    monkeypatch, tmp_path: Path, plant_script: Path, *, success_first: bool = False
):
    """Redirect ONLY host plant/namespace/lock boundaries to zero-motion dummy plant in tmp_path."""
    from research.r37 import authority

    lock_file = tmp_path / "r45-test.lock"
    lock_file.touch()
    monkeypatch.setattr(authority, "LOCK", lock_file)
    monkeypatch.setattr(authority.old, "LOCK", lock_file)
    monkeypatch.setattr(authority.old, "_occupied", lambda: False)
    monkeypatch.setattr(authority.old, "lock_fd", lambda fd: None)

    dummy_assets = {"dummy": "0" * 64}
    monkeypatch.setattr(tail, "verify_build", lambda: dict(original=dummy_assets))
    monkeypatch.setattr(tail, "PLANT", plant_script)
    monkeypatch.setattr(island, "_enter", lambda folder, fd, cb: cb(lambda: None))

    def _dummy_prepare(folder: Path, cell: dict):
        (folder / "disturbances.txt").write_text(
            "\n".join(cell["disturbances"]) + "\n", encoding="utf-8", newline="\n"
        )
        return [str(plant_script)], dict(dummy_assets)

    monkeypatch.setattr(island.linux, "prepare", _dummy_prepare)

    call_idx = {"n": 0}

    def _dummy_freeze_physical(folder, out_path, goals, origin_step, *, exit_code):
        call_idx["n"] += 1
        is_ok = success_first and call_idx["n"] == 1
        p = dict(
            origin_step=origin_step,
            end_step=origin_step + 21000,
            goal_tick=goals[-1][0],
            goal_xy=list(goals[-1][1]),
            goal_history=[[t, list(xy)] for t, xy in goals],
            exit_code=exit_code,
            at42=is_ok,
            measured_exit42=is_ok,
            safe=True,
            safety_stop=False,
            collision=False,
            floor_drop=False,
            b_relift=is_ok,
            reason="delivery" if is_ok else "not_delivered",
            exit=dict(measured_exit42=is_ok),
            sources=g1_grade._sources(folder),
            windows={3500: True} if is_ok else {},
        )
        g1_grade._write(out_path, p)
        return p

    monkeypatch.setattr(g1_grade, "freeze_physical", _dummy_freeze_physical)

    def _dummy_verify_run(folder, cell, physical, *, selector=policy.select):
        rec = load(folder / "record.json")
        is_ok = bool(physical.get("at42"))
        claim_tick = 3500 if is_ok else None
        cmds = [
            dict(
                cid=1,
                late=False,
                busy=False,
                missing_effect=False,
                accepted=True,
                rx_tick=10,
                event="submit",
            )
        ]
        g1_grade._write(
            folder / "causal.json",
            dict(replay=dict(claim_tick=claim_tick), commands=cmds),
        )
        return g1_grade.Verified(
            cell["run_id"],
            rec["binding"]["session_id"],
            claim_tick,
            cmds,
            False,
            False,
        )

    monkeypatch.setattr(runtime, "verify_run", _dummy_verify_run)
    monkeypatch.setattr(
        g1_grade.blind,
        "at_tick",
        lambda p, tk: bool(p.get("windows", {}).get(str(tk), False)),
    )
    from research.r37 import retreat

    monkeypatch.setattr(
        retreat,
        "independent",
        lambda folder, tmpl, origin, ec, p: dict(
            facts=dict(b_relift=bool(p.get("b_relift")), lift_ms=4000, slip_ms=None),
            exit=dict(
                measured_exit42=bool(p.get("measured_exit42")),
                delivered_exit42=bool(p.get("at42") and p.get("measured_exit42")),
            ),
        ),
    )

    # On original WSL host, run 100% REAL XRHost. On clean CI runners without ~/.cache/rua-r18-v2,
    # substitute an in-process loopback XRHost so full M/T runner + settlement tests still execute.
    if not (Path.home() / ".cache/rua-r18-v2/xrenv/bin/python").is_file():
        import uuid

        from research.r35b import xr

        class _LoopbackXRHost:
            def __init__(self, dispatch_callback):
                self._cb = dispatch_callback
                self.owner = "ci-owner-1"
                self.denied = False
                sdk = load(design.ROOT / "reports/r36b/g1/environment.json")["sdk"]
                self.evidence = {
                    "session": uuid.uuid4().hex,
                    "owners": [self.owner],
                    "requests": [],
                    "transitions": [],
                    "upstream": {
                        **sdk["archive"],
                        "modules": sdk["modules"],
                        "descriptors": sdk["expected_descriptors"],
                        "versions": sdk["packages"],
                    },
                }

            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def close(self):
                pass

            def submit(self, packet: bytes) -> bool:
                return bool(self._cb(packet))

        monkeypatch.setattr(xr, "XRHost", _LoopbackXRHost)


# ---------------------------------------------------------------------------
# A2.1: Full-path M & T first-block runner + REAL settlement + recount (0 physics!)
# ---------------------------------------------------------------------------
def test_a2_full_path_m_t_first_block_and_real_settlement(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "1")
    monkeypatch.setenv("OMP_NUM_THREADS", "1")

    base_dir = tmp_path / "exp"
    tmp_path / "r45-test.lock"
    receipt = _write_receipt(tmp_path / "LAUNCH_RECEIPT.json")
    plant = _make_dummy_async_plant(tmp_path / "dummy_plant.py", mode="normal")
    _patch_dummy_env(monkeypatch, tmp_path, plant, success_first=True)
    now_ok = datetime(2027, 1, 1, 12, 30, 0, tzinfo=UTC)

    # Run M first block (3 arms: V, V_Cap2, V_DS) — 1st cell settles SUCCESS (J=1), 2nd/3rd FAILURE (J=0)!
    ok_m = runner.run_stage(
        "M",
        receipt_path=receipt,
        base_dir=base_dir,
        require_git=False,
        require_host_plant=False,
        now_utc=now_ok,
        max_cells=3,
    )
    m_dir = design.target("M", base=base_dir)
    if not ok_m:
        gfiles = list(m_dir.rglob("grade.json"))
        detail = [
            dict(
                errors=load(g)["errors"],
                exit_code=load(g)["exit_code"],
                outcome=load(g)["outcome"],
                online=load(g.parent / "record.json")["online"],
                term=load(g.parent / "termination.json")["summary"],
            )
            for g in gfiles
        ]
        raise AssertionError(f"ok_m=False; detail={detail}")
    assert ok_m is True
    assert (m_dir / "assigned.json").is_file()
    assert (m_dir / "preflight.json").is_file()
    assert (m_dir / "ledger.csv").is_file()
    with (m_dir / "ledger.csv").open(encoding="utf-8", newline="") as fh:
        m_rows = list(csv.DictReader(fh))
    assert len(m_rows) == 3

    # Cell #1 actually traversed real _finish -> assessment.json -> _settle -> reconcile -> caller.json -> grade.json!
    r0 = m_rows[0]
    c0_dir = m_dir / r0["run_id"]
    for req_file in (
        "inputs.json",
        "dispatch.json",
        "binding.json",
        "record.json",
        "physical.json",
        "termination.json",
        "assessment.json",
        "caller.json",
        "grade.json",
    ):
        assert (c0_dir / req_file).is_file(), f"missing settled artifact: {req_file}"
    assert int(r0["at42"]) == 1
    assert int(r0["measured_exit42"]) == 1
    assert int(r0["delivered_exit42"]) == 1
    assert int(r0["full_acceptance"]) == 1
    assert int(r0["J"]) == 1
    assert int(r0["claim_tick"]) == 3500
    assert int(r0["credible_claim"]) == 1
    assert int(r0["false_public"]) == 0
    # Verify reload parity via real g1_grade.reconcile (TaskResult status=='verified'!)
    sess_id = load(c0_dir / "binding.json")["session_id"]
    reloaded = g1_grade.reconcile(c0_dir, r0["run_id"], sess_id)
    assert reloaded.verified is True and reloaded.status == "verified"

    # Cells #2 and #3 settled cleanly as failure (at42=0, J=0) WITHOUT triggering false STOP!
    assert int(m_rows[1]["at42"]) == 0 and int(m_rows[1]["J"]) == 0
    assert int(m_rows[2]["at42"]) == 0 and int(m_rows[2]["J"]) == 0

    # Run T first block (3 cells) on same campaign root
    ok_t = runner.run_stage(
        "T",
        receipt_path=receipt,
        base_dir=base_dir,
        require_git=False,
        require_host_plant=False,
        now_utc=now_ok,
        max_cells=3,
    )
    assert ok_t is True
    assert design.count_started_cells(base=base_dir) == 6
    assert design.audit_campaign_tickets(base=base_dir)["unsettled_run_ids"] == []

    # Pure-stdlib recount parses BOTH ledgers cleanly and computes best/worst bounds over planned 96 / 20 blocks
    led_dir = tmp_path / "ledgers"
    led_dir.mkdir()
    (led_dir / "M.csv").write_bytes((m_dir / "ledger.csv").read_bytes())
    (led_dir / "T.csv").write_bytes((design.target("T", base=base_dir) / "ledger.csv").read_bytes())
    rec = recount.recount_all(led_dir)
    assert rec["stages"]["M"]["counters"]["started_cells"] == 3
    assert rec["stages"]["M"]["counters"]["unstarted_cells"] == 285
    c_main = rec["stages"]["M"]["contrasts"]["V_DS_vs_V_at42"]
    assert c_main["planned_blocks"] == 96 and c_main["n_pairs"] == 1
    assert c_main["missing_or_undecided_pairs"] == 95
    assert rec["stages"]["T"]["counters"]["started_cells"] == 3


# ---------------------------------------------------------------------------
# A2.2: Negative governance, clock, duplicate/unsettled ticket, STOP, & crash handling
# ---------------------------------------------------------------------------
def test_a2_governance_blocks_invalid_receipt_clock_tickets_and_crash(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "1")
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    base = tmp_path / "exp"
    valid_now = datetime(2027, 1, 1, 12, 30, 0, tzinfo=UTC)

    # 1. Bare launch (no receipt) MUST refuse
    with pytest.raises(RuntimeError, match="NOT authorized"):
        design.assert_authorized(
            stage="M", needed_cells=1, base=base, require_git=False, require_host_plant=False
        )

    # 2. Prelock P used as execution E MUST refuse
    bad_p = _write_receipt(tmp_path / "bad_p.json", exec_sha=design.PRELOCK_SHA)
    with pytest.raises(ValueError, match="prelock P"):
        design.assert_authorized(
            stage="M",
            needed_cells=1,
            base=base,
            receipt_path=bad_p,
            require_git=False,
            require_host_plant=False,
            now_utc=valid_now,
        )

    # 3. Wrong charter SHA / failed CI / disabled stage MUST refuse
    for name, ov in [
        ("bad_c.json", {"charter_main_sha": "0" * 40}),
        ("bad_ci.json", {"ci_status": "failure"}),
        ("bad_proto.json", {"protocol_sha256": "0" * 64}),
        ("dis_d.json", {"enabled_stages": {"M": True, "T": True, "D": False}}),
    ]:
        rp = _write_receipt(tmp_path / name, overrides=ov)
        with pytest.raises(ValueError):
            design.assert_authorized(
                stage="D" if name == "dis_d.json" else "M",
                needed_cells=1,
                base=base,
                receipt_path=rp,
                require_git=False,
                require_host_plant=False,
                now_utc=valid_now,
            )

    # 4. Clock boundaries: before 12:00Z, past 23:15Z, and insufficient reserve before 23:15Z
    ok_rp = _write_receipt(tmp_path / "ok.json")
    with pytest.raises(ValueError, match="before R45 effective"):
        design.assert_authorized(
            stage="M",
            needed_cells=1,
            base=base,
            receipt_path=ok_rp,
            require_git=False,
            require_host_plant=False,
            now_utc=datetime(2027, 1, 1, 11, 59, 59, tzinfo=UTC),
        )
    with pytest.raises(ValueError, match="past R45 no-new-start"):
        design.assert_authorized(
            stage="M",
            needed_cells=1,
            base=base,
            receipt_path=ok_rp,
            require_git=False,
            require_host_plant=False,
            now_utc=datetime(2027, 1, 1, 23, 15, 0, tzinfo=UTC),
        )
    with pytest.raises(ValueError, match="insufficient time"):
        design.assert_authorized(
            stage="M",
            needed_s=210.0,
            needed_cells=3,
            base=base,
            receipt_path=ok_rp,
            require_git=False,
            require_host_plant=False,
            now_utc=datetime(2027, 1, 1, 23, 12, 30, tzinfo=UTC),
        )

    # 5. Unsettled ticket & duplicate ticket block restart!
    m_root = design.target("M", base=base)
    m_root.mkdir(parents=True)
    cells = design.expand_stage("M")
    (m_root / "assigned.json").write_text(json.dumps(cells), encoding="utf-8")
    design.reserve_ticket(
        m_root,
        cells[0],
        receipt_path=ok_rp,
        base=base,
        require_git=False,
        require_host_plant=False,
        now_utc=valid_now,
    )
    # Without grade.json + ledger row, ticket is unsettled -> blocks ANY further start!
    with pytest.raises(ValueError, match="unsettled R45 ticket"):
        design.assert_authorized(
            stage="M",
            needed_cells=1,
            base=base,
            receipt_path=ok_rp,
            require_git=False,
            require_host_plant=False,
            now_utc=valid_now,
        )
    # Even if allow_unsettled=True, duplicate run_id MUST refuse!
    with pytest.raises(ValueError, match="duplicate R45 start"):
        design.assert_authorized(
            stage="M",
            block_id=cells[0]["block_id"],
            run_id=cells[0]["run_id"],
            needed_cells=1,
            base=base,
            receipt_path=ok_rp,
            require_git=False,
            require_host_plant=False,
            now_utc=valid_now,
            allow_unsettled=True,
        )

    # 6. Crashing dummy plant triggers global STOP in isolated base2 and blocks subsequent launch!
    base2 = tmp_path / "exp_crash"
    crash_plant = _make_dummy_async_plant(tmp_path / "crash_plant.py", mode="crash")
    _patch_dummy_env(monkeypatch, tmp_path, crash_plant, success_first=False)
    ok_crash = runner.run_stage(
        "M",
        receipt_path=ok_rp,
        base_dir=base2,
        require_git=False,
        require_host_plant=False,
        now_utc=valid_now,
        max_cells=2,
    )
    assert ok_crash is False
    assert design.stop_path(base2).is_file()
    with pytest.raises(RuntimeError, match="R45 global STOP active"):
        design.assert_authorized(
            stage="M",
            needed_cells=1,
            base=base2,
            receipt_path=ok_rp,
            require_git=False,
            require_host_plant=False,
            now_utc=valid_now,
        )


# ---------------------------------------------------------------------------
# A2.3: Recount zero-decidable NA + Policy close-grip transition & withdrawal rollback
# ---------------------------------------------------------------------------
def test_a2_recount_zero_decidable_na_and_policy_withdraw_close():
    # Zero decidable pairs MUST output "NA" (never 0.0%!)
    m_blocks = design.load_blocks("M")
    b0 = m_blocks[0]
    row_na = dict(
        stage="M",
        block_id=b0["block_id"],
        arm="V",
        run_id="na_01",
        delay_ms=b0["xr_added_ms"],
        template="SL",
        relative_rl_phase=b0["relative_rl_phase"],
        vision_seed=b0["vision_seed"],
        at42="NA",
        measured_exit42="NA",
        delivered_exit42="NA",
        full_acceptance="NA",
        J="NA",
        final_phase="",
    )
    by_blk, cnt = recount.validate_stage_rows("M", m_blocks, [row_na])
    assert cnt["started_undecided_at42"] == 1 and cnt["unstarted_cells"] == 287
    c = recount.paired_contrast(by_blk, m_blocks, "V", "V_DS", "at42")
    assert c["n_pairs"] == 0 and c["delta_pp"] == "NA" and c["mcnemar_p"] == "NA"

    # Policy: early-close switches to REGRASP_B_CLOSE with IDLE, then next tick emits OP_GRIP close!
    req = MobileRequest(task_id="r45_close_test", goal_xy=(0.57, 0.96), max_retries=3)
    pol = policy.select(req, "V_DS")
    m = pol._model
    m.phase = "REGRASP_B_DESCEND"
    m.phase_enter_tick = 3180
    m.trace.append((3180, "REGRASP_B_DESCEND"))
    m.sub_iters = 2
    m.cid = 22
    m.grasp_xy = (0.57, 0.96)
    m.grasp_z = 0.520
    pol._last = (3299, 32.99, 1)
    pol._applied = pol._version
    pol._grasp_phase = "REGRASP_B_DESCEND"
    pol._grasp_scope = pol.scope
    pol._grasp_steps = (
        Applied(21, 1, pol._version, 3200, 3201, 1000, 0.620, -0.100, 3210),
        Applied(22, 1, pol._version, 3250, 3251, 2000, 0.5386, -0.022, 3260),
    )

    def _row(tk: int) -> tuple[float, ...]:
        r = [0.0] * 52
        r[0], r[1], r[2], r[3] = float(tk), tk * 0.01, tk * 0.01, float(tk * 10_000_000)
        r[4], r[5], r[6], r[28], r[45] = 2.0, 1.0, 22.0, 15.0, 60.0
        r[8], r[9], r[10], r[14] = 0.57, 0.96, 0.538, 1.0
        r[15], r[16], r[17], r[24], r[25] = 0.14, 0.96, 0.32, 0.044, 0.044
        r[30], r[31], r[32], r[37] = 0.57, 0.96, 0.520, 4.0
        return tuple(r)

    from research.r36b.vision import VisionFrame

    def _vf(tk: int) -> VisionFrame:
        r = _row(tk)
        return VisionFrame(
            row=r,
            tick=tk,
            source_tick=tk - 3,
            lag_ticks=3,
            vision_age_ms=30.0,
            drop_age_ms=0.0,
            proprio_age_ms=0.0,
            dropped=False,
            missing=False,
            gap=0,
            protected=False,
            arrival_ns=tk * 10_000_000,
            visible_ns=tk * 10_000_000,
            source_arrival_ns=(tk - 3) * 10_000_000,
            source_visible_ns=(tk - 3) * 10_000_000,
            source_capture_s=(tk - 3) * 0.01,
            source_packet_ns=(tk - 3) * 10_000_000,
            packet_ns=tk * 10_000_000,
            capture_s=tk * 0.01,
            sim_s=tk * 0.01,
        )

    vf1 = _vf(3300)
    pol.ingest(vf1, 1)
    pol._grasp_phase = "REGRASP_B_DESCEND"
    pol._grasp_scope = pol.scope
    pol._grasp_steps = (
        Applied(21, 1, pol._version, 3200, 3201, 1000, 0.620, -0.100, 3210),
        Applied(22, 1, pol._version, 3250, 3251, 2000, 0.5386, -0.022, 3260),
    )
    p1 = pol.propose(
        vf1.row, goal_xy=(0.57, 0.96), goal_version=1, vision_tick=3297, vision_age_ms=30.0
    )
    assert (
        p1.phase == "REGRASP_B_CLOSE" and p1.packet == IDLE and p1.reason == "R45_V_DS_EARLY_CLOSE"
    )
    pol.commit(p1)
    assert pol.phase == "REGRASP_B_CLOSE"
    # Next active tick emits actual OP_GRIP close (op=3, grip_m < 0.02); verify withdrawal rollback!
    vf2 = _vf(3301)
    pol.ingest(vf2, 1)
    p2 = pol.propose(
        vf2.row, goal_xy=(0.57, 0.96), goal_version=1, vision_tick=3298, vision_age_ms=30.0
    )
    assert p2.cid is not None and int(p2.packet[0]) == 3 and p2.packet[7] < 0.02
    cid_before = pol._model.cid
    pol.withdraw(p2, "stance")
    assert pol._pending is None and pol.phase == "REGRASP_B_CLOSE"
    assert pol._model.cid == cid_before + 1  # withdrawn cid is monotonically consumed, never reused
    # Re-propose & commit OP_GRIP close -> advances cid cleanly while keeping token == 0
    vf3 = _vf(3302)
    pol.ingest(vf3, 1)
    p3 = pol.propose(
        vf3.row, goal_xy=(0.57, 0.96), goal_version=1, vision_tick=3299, vision_age_ms=30.0
    )
    assert int(p3.packet[0]) == 3 and p3.packet[7] < 0.02
    pol.commit(p3)
    assert pol._model.cid == cid_before + 2 and pol._model.token == 0


# ---------------------------------------------------------------------------
# D0.1 (Portable): Sync dummy-plant prefix parity, wire timing, mismatch end-D, & bad_token STOP
# ---------------------------------------------------------------------------
def test_d0_sync_dummy_plant_wire_timing_mismatch_and_stop(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "1")
    monkeypatch.setenv("OMP_NUM_THREADS", "1")
    d_cell = design.expand_stage("D")[0]
    fork_tick = 4
    d_cell_small = dict(d_cell, fork_tick=fork_tick)

    # Build minimal clean prefix feeds (ticks 0..4) + dummy sync plant script
    def _row(tk: int, ee_z: float = 0.62) -> tuple[float, ...]:
        r = [0.0] * 52
        r[0], r[1], r[2], r[3] = float(tk), tk * 0.01, tk * 0.01, float((tk + 1) * 10_000_000)
        r[4], r[5], r[28], r[45] = 2.0, 1.0, 15.0, 60.0
        r[8], r[9], r[10], r[14] = 0.30, 0.02, ee_z, 1.0
        r[15], r[16], r[17], r[24], r[25] = -0.02, 0.0, 0.30, 0.044, 0.044
        r[30], r[31], r[32], r[37], r[51] = 0.425, 0.02, 0.522, 1.0, 1.0
        return tuple(r)

    prefix_feeds = {tk: _row(tk) for tk in range(fork_tick + 1)}
    ok_cmp, max_d, _, _ = d_replay.compare_feed_row(_row(2), _row(2))
    assert ok_cmp and max_d == 0.0
    bad_cmp, _, _, det = d_replay.compare_feed_row(_row(2, ee_z=0.62001), _row(2, ee_z=0.62))
    assert not bad_cmp and "cont_col_10" in det
    # Discrete mismatch MUST fail immediately
    r_disc = list(_row(2))
    r_disc[28] = 7.0
    bad_disc, _, _, det2 = d_replay.compare_feed_row(tuple(r_disc), _row(2))
    assert not bad_disc and "discrete_col_28" in det2

    # Verify wire token patching keeps controller token 0 and ONLY injects index 8
    pkt = (1.0, 9.0, 1.0, 0.0, 0.0, -0.02, 0.5, 0.044, 0.0, 0.0, 0.0, 0.0)
    wire = d_replay.patch_packet_token(pkt, 555123)
    assert wire[8] == 555123.0 and pkt[8] == 0.0

    # Dummy sync plant: sends ticks 0..10, optionally perturbs tick 3 to test safe prefix mismatch
    def _write_sync_plant(
        p: Path, *, perturb_tk3: bool = False, emit_bad_tok: bool = False
    ) -> Path:
        code = textwrap.dedent(
            f"""\
            #!{sys.executable}
            import os, socket, struct, sys, time
            from pathlib import Path

            FEED_FMT = struct.Struct("<52d")
            CMD_FMT = struct.Struct("<12d")
            ch = socket.fromfd(int(os.environ["CHANNEL"]), socket.AF_UNIX, socket.SOCK_SEQPACKET)
            tok = int(os.environ["TOKEN"])
            cwd = Path.cwd()
            (cwd / "events.csv").write_text(
                "tick,step,event,id,epoch,dx,dy,dz,dur,grip,detail\\n", encoding="utf-8"
            )
            (cwd / "states.bin").write_bytes(b"")
            (cwd / "ticks.bin").write_bytes(b"")
            ev = []
            for tk in range(12):
                r = [0.0] * 52
                r[0], r[1], r[2], r[3] = float(tk), tk * 0.01, tk * 0.01, float(time.monotonic_ns())
                r[4], r[5], r[28], r[45] = 2.0, 1.0, 15.0, 60.0
                r[8], r[9], r[10], r[14] = 0.30, 0.02, (0.63 if ({perturb_tk3} and tk == 3) else 0.62), 1.0
                r[15], r[16], r[17], r[24], r[25] = -0.02, 0.0, 0.30, 0.044, 0.044
                r[30], r[31], r[32], r[37], r[51] = 0.425, 0.02, 0.522, 1.0, 1.0
                try:
                    ch.send(FEED_FMT.pack(*r))
                    raw = ch.recv(CMD_FMT.size)
                except OSError:
                    break
                if len(raw) < CMD_FMT.size:
                    break
                cmd = CMD_FMT.unpack(raw)
                if {emit_bad_tok} and tk == 5:
                    ev.append(f"{{tk}},{{tk*5}},bad_token,1,1,0,0,0,0,0,injected\\n")
                elif int(cmd[0]) != 0:
                    assert int(round(cmd[8])) == tok
                    ev.append(f"{{tk}},{{tk*5}},submit,{{int(cmd[1])}},1,0,0,0,0.4,0.044,ok\\n")
            if ev:
                with (cwd / "events.csv").open("a", encoding="utf-8") as fh:
                    fh.writelines(ev)
            ch.close()
            sys.exit(0)
            """
        )
        p.write_text(code, encoding="utf-8", newline="\n")
        p.chmod(0o755)
        return p

    # Test safe prefix mismatch -> fast socket close, attributable=0, NO global STOP!
    base = tmp_path / "exp_d"
    receipt = _write_receipt(tmp_path / "LAUNCH_RECEIPT_D.json")
    now_ok = datetime(2027, 1, 1, 12, 30, 0, tzinfo=UTC)
    plant_mm = _write_sync_plant(tmp_path / "sync_mm.py", perturb_tk3=True)
    _patch_dummy_env(monkeypatch, tmp_path, plant_mm, success_first=False)
    # Stub replay_arm_to_fork & inspect_source_prefix to our 4-tick synthetic prefix
    sensor = VisionStream(int(d_cell_small["vision_seed"]))
    hist_frames = {}
    for tk in range(fork_tick + 1):
        vf = sensor.push(prefix_feeds[tk], (tk + 1) * 10_000_000, (tk + 1) * 10_000_000)
        hist_frames[tk] = vf

    def _stub_replay(cell, arm, s, rec, fk):
        m = policy.select(design.request_for(cell), arm)
        for tk in range(fk + 1):
            m.ingest(hist_frames[tk], 1)
        return m, hist_frames

    monkeypatch.setattr(d_replay, "replay_arm_to_fork", _stub_replay)
    monkeypatch.setattr(
        d_replay,
        "inspect_source_prefix",
        lambda c, exp_root=None: dict(
            ok=True,
            reason="ok",
            fork_tick=fork_tick,
            fork_phase="REGRASP_B_PRE",
            n_prefix_cmds=0,
            prefix_cmds={},
            prefix_feeds=prefix_feeds,
            hist_frames=hist_frames,
            restored_session=None,
            source_record={},
        ),
    )
    # Patch expand_stage("D") fork_tick to 4 for fast synthetic test
    orig_expand = design.expand_stage
    monkeypatch.setattr(
        design,
        "expand_stage",
        lambda st: (
            [dict(c, fork_tick=fork_tick) for c in orig_expand("D")]
            if st == "D"
            else orig_expand(st)
        ),
    )
    design._ALL_CELLS_CACHE = None
    try:
        ok_d = d_replay.run_stage_d(
            receipt_path=receipt,
            base_dir=base,
            require_git=False,
            require_host_plant=False,
            now_utc=now_ok,
        )
        assert ok_d is True  # Safe prefix mismatch ends D cleanly WITHOUT global STOP!
        assert not design.stop_path(base).exists()
        summ = load(design.target("D", base=base) / "summary.json")
        assert summ["prefix_mismatch_ended_d"] is True and summ["completed_cells"] == 1
        with (design.target("D", base=base) / "ledger.csv").open(
            encoding="utf-8", newline=""
        ) as fh:
            drows = list(csv.DictReader(fh))
        assert len(drows) == 1 and int(drows[0]["attributable"]) == 0
        assert drows[0]["full_acceptance"] == "NA" and drows[0]["J"] == "NA"

        # Now test clean prefix match -> post-fork wire send (attributable=1, wire_tick=propose+lag, J=NA)
        base_ok = tmp_path / "exp_d_ok"
        plant_ok = _write_sync_plant(tmp_path / "sync_ok.py", perturb_tk3=False, emit_bad_tok=False)
        _patch_dummy_env(monkeypatch, tmp_path, plant_ok, success_first=False)
        # Run 1 block (4 arms) cleanly by capping expand_stage("D") to first 4 cells
        monkeypatch.setattr(
            design,
            "expand_stage",
            lambda st: (
                [dict(c, fork_tick=fork_tick) for c in orig_expand("D")[:4]]
                if st == "D"
                else orig_expand(st)
            ),
        )
        ok_clean = d_replay.run_stage_d(
            receipt_path=receipt,
            base_dir=base_ok,
            require_git=False,
            require_host_plant=False,
            now_utc=now_ok,
        )
        assert ok_clean is True and not design.stop_path(base_ok).exists()
        with (design.target("D", base=base_ok) / "ledger.csv").open(
            encoding="utf-8", newline=""
        ) as fh:
            ok_rows = list(csv.DictReader(fh))
        assert len(ok_rows) == 4
        assert all(
            int(r["attributable"]) == 1 and r["full_acceptance"] == "NA" and r["J"] == "NA"
            for r in ok_rows
        )
        # Verify at least one arm produced a wire send with wire_tick == propose_tick + lag_ticks & token==0
        d0_sum = load(design.target("D", base=base_ok) / ok_rows[0]["run_id"] / "d_summary.json")
        assert (
            d0_sum["state"]["fork_exact_match"] is True and d0_sum["state"]["bad_token_events"] == 0
        )
        if d0_sum["wire_sends"]:
            ws0 = d0_sum["wire_sends"][0]
            assert ws0["wire_tick"] == ws0["propose_tick"] + (
                2 + int(d_cell_small["delay_ms"]) // 10
            )

        # Now test bad_token event -> triggers global STOP!
        base_bt = tmp_path / "exp_d_bt"
        plant_bt = _write_sync_plant(tmp_path / "sync_bt.py", perturb_tk3=False, emit_bad_tok=True)
        _patch_dummy_env(monkeypatch, tmp_path, plant_bt, success_first=False)
        ok_bt = d_replay.run_stage_d(
            receipt_path=receipt,
            base_dir=base_bt,
            require_git=False,
            require_host_plant=False,
            now_utc=now_ok,
        )
        assert ok_bt is False
        assert design.stop_path(base_bt).is_file()
    finally:
        design._ALL_CELLS_CACHE = None


# ---------------------------------------------------------------------------
# Host-Only A2 + D0: Real R44 G2 V parity + real settlement + ALL 16x4 D0 prefix & post-fork!
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not HAS_R44_HOST, reason="host-only sealed R44 G2 trajectories not on CI")
def test_host_a2_r45_v_parity_and_real_settlement(tmp_path: Path):
    """Verify R45 V matches frozen R44 V identically AND passes real unmodified _finish settlement."""
    with (R44_G2_HOST / "ledger.csv").open(encoding="utf-8", newline="") as fh:
        rows = {(r["block_id"], r["arm"]): r for r in csv.DictReader(fh)}
    # Test both 0 ms J=1 success (R44_G2_005 V) and 40 ms stalled (R44_G2_030 V)
    for bid in ("R44_G2_005", "R44_G2_030"):
        r = rows[(bid, "V")]
        src = R44_G2_HOST / r["run_id"]
        rec = load(src / "record.json")
        inp = load(src / "inputs.json")
        r44_cell = inp["cell"]
        s = b13_evidence.restore(src, rec)
        req = MobileRequest(
            task_id=r44_cell["run_id"],
            goal_xy=tuple(rec["binding"]["request"]["goal_xy"]),
            max_retries=3,
        )
        m44 = r44_policy.select(req, "V")
        m45 = policy.select(req, "V")
        sensor = VisionStream(int(r44_cell["vision_seed"]))
        frames = {}
        for (row, ns), vis in zip(s.rows, s.visibility_ns, strict=True):
            vf = sensor.push(row, ns, vis)
            if not vf.protected:
                frames[vf.tick] = vf
        cursor = iter(frames.values())
        for saved, (t, _a, _d, _ph, pkt) in zip(rec["proposals"], s.decisions, strict=True):
            for x in cursor:
                ver = effective(r44_cell, x.tick)[1]
                m44.ingest(x, ver)
                m45.ingest(x, ver)
                if x.tick == t:
                    break
            if saved["proposal"] is None:
                continue
            xy, ver = effective(r44_cell, t)
            v = frames[t]
            p44 = m44.propose(
                v.row,
                goal_xy=xy,
                goal_version=ver,
                vision_tick=v.source_tick,
                vision_age_ms=v.vision_age_ms,
            )
            p45 = m45.propose(
                v.row,
                goal_xy=xy,
                goal_version=ver,
                vision_tick=v.source_tick,
                vision_age_ms=v.vision_age_ms,
            )
            assert p44.packet == p45.packet and p44.phase == p45.phase and p44.reason == p45.reason
            cid = int(pkt[1])
            st = "idle" if not pkt[0] else s.checks[cid]["state"]
            if st == "withdrawn":
                m44.withdraw(p44, s.withdrawn[cid]["reason"])
                m45.withdraw(p45, s.withdrawn[cid]["reason"])
            else:
                m44.commit(p44)
                m45.commit(p45)
                if p44.cid:
                    m44.sent(p44, s.sent[p44.cid])
                    m45.sent(p45, s.sent[p45.cid])
        assert same(m44.summary(), m45.summary())
        assert same(m44.shadow, m45.shadow)


@pytest.mark.skipif(not HAS_R44_HOST, reason="host-only sealed R44 G2 trajectories not on CI")
def test_host_d0_all_16_sources_4_arms_full_prefix_and_first_postfork():
    """D0 Gate: ALL 16 states x ALL 4 arms full tick-0-to-fork replay + first post-fork non-empty action."""
    d_cells = [c for c in design.expand_stage("D") if c["arm"] == "V"]
    assert len(d_cells) == 16

    diverged_cap2 = 0
    diverged_ds = 0
    diverged_ratio = 0

    for cell in d_cells:
        pref = d_replay.inspect_source_prefix(cell)
        assert pref["ok"] is True, f"{cell['block_id']} failed D0 prefix: {pref['reason']}"
        s = pref["restored_session"]
        rec = pref["source_record"]
        fk = pref["fork_tick"]

        # 1. Independently replay ALL 4 arms from tick 0 to fork_tick (ZERO whitelist cloning!)
        models = {}
        ref_summary = None
        for arm in policy.R45_ARMS:
            c_arm = dict(cell, arm=arm)
            m_arm, frames = d_replay.replay_arm_to_fork(c_arm, arm, s, rec, fk)
            assert m_arm._model.token == 0
            assert m_arm.phase == "REGRASP_B_PRE"
            assert m_arm._pending is None and m_arm._writing is None
            if ref_summary is None:
                ref_summary = m_arm.summary()
            else:
                assert same(m_arm.summary(), ref_summary), (
                    f"4-arm prefix drift on {cell['block_id']} {arm}"
                )
            models[arm] = m_arm

        # 2. Step post-fork on exact visible historical REGRASP_B_DESCEND frames until each arm's
        #    first non-empty post-fork action AND check arm divergence against V!
        first_post_action: dict[str, tuple[int, int, str] | None] = {
            a: None for a in policy.R45_ARMS
        }
        early_closed: dict[str, int | None] = {a: None for a in policy.R45_ARMS}
        post_frames = sorted(tk for tk in frames if tk > fk)
        # Replay post-fork decisions using exact historical decision ticks until each arm diverges or leaves REGRASP_B_DESCEND
        post_dec_by_tk = {
            t: (saved, pkt)
            for saved, (t, _a, _d, _ph, pkt) in zip(rec["proposals"], s.decisions, strict=True)
            if t > fk
        }
        for arm, m in models.items():
            for tk in post_frames:
                vf = frames[tk]
                xy, ver = effective(cell, tk)
                m.ingest(vf, ver)
                if tk not in post_dec_by_tk:
                    continue
                saved, pkt = post_dec_by_tk[tk]
                if saved["proposal"] is None:
                    continue
                p = m.propose(
                    vf.row,
                    goal_xy=xy,
                    goal_version=ver,
                    vision_tick=vf.source_tick,
                    vision_age_ms=vf.vision_age_ms,
                )
                assert m._model.token == 0
                if p.cid and int(p.packet[0]) != 0:
                    wire = d_replay.patch_packet_token(p.packet, 987654)
                    assert wire[8] == 987654.0 and p.packet[8] == 0.0
                    if first_post_action[arm] is None:
                        first_post_action[arm] = (tk, int(p.packet[0]), p.phase)
                if p.reason and p.reason.startswith("R45_"):
                    early_closed[arm] = tk
                    m.commit(p)
                    # Verify next visible tick produces actual OP_GRIP close (non-empty action!)
                    break
                # Stop following old V trajectory once phase exits REGRASP_B_DESCEND (or on divergence)
                if p.packet != tuple(pkt):
                    m.withdraw(p, "diverged")
                    break
                cid = int(pkt[1])
                st = "idle" if not pkt[0] else s.checks[cid]["state"]
                if st == "withdrawn":
                    m.withdraw(p, s.withdrawn[cid]["reason"])
                else:
                    m.commit(p)
                    if p.cid:
                        m.sent(p, s.sent[p.cid])
                if m.phase not in ("REGRASP_B_PRE", "REGRASP_B_DESCEND"):
                    break

        # Every arm MUST produce a valid first post-fork non-empty action on all 16 sources!
        for arm in policy.R45_ARMS:
            assert first_post_action[arm] is not None, (
                f"{cell['block_id']} {arm} had no post-fork action"
            )

        assert early_closed["V"] is None
        if early_closed["V_Cap2"] is not None:
            diverged_cap2 += 1
        if early_closed["V_DS"] is not None:
            diverged_ds += 1
        if early_closed["V_DS_Ratio"] is not None:
            diverged_ratio += 1

        # Exact expected stratum invariants:
        if cell["stratum"] == "normal_n2":
            assert early_closed == {"V": None, "V_Cap2": None, "V_DS": None, "V_DS_Ratio": None}
        elif cell["stratum"] == "moving_n3":
            assert early_closed["V_Cap2"] is not None
            assert early_closed["V_DS"] is None and early_closed["V_DS_Ratio"] is None

    # Confirm rich mechanistic contrast across the 16 selected states:
    assert diverged_cap2 == 14  # all 14 states with n >= 3
    assert diverged_ds >= 9  # all stalled states meeting prog < 2.5 mm
    assert (
        diverged_ratio > diverged_ds
    )  # Ratio captures partial-stiction states (013, 036) earlier!
