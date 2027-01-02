"""A7.0 strict read-only verifier for the 12 sealed R46-A7 sources (ZERO writes to source dirs).

Inverts all three audit_r46a7 counterexamples:
  1. Exact IEEE-754 `<12d` binary byte comparison (never `:.9g` formatted floats).
  2. Real terminal EOF verification bound to hashes.json, termination.json exit code,
     durable SQLite journal, markers/tail coverage, and last visible frame (never
     `len(feeds)>0 and len(proposals)>0`).
  3. Whole-frame binary decoding rejecting any trailing partial bytes or non-finite values.

Reconstructs proposal order from independent `decisions.csv` + `policy.bin` + `sent` / `withdrawn`
+ `events.csv` receipts, enforces unique disposition per proposal, classifies every non-decision
FEED tick, verifies 3-way (`V` == `LIFT_handoff` == sealed `policy.bin`) full-episode exact
binary parity on both negative controls (`S_11`, `S_12`), and strictly separates offline clip tick
`f` from full source EOF.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import struct
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from research.r35b import b13_evidence, judge
from research.r35b.b2.intake import digest, load, same
from research.r36b import evidence
from research.r36b.allocation import goal_history
from research.r36b.vision import VisionStream
from research.r37 import join as r37_join
from research.r37.terminal import link_event, prefix_terminal
from research.r38 import tail
from research.r46a_relift.policy_a62 import R46A6ReliftPolicy
from research.r46a_relift.shadow_a62 import _effective_goal
from rua.harness.mobile import IDLE, MobileRequest

from . import config

FEED_BIN_FMT = struct.Struct("<52dQ")
CMD_BIN_FMT = struct.Struct("<12d")
STATE_BIN_FMT = struct.Struct("<64d")
TICK_BIN_FMT = struct.Struct("<24d")

EVIDENCE_LEVEL = "host_sealed_archive_plus_plant_receipts_no_independent_wire_pcap"


@dataclass(frozen=True)
class StrictDecisionMeta:
    """Logical decision metadata, separated from wire transport bytes."""

    tick: int
    phase: str
    state: str
    reason: str
    decision_ns: int
    arrival_ns: int

    def canonical_bytes(self) -> bytes:
        return (
            f"{self.tick}|{self.phase}|{self.state}|{self.reason}|"
            f"{self.decision_ns}|{self.arrival_ns}"
        ).encode()


@dataclass(frozen=True)
class StrictWirePayload:
    """Exact IEEE-754 `<12d` wire payload bytes (zero float-string rounding)."""

    op: int
    cid: int | None
    epoch: int
    raw_bytes_96: bytes

    @classmethod
    def from_packet(cls, packet: tuple[float, ...] | list[float]) -> StrictWirePayload:
        if len(packet) != 12:
            raise ValueError(f"expected 12-double packet, got {len(packet)}")
        vals = tuple(float(v) for v in packet)
        if not all(math.isfinite(v) for v in vals):
            raise ValueError("non-finite double in packet")
        op = int(round(vals[0]))
        cid = None if op == 0 else int(round(vals[1]))
        epoch = int(round(vals[2]))
        return cls(op=op, cid=cid, epoch=epoch, raw_bytes_96=CMD_BIN_FMT.pack(*vals))

    def exact_hex(self) -> str:
        return self.raw_bytes_96.hex()


@dataclass(frozen=True)
class StrictRecord:
    """Combined logical + exact binary wire record with separated digests."""

    meta: StrictDecisionMeta
    wire: StrictWirePayload

    def wire_key(self) -> bytes:
        # Strict transport identity: tick + exact 96-byte IEEE-754 `<12d` payload
        return struct.pack("<q", self.meta.tick) + self.wire.raw_bytes_96

    def logical_key(self) -> bytes:
        return self.meta.canonical_bytes() + b"|" + self.wire.raw_bytes_96


@dataclass(frozen=True)
class TerminalEvidence:
    """Real source-archive terminal classification (never inferred from non-empty arrays)."""

    eof_class: (
        str  # normal_end | protective_end | interrupted | missing_evidence | incomplete_no_terminal
    )
    ok: bool
    exit_code: int | None
    terminal_cause: str | None
    terminal_ns: int | None
    last_visible_ns: int | None
    export_ns: int | None
    detail: str


def read_exact_frames(path: Path, fmt: struct.Struct) -> list[tuple[Any, ...]]:
    """Decode binary fixed-width records; reject partial trailing bytes or non-finite values."""
    data = path.read_bytes()
    if len(data) == 0:
        raise ValueError(f"empty binary file: {path.name}")
    rem = len(data) % fmt.size
    if rem != 0:
        raise ValueError(f"partial trailing bytes ({rem} B) in {path.name}")
    rows = list(fmt.iter_unpack(data))
    for idx, row in enumerate(rows):
        for val in row:
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError(f"non-finite float in {path.name} row {idx}")
    return rows


def decode_exact_bytes(
    data: bytes, fmt: struct.Struct, label: str = "stream"
) -> list[tuple[Any, ...]]:
    """In-memory whole-frame decoder for unit/counterexample tests and live buffers."""
    if len(data) == 0:
        raise ValueError(f"empty binary {label}")
    rem = len(data) % fmt.size
    if rem != 0:
        raise ValueError(f"partial trailing bytes ({rem} B) in {label}")
    rows = list(fmt.iter_unpack(data))
    for idx, row in enumerate(rows):
        for val in row:
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError(f"non-finite float in {label} row {idx}")
    return rows


def strict_stream_digests(records: list[StrictRecord]) -> tuple[str, str]:
    """Return (wire_sha256, full_logical_and_wire_sha256) using exact `<12d` binary bytes."""
    h_wire = hashlib.sha256()
    h_full = hashlib.sha256()
    for rec in records:
        h_wire.update(rec.wire_key())
        h_wire.update(b"\n")
        h_full.update(rec.logical_key())
        h_full.update(b"\n")
    return h_wire.hexdigest(), h_full.hexdigest()


def verify_strict_stream_pair(
    reference: list[StrictRecord],
    candidate: list[StrictRecord],
    terminal: TerminalEvidence,
) -> tuple[bool, str, int | None]:
    """Strict ordered verifier: exact IEEE-754 `<12d` wire bytes + logical metadata + real terminal."""
    if not terminal.ok:
        return False, f"terminal_invalid:{terminal.eof_class}:{terminal.detail}", None
    n_min = min(len(reference), len(candidate))
    for idx in range(n_min):
        r, c = reference[idx], candidate[idx]
        if r.meta.tick != c.meta.tick:
            return False, f"tick_mismatch_idx_{idx}:{r.meta.tick}!={c.meta.tick}", idx
        if r.wire.raw_bytes_96 != c.wire.raw_bytes_96:
            return False, f"wire_12d_bit_mismatch_idx_{idx}_tick_{r.meta.tick}", idx
        if (r.meta.phase, r.meta.state, r.meta.reason) != (
            c.meta.phase,
            c.meta.state,
            c.meta.reason,
        ):
            return False, f"meta_mismatch_idx_{idx}_tick_{r.meta.tick}", idx
    if len(reference) != len(candidate):
        return (
            False,
            f"length_mismatch:ref={len(reference)},cand={len(candidate)}",
            n_min,
        )
    return True, "ok_exact_12d_and_terminal", None


def classify_terminal_from_fields(
    *,
    has_terminal_record: bool,
    exit_code: int | None,
    terminal_cause: str | None,
    terminal_ns: int | None,
    last_visible_ns: int | None,
    export_ns: int | None,
    markers_ended: bool,
    protective_stop: bool,
    tail_verified: bool,
    hashes_ok: bool,
) -> TerminalEvidence:
    """Pure terminal classifier usable both on real sealed archives and synthetic counterexamples."""
    if not hashes_ok:
        return TerminalEvidence(
            "missing_evidence",
            False,
            exit_code,
            terminal_cause,
            terminal_ns,
            last_visible_ns,
            export_ns,
            "hashes_incomplete_or_mismatch",
        )
    if (
        not has_terminal_record
        or exit_code is None
        or terminal_ns is None
        or last_visible_ns is None
        or export_ns is None
    ):
        return TerminalEvidence(
            "incomplete_no_terminal",
            False,
            exit_code,
            terminal_cause,
            terminal_ns,
            last_visible_ns,
            export_ns,
            "missing_terminal_record_or_timestamps",
        )
    if not (export_ns >= terminal_ns >= last_visible_ns):
        return TerminalEvidence(
            "missing_evidence",
            False,
            exit_code,
            terminal_cause,
            terminal_ns,
            last_visible_ns,
            export_ns,
            "terminal_ns_not_bound_to_last_visible_frame",
        )
    if protective_stop:
        ok = exit_code in (0, 2) and tail_verified
        return TerminalEvidence(
            "protective_end" if ok else "interrupted",
            ok,
            exit_code,
            terminal_cause,
            terminal_ns,
            last_visible_ns,
            export_ns,
            "protective_stop_verified" if ok else "protective_stop_unverified",
        )
    if exit_code == 0 and markers_ended and terminal_cause == "EOFError" and tail_verified:
        return TerminalEvidence(
            "normal_end",
            True,
            exit_code,
            terminal_cause,
            terminal_ns,
            last_visible_ns,
            export_ns,
            "normal_eof_verified",
        )
    return TerminalEvidence(
        "interrupted",
        False,
        exit_code,
        terminal_cause,
        terminal_ns,
        last_visible_ns,
        export_ns,
        f"exit={exit_code},ended={markers_ended},cause={terminal_cause},tail={tail_verified}",
    )


def _verify_hashes_readonly(folder: Path) -> tuple[bool, int, str]:
    hp = folder / "hashes.json"
    if not hp.is_file() or hp.is_symlink():
        return False, 0, "missing_hashes_json"
    hashes = load(hp)
    required = {
        "events.csv",
        "markers.csv",
        "states.bin",
        "ticks.bin",
        "feed.bin",
        "decisions.csv",
        "policy.bin",
        "inputs.json",
        "disturbances.txt",
        "gate_evidence.json",
        "receipts.sqlite",
        "record.json",
        "physical.json",
        "termination.json",
    }
    missing = sorted(required - set(hashes.keys()))
    if missing:
        return False, len(hashes), f"missing_hash_entries:{missing}"
    for name, expected in hashes.items():
        if Path(name).name != name:
            return False, len(hashes), f"bad_hash_name:{name}"
        fp = folder / name
        if not fp.is_file() or fp.is_symlink():
            return False, len(hashes), f"missing_file:{name}"
        if digest(fp) != expected:
            return False, len(hashes), f"sha_mismatch:{name}"
    return True, len(hashes), "ok"


def verify_one_source(
    cand: dict[str, str],
    a6_prefix_row: dict[str, str],
    exp_root: Path,
) -> dict[str, Any]:
    """Full strict read-only audit of one sealed R44 G2 or R45 M source (ZERO writes to folder)."""
    split = cand["split"]
    rid = cand["run_id"]
    bid = cand["block_id"]
    f = int(cand["fork_tick"])
    is_neg = int(cand["vote_handoff"]) == 0
    folder = config.source_folder(exp_root, split, rid)

    hashes_ok, n_hashed, hashes_detail = _verify_hashes_readonly(folder)
    inputs = load(folder / "inputs.json")
    cell = inputs["cell"]
    rec = load(folder / "record.json")
    phys = load(folder / "physical.json")
    term_json = load(folder / "termination.json")

    origin = int(cell["origin_step"])
    phase = int(cell["phase"])
    tpl = str(cell["template"])
    vseed = int(cell["vision_seed"])
    exit_code = int(term_json["exit_code"])

    # 1. Exact whole-frame binary reads (rejects any partial trailing byte or non-finite double)
    feed_rows = read_exact_frames(folder / "feed.bin", FEED_BIN_FMT)
    policy_rows = read_exact_frames(folder / "policy.bin", CMD_BIN_FMT)
    state_rows = read_exact_frames(folder / "states.bin", STATE_BIN_FMT)
    tick_rows = read_exact_frames(folder / "ticks.bin", TICK_BIN_FMT)

    # 2. Restore public runtime session & durable SQLite journal (pure read-only)
    s = b13_evidence.restore(folder, rec)
    durable_ok = True
    durable_detail = "ok"
    try:
        evidence.durable(folder, s)
    except Exception as exc:
        durable_ok = False
        durable_detail = f"{type(exc).__name__}:{exc}"

    # 3. Markers, terminal linkage, tail.audit & command_chain (pure read-only!)
    recorded_origin, hold_step, stops, ended, marks = judge._markers(folder)
    stamp = prefix_terminal(s, rec, origin)
    link_ok = True
    link_detail = "ok"
    try:
        link_event(folder, phys, stamp, s, exit_code)
    except Exception as exc:
        link_ok = False
        link_detail = f"{type(exc).__name__}:{exc}"

    tail_ok = False
    cmd_chain_ok = False
    cmd_chain_count = 0
    tail_detail = "unverified"
    cmd_detail = "unverified"
    try:
        if stamp is not None:
            _aud, cmds = r37_join.protective_prefix(folder, s, cell, stamp)
            tail_ok = True
            cmd_chain_ok = True
            cmd_chain_count = len(cmds)
            tail_detail = "protective_prefix_ok"
            cmd_detail = "protective_prefix_ok"
        else:
            aud = tail.audit(folder, phase=phase, origin=origin)
            tail_ok = bool(aud["status"] == "verified" and aud["fields_verified"] is True)
            tail_detail = str(aud["status"])
            cmds = evidence.command_chain(folder, s, origin, phase=phase)
            cmd_chain_ok = True
            cmd_chain_count = len(cmds)
            cmd_detail = "ok"
    except Exception as exc:
        tail_detail = f"{type(exc).__name__}:{exc}"
        cmd_detail = tail_detail

    term_ev = classify_terminal_from_fields(
        has_terminal_record=(folder / "termination.json").is_file()
        and term_json.get("physical") == digest(folder / "physical.json"),
        exit_code=exit_code,
        terminal_cause=getattr(s, "terminal_cause", None),
        terminal_ns=getattr(s, "terminal_ns", None),
        last_visible_ns=s.visibility_ns[-1] if s.visibility_ns else None,
        export_ns=rec.get("export_ns"),
        markers_ended=bool(ended and recorded_origin == origin),
        protective_stop=bool(stops or stamp is not None),
        tail_verified=bool(tail_ok and link_ok and durable_ok),
        hashes_ok=hashes_ok,
    )

    # 4. Independent ordered reconstruction from decisions.csv + policy.bin + record["proposals"]
    if len(s.decisions) != len(rec["proposals"]) or len(policy_rows) != len(s.decisions):
        raise ValueError(
            f"decision/proposal/policy length mismatch: "
            f"{len(s.decisions)}/{len(rec['proposals'])}/{len(policy_rows)}"
        )

    sensor = VisionStream(vseed)
    frames: dict[int, Any] = {}
    protected_ticks: set[int] = set()
    for (row, arr_ns), vis_ns in zip(s.rows, s.visibility_ns, strict=True):
        vf = sensor.push(row, arr_ns, vis_ns)
        if vf.protected:
            protected_ticks.add(vf.tick)
        else:
            frames[vf.tick] = vf

    # Verify exact sequence, unique disposition, zero duplicate CIDs, and no silent frame skips
    decision_ticks: list[int] = []
    seen_cids: set[int] = set()
    null_proposal_ticks: list[int] = []
    disposition_counts: Counter[str] = Counter()
    in_flight_crossing_f: list[int] = []

    ev_rows = list(csv.DictReader((folder / "events.csv").open(encoding="utf-8", newline="")))
    ev_by_cid = {int(er["id"]): er for er in ev_rows}

    req = MobileRequest(task_id=rid, goal_xy=goal_history(tpl)[0][1], max_retries=3)
    pol_v = R46A6ReliftPolicy(req, "V")
    pol_lh = R46A6ReliftPolicy(req, "LIFT_handoff")

    f_vals = list(frames.values())
    cur_idx = 0

    sealed_pre: list[StrictRecord] = []
    v_pre: list[StrictRecord] = []
    lh_pre: list[StrictRecord] = []

    # Full-episode 3-way streams for negative controls (V vs LIFT_handoff vs sealed policy.bin)
    sealed_full: list[StrictRecord] = []
    v_full: list[StrictRecord] = []
    lh_full: list[StrictRecord] = []

    fork_v_wire: StrictWirePayload | None = None
    fork_lh_wire: StrictWirePayload | None = None
    fork_sealed_wire: StrictWirePayload | None = None
    fork_lh_phase: str | None = None
    fork_zero_pollution_ok = False
    first_diff = "NONE"

    released = False
    frozen = False
    prev_t = -1

    for saved, (t, arr_ns, dec_ns, ph, bin_pkt) in zip(rec["proposals"], s.decisions, strict=True):
        if t < prev_t:
            raise ValueError(f"out_of_order_decision_tick:{t}<{prev_t}")
        prev_t = t
        if t not in frames:
            raise ValueError(f"decision_tick_missing_from_feed:{t}")
        decision_ticks.append(t)

        # Verify record["proposals"][idx]["packet"] is bit-identical to binary policy.bin `<12d`!
        saved_wire = StrictWirePayload.from_packet(saved["packet"])
        bin_wire = StrictWirePayload.from_packet(bin_pkt)
        if saved_wire.raw_bytes_96 != bin_wire.raw_bytes_96:
            raise ValueError(f"proposal_vs_policy_bin_12d_mismatch_at_tick:{t}")

        st_name = str(saved["state"])
        disposition_counts[st_name] += 1
        if st_name not in ("idle", "sent", "withdrawn", "unresolved"):
            raise ValueError(f"unknown_disposition:{st_name}")

        if bin_wire.cid is not None:
            if bin_wire.cid in seen_cids:
                raise ValueError(f"duplicate_cid:{bin_wire.cid}")
            seen_cids.add(bin_wire.cid)
            # Check in-flight sent commands crossing fork boundary f
            if st_name == "sent" and t < f:
                er = ev_by_cid.get(bin_wire.cid)
                if er is None or int(er["tick"]) >= f:
                    in_flight_crossing_f.append(bin_wire.cid)

        # Reason string for logical metadata
        if st_name == "withdrawn":
            reason_s = str(
                saved.get("reason")
                or (s.withdrawn.get(bin_wire.cid or -1) or {}).get("reason")
                or "withdrawn"
            )
        else:
            reason_s = str(saved.get("reason") or "")

        s_rec = StrictRecord(
            meta=StrictDecisionMeta(t, str(ph), st_name, reason_s, int(dec_ns), int(arr_ns)),
            wire=bin_wire,
        )

        if saved.get("proposal") is None:
            null_proposal_ticks.append(t)
            # Explicit native terminal OP_RELEASE or post-release idle record (never silently skipped)
            if bin_wire.op == 4 and st_name == "sent":
                released = True
            if t < f:
                sealed_pre.append(s_rec)
                v_pre.append(s_rec)
                lh_pre.append(s_rec)
            if is_neg:
                sealed_full.append(s_rec)
                v_full.append(s_rec)
                lh_full.append(s_rec)
            continue

        if released or frozen:
            if is_neg:
                sealed_full.append(s_rec)
                v_full.append(s_rec)
                lh_full.append(s_rec)
            continue

        # Only replay both models for t <= f on triggered runs, or ALL ticks on negative controls
        # (All ticks > f still pass exact tick-order, policy.bin <12d, disposition & CID checks above!)
        if not is_neg and t > f:
            continue

        # Ingest ALL frames up to & including t
        vf = frames[t]
        while cur_idx < len(f_vals) and f_vals[cur_idx].tick <= t:
            x = f_vals[cur_idx]
            cur_idx += 1
            _, gv_x = _effective_goal(tpl, x.tick)
            pol_v.ingest(x, gv_x)
            pol_lh.ingest(x, gv_x)

        gxy, gv = _effective_goal(tpl, t)
        pre_lh_next_cid = getattr(pol_lh._model, "next_cid", None)
        pv = pol_v.propose(
            vf.row,
            goal_xy=gxy,
            goal_version=gv,
            vision_tick=vf.source_tick,
            vision_age_ms=vf.vision_age_ms,
        )
        plh = pol_lh.propose(
            vf.row,
            goal_xy=gxy,
            goal_version=gv,
            vision_tick=vf.source_tick,
            vision_age_ms=vf.vision_age_ms,
        )

        v_wire = StrictWirePayload.from_packet(pv.packet)
        lh_wire = StrictWirePayload.from_packet(plh.packet)
        v_rec = StrictRecord(
            meta=StrictDecisionMeta(t, str(pv.phase), st_name, reason_s, int(dec_ns), int(arr_ns)),
            wire=v_wire,
        )
        lh_state = "idle" if plh.packet == IDLE else st_name
        lh_rec = StrictRecord(
            meta=StrictDecisionMeta(
                t, str(plh.phase), lh_state, reason_s, int(dec_ns), int(arr_ns)
            ),
            wire=lh_wire,
        )

        if not same(saved["proposal"], asdict(pv)) and first_diff == "NONE":
            first_diff = f"v_proposal_dict_mismatch_tick_{t}"

        if t < f:
            sealed_pre.append(s_rec)
            v_pre.append(v_rec)
            lh_pre.append(lh_rec)
        elif t == f:
            fork_sealed_wire = bin_wire
            fork_v_wire = v_wire
            fork_lh_wire = lh_wire
            fork_lh_phase = str(plh.phase)
            if not is_neg:
                pol_lh.commit(plh)
                post_lh_next_cid = getattr(pol_lh._model, "next_cid", None)
                fork_zero_pollution_ok = bool(
                    plh.packet == IDLE
                    and plh.phase == "CHECK_ALIGN_B"
                    and plh.cid is None
                    and pol_lh._pending is None
                    and pol_lh._writing is None
                    and not pol_lh._unresolved
                    and pol_lh.phase == "CHECK_ALIGN_B"
                    and pol_lh._model.sub_iters == 0
                    and pol_lh._lift_steps == ()
                    and post_lh_next_cid == pre_lh_next_cid
                    and v_wire.raw_bytes_96 == bin_wire.raw_bytes_96
                )
            else:
                fork_zero_pollution_ok = bool(
                    v_wire.raw_bytes_96 == lh_wire.raw_bytes_96 == bin_wire.raw_bytes_96
                )

        if is_neg:
            sealed_full.append(s_rec)
            v_full.append(v_rec)
            lh_full.append(lh_rec)

        # Advance model states cleanly when continuing (t < f, or entire episode on negative ctrls)
        if t < f or is_neg:
            if st_name == "withdrawn":
                pol_v.withdraw(pv, reason_s)
                pol_lh.withdraw(plh, reason_s)
            elif st_name in ("idle", "sent"):
                pol_v.commit(pv)
                pol_lh.commit(plh)
                if pv.cid is not None:
                    pol_v.sent(pv, s.sent[int(pv.cid)])
                if plh.cid is not None:
                    pol_lh.sent(plh, s.sent[int(plh.cid)])
            else:
                pol_v.unresolved(pv)
                pol_lh.unresolved(plh)
                frozen = True

    # Account for EVERY feed tick without a decision
    dec_set = set(decision_ticks)
    non_dec_reasons: Counter[str] = Counter()
    last_release_t = max(
        (
            int(p["tick"])
            for p in rec["proposals"]
            if int(round(p["packet"][0])) == 4 and p["state"] == "sent"
        ),
        default=10**9,
    )
    for row, _ in s.rows:
        tk = int(round(row[0]))
        if tk in dec_set:
            continue
        if tk in protected_ticks:
            non_dec_reasons["protected"] += 1
        elif tk >= 4200:
            non_dec_reasons["post_deadline_4200_tail"] += 1
        elif tk > last_release_t:
            non_dec_reasons["post_release_hold"] += 1
        else:
            non_dec_reasons["async_coalesced_or_non_decision_tick"] += 1

    # Strict `<12d` binary stream verification
    pre_v_ok, pre_v_reason, _ = verify_strict_stream_pair(sealed_pre, v_pre, term_ev)
    pre_lh_ok, pre_lh_reason, _ = verify_strict_stream_pair(sealed_pre, lh_pre, term_ev)
    pre_wire_sha, pre_full_sha = strict_stream_digests(sealed_pre)

    neg_3way_ok: int | str = "NA"
    neg_full_wire_sha: str = "NA"
    if is_neg:
        nv_ok, nv_r, _ = verify_strict_stream_pair(sealed_full, v_full, term_ev)
        nl_ok, nl_r, _ = verify_strict_stream_pair(sealed_full, lh_full, term_ev)
        neg_3way_ok = int(nv_ok and nl_ok)
        neg_full_wire_sha, _ = strict_stream_digests(sealed_full)
        if not (nv_ok and nl_ok) and first_diff == "NONE":
            first_diff = f"neg_3way:{nv_r}|{nl_r}"

    if first_diff == "NONE":
        if not pre_v_ok:
            first_diff = f"pre_v:{pre_v_reason}"
        elif not pre_lh_ok:
            first_diff = f"pre_lh:{pre_lh_reason}"
        elif in_flight_crossing_f:
            first_diff = f"in_flight_crossing_f:{in_flight_crossing_f}"
        elif not fork_zero_pollution_ok:
            first_diff = "fork_zero_pollution_failed"

    assert fork_sealed_wire is not None and fork_v_wire is not None and fork_lh_wire is not None
    source_first_tick = int(round(feed_rows[0][0]))
    source_last_tick = int(round(feed_rows[-1][0]))

    return {
        "candidate_id": cand["candidate_id"],
        "stratum": cand["stratum"],
        "split": split,
        "block_id": bid,
        "run_id": rid,
        "delay_ms": int(cand["delay_ms"]),
        "rl_phase": phase,
        "relative_rl_phase": int(cand["relative_rl_phase"]),
        "origin_step": origin,
        "offline_clip_tick": f,
        "fork_step": origin + f * 5,
        "source_first_tick": source_first_tick,
        "source_last_tick": source_last_tick,
        "source_feed_frames": len(feed_rows),
        "source_policy_records": len(policy_rows),
        "source_state_steps": len(state_rows),
        "source_tick_cycles": len(tick_rows),
        "hashes_ok": int(hashes_ok),
        "hashes_count": n_hashed,
        "whole_frames_ok": 1,
        "durable_journal_ok": int(durable_ok),
        "link_event_ok": int(link_ok),
        "tail_audit_ok": int(tail_ok),
        "command_chain_ok": int(cmd_chain_ok),
        "command_chain_count": cmd_chain_count,
        "exit_code": exit_code,
        "source_eof_class": term_ev.eof_class,
        "source_eof_ok": int(term_ev.ok),
        "null_proposal_ticks": len(null_proposal_ticks),
        "non_decision_feed_ticks": sum(non_dec_reasons.values()),
        "in_flight_crossing_f": len(in_flight_crossing_f),
        "pre_fork_records": len(sealed_pre),
        "pre_fork_v_vs_sealed_12d_ok": int(pre_v_ok),
        "pre_fork_lh_vs_sealed_12d_ok": int(pre_lh_ok),
        "fork_v_eq_sealed_12d_ok": int(fork_v_wire.raw_bytes_96 == fork_sealed_wire.raw_bytes_96),
        "fork_lh_distinct_from_v_12d": int(fork_lh_wire.raw_bytes_96 != fork_v_wire.raw_bytes_96),
        "fork_lh_phase": fork_lh_phase,
        "fork_zero_pollution_ok": int(fork_zero_pollution_ok),
        "neg_ctrl_3way_full_12d_ok": neg_3way_ok,
        "neg_ctrl_full_wire_sha256": neg_full_wire_sha,
        "a6_prefix_sha256_historical": a6_prefix_row["prefix_sha256"],
        "strict_prefix_wire_sha256": pre_wire_sha,
        "strict_prefix_full_sha256": pre_full_sha,
        "strict_fork_v_wire_sha256": hashlib.sha256(fork_v_wire.raw_bytes_96).hexdigest(),
        "strict_fork_lh_wire_sha256": hashlib.sha256(fork_lh_wire.raw_bytes_96).hexdigest(),
        "first_diff": first_diff,
        "evidence_level": EVIDENCE_LEVEL,
        "hashes_detail": hashes_detail,
        "durable_detail": durable_detail,
        "link_detail": link_detail,
        "tail_detail": tail_detail,
        "cmd_detail": cmd_detail,
    }


def run_a70_verification(exp_root: Path, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    frozen_digests = config.verify_frozen_artifacts()
    cands = config.load_frozen_sources()
    with (config.ROOT / "reports" / "r46a_relift" / "prefix_check.csv").open(
        "r", encoding="utf-8", newline=""
    ) as fh:
        a6_by_cid = {r["candidate_id"]: r for r in csv.DictReader(fh)}

    rows = [verify_one_source(c, a6_by_cid[c["candidate_id"]], exp_root) for c in cands]
    csv_path = out_dir / "source_check.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    all_ok = all(
        r["hashes_ok"] == 1
        and r["whole_frames_ok"] == 1
        and r["durable_journal_ok"] == 1
        and r["link_event_ok"] == 1
        and r["tail_audit_ok"] == 1
        and r["command_chain_ok"] == 1
        and r["source_eof_ok"] == 1
        and r["in_flight_crossing_f"] == 0
        and r["pre_fork_v_vs_sealed_12d_ok"] == 1
        and r["pre_fork_lh_vs_sealed_12d_ok"] == 1
        and r["fork_v_eq_sealed_12d_ok"] == 1
        and r["fork_zero_pollution_ok"] == 1
        and r["first_diff"] == "NONE"
        for r in rows
    )
    trig_ok = all(
        r["fork_lh_distinct_from_v_12d"] == 1 and r["fork_lh_phase"] == "CHECK_ALIGN_B"
        for r in rows
        if r["neg_ctrl_3way_full_12d_ok"] == "NA"
    )
    neg_ok = all(
        r["fork_lh_distinct_from_v_12d"] == 0 and r["neg_ctrl_3way_full_12d_ok"] == 1
        for r in rows
        if r["neg_ctrl_3way_full_12d_ok"] != "NA"
    )

    summary = {
        "schema": "rua.r46a7.source_check.v1",
        "new_physics_launches": 0,
        "frozen_digests": frozen_digests,
        "evidence_level": EVIDENCE_LEVEL,
        "n_sources": len(rows),
        "all_12_sources_closed": bool(all_ok and trig_ok and neg_ok),
        "triggered_10_ok": trig_ok,
        "neg_ctrl_2_three_way_ok": neg_ok,
        "eof_classes": dict(sorted(Counter(r["source_eof_class"] for r in rows).items())),
        "first_diffs": [
            {
                "candidate_id": r["candidate_id"],
                "block_id": r["block_id"],
                "first_diff": r["first_diff"],
            }
            for r in rows
            if r["first_diff"] != "NONE"
        ],
        "source_check_csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
    }
    (out_dir / "source_check_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    out = config.ROOT / "reports" / "r46a7"
    print(json.dumps(run_a70_verification(exp, out), indent=2))
