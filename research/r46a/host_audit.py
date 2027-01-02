"""A0 host integrity, clock forensics, WG retract, and Stage D sync-wire offline auditor.

Strictly read-only over sealed R45 archives (`$HOME/rua-experiments/r45-agy-v1-{M,T,D}`).
NEVER spawns MuJoCo/plant/XR, NEVER acquires physics lock, NEVER emits private paths/tokens.
"""

from __future__ import annotations

import csv
import hashlib
import json
import struct
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

FEED_BIN_FMT = struct.Struct("<52dQ")
FEED_BIN_SIZE = FEED_BIN_FMT.size

R45_NOT_BEFORE_UTC = "2027-01-01T12:00:00+00:00"
R44_STOP_REPORTED_TYPO_PREFIX = "b5db3d74"
R44_STOP_INDEX_SHA256 = "4c56109d8cd0122bf7075b918a6d46794f358a13d17e2bdb73966cceb5e7239e"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_utc_ts(utc_str: str | None) -> float | None:
    if not utc_str:
        return None
    return datetime.fromisoformat(utc_str.replace("Z", "+00:00")).timestamp()


def extract_utc_offset_str(utc_str: str | None) -> str:
    if not utc_str:
        return "NA"
    if utc_str.endswith("Z"):
        return "+00:00"
    dt = datetime.fromisoformat(utc_str)
    return str(dt.utcoffset()) if dt.utcoffset() is not None else "naive"


def audit_wg_retracts(
    shadow: list[dict[str, Any]] | None,
    proposals: list[dict[str, Any]] | None,
    abort_reason: str = "",
) -> dict[str, Any]:
    """Unified WG safe-retract & unverified-halt auditor across all historical schemas.

    Recognizes:
    1. `kind == "wg_safe_retract_unverified_halt"` (upstream R44 policy.py)
    2. Legacy composite `kind == "wg_safe_retract"` & `action == "unverified_halt"`
    3. Proposal reason `R42A_WG_RETRACT_UNVERIFIED` (both top-level & nested `proposal.reason`)

    If `shadow is None`, marks `shadow_present=False` and `unverified_status="unknown"` (NEVER 0).
    Deduplicates per retract episode (bounded by `release` or `unverified_halt` or tick gap > 250).
    """
    if shadow is None:
        return {
            "shadow_present": False,
            "unverified_status": "unknown",
            "unverified_episodes": None,
            "retract_episodes": None,
            "lift_steps": None,
            "verified_releases": None,
            "unverified_shadow_hits": None,
            "unverified_proposal_hits": None,
            "abort_is_wg": abort_reason == "r42a_windup_safe_retract_abort",
            "details": [],
        }

    wg_shadow = [
        e for e in shadow if e.get("kind") in ("wg_safe_retract", "wg_safe_retract_unverified_halt")
    ]
    unv_shadow = [
        e
        for e in wg_shadow
        if e.get("kind") == "wg_safe_retract_unverified_halt"
        or (e.get("kind") == "wg_safe_retract" and e.get("action") == "unverified_halt")
    ]
    unv_prop_ticks: list[int] = []
    for p in proposals or []:
        r_top = str(p.get("reason") or "")
        inner = p.get("proposal") if isinstance(p.get("proposal"), dict) else {}
        r_in = str(inner.get("reason") or "")
        if "R42A_WG_RETRACT_UNVERIFIED" in r_top or "R42A_WG_RETRACT_UNVERIFIED" in r_in:
            unv_prop_ticks.append(int(p.get("tick", -1)))

    # Group shadow events into deduplicated retract episodes
    sorted_wg = sorted(wg_shadow, key=lambda e: int(e.get("tick", -1)))
    episodes: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for ev in sorted_wg:
        tk = int(ev.get("tick", -1))
        if cur:
            prev = cur[-1]
            prev_tk = int(prev.get("tick", -1))
            prev_terminal = prev.get("kind") == "wg_safe_retract_unverified_halt" or prev.get(
                "action"
            ) in ("release", "unverified_halt")
            if prev_terminal or (tk - prev_tk > 250):
                episodes.append(cur)
                cur = []
        cur.append(ev)
    if cur:
        episodes.append(cur)

    # Deduplicate unverified episodes across both shadow and proposal ticks
    unv_episode_count = 0
    for ep in episodes:
        ep_has_unv = any(
            e.get("kind") == "wg_safe_retract_unverified_halt"
            or (e.get("kind") == "wg_safe_retract" and e.get("action") == "unverified_halt")
            for e in ep
        )
        if ep_has_unv:
            unv_episode_count += 1
    if unv_prop_ticks and unv_episode_count == 0:
        # Proposal-only unverified halt without matching shadow episode
        unv_prop_ticks.sort()
        unv_episode_count = 1
        for i in range(1, len(unv_prop_ticks)):
            if unv_prop_ticks[i] - unv_prop_ticks[i - 1] > 250:
                unv_episode_count += 1

    lifts = sum(
        1 for e in wg_shadow if e.get("kind") == "wg_safe_retract" and e.get("action") == "lift"
    )
    rels = sum(
        1 for e in wg_shadow if e.get("kind") == "wg_safe_retract" and e.get("action") == "release"
    )
    ep_details = []
    for ep in episodes:
        ep_details.append(
            {
                "start_tick": int(ep[0].get("tick", -1)),
                "end_tick": int(ep[-1].get("tick", -1)),
                "n_events": len(ep),
                "terminal_kind": ep[-1].get("kind"),
                "terminal_action": ep[-1].get("action"),
                "terminal_reason": ep[-1].get("reason"),
                "final_wrist_clear_mm": ep[-1].get("wrist_clear_mm"),
                "cids": [
                    e.get("cid", e.get("active_cid"))
                    for e in ep
                    if e.get("cid") or e.get("active_cid")
                ],
            }
        )

    return {
        "shadow_present": True,
        "unverified_status": "unverified_halt" if unv_episode_count > 0 else "clean",
        "unverified_episodes": unv_episode_count,
        "retract_episodes": len(episodes),
        "lift_steps": lifts,
        "verified_releases": rels,
        "unverified_shadow_hits": len(unv_shadow),
        "unverified_proposal_hits": len(unv_prop_ticks),
        "abort_is_wg": abort_reason == "r42a_windup_safe_retract_abort",
        "details": ep_details,
    }


def classify_sync_termination(
    *,
    exit_code: int | None,
    prefix_exact_match: bool,
    prefix_mismatch_detail: str,
    clock_monotonic_ok: bool,
    bad_token_events: int,
    active_accept_at_or_after_4200: int,
    has_complete_terminal: bool,
    safety_stop: bool,
    collision: bool,
    eof_or_exception: bool = False,
) -> tuple[str, str]:
    """Strict Stage D termination classifier required by Charter A0.3.

    ONLY classifies as `pure_prefix_mismatch` when there is an explicit prefix comparison failure
    AND `exit_code == 0` AND native safe exit (no safety_stop/collision) AND complete terminal AND
    no EOF/exception/bad_token/clock fault. All EOF, non-zero exits, or missing evidence map to
    `anomaly_stop`.
    """
    if eof_or_exception:
        return "anomaly_stop", "eof_or_exception"
    if exit_code is None or exit_code != 0:
        return "anomaly_stop", f"nonzero_or_missing_exit_code:{exit_code}"
    if not has_complete_terminal:
        return "anomaly_stop", "missing_complete_terminal"
    if bad_token_events > 0:
        return "anomaly_stop", f"bad_token_events:{bad_token_events}"
    if not clock_monotonic_ok:
        return "anomaly_stop", "clock_monotonic_violation"
    if active_accept_at_or_after_4200 > 0:
        return "anomaly_stop", f"active_accept_ge_4200:{active_accept_at_or_after_4200}"
    if safety_stop or collision:
        return "anomaly_stop", "safety_stop_or_collision"
    if not prefix_exact_match:
        if prefix_mismatch_detail and prefix_mismatch_detail not in ("ok", ""):
            return "pure_prefix_mismatch", prefix_mismatch_detail
        return "anomaly_stop", "prefix_mismatch_without_explicit_diff"
    return "clean_attributable", "ok"


def audit_clock_sequence(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit chronological sequence of ticket entries without ever subtracting across boot cycles.

    Each entry requires: `stage`, `order`, `run_id`, `utc` (ISO8601 or None), `start_ns` (int or None),
    `cost_s` (float), optionally `dispatch_utc`, `dispatch_ns`.
    """
    prev_utc: float | None = None
    prev_ns: int | None = None
    prev_cost: float | None = None
    boot_cycles = 1
    overlaps: list[dict[str, Any]] = []
    utc_mono_jumps: list[dict[str, Any]] = []
    missing_utc = 0
    missing_ns = 0
    row_flags: list[dict[str, Any]] = []

    for i, e in enumerate(entries):
        t_utc = parse_utc_ts(e.get("utc"))
        t_ns = e.get("start_ns")
        cost = float(e["cost_s"])
        if t_utc is None:
            missing_utc += 1
        if t_ns is None:
            missing_ns += 1

        dt_utc = None
        dt_mono_s = None
        drift_s = None
        cross_boot = False
        overlap = False

        if i > 0 and prev_ns is not None and t_ns is not None:
            if t_ns < prev_ns:
                cross_boot = True
                boot_cycles += 1
            else:
                dt_mono_s = (t_ns - prev_ns) / 1e9
                if prev_cost is not None and dt_mono_s < prev_cost - 0.05:
                    overlap = True
                    overlaps.append(
                        {
                            "stage": e["stage"],
                            "order": e["order"],
                            "run_id": e["run_id"],
                            "dt_mono_s": round(dt_mono_s, 3),
                            "prev_cost_s": round(prev_cost, 3),
                        }
                    )
        if i > 0 and prev_utc is not None and t_utc is not None:
            dt_utc = t_utc - prev_utc
            if dt_mono_s is not None:
                drift_s = dt_utc - dt_mono_s
                if abs(drift_s) > 0.5:
                    utc_mono_jumps.append(
                        {
                            "stage": e["stage"],
                            "order": e["order"],
                            "run_id": e["run_id"],
                            "dt_utc_s": round(dt_utc, 3),
                            "dt_mono_s": round(dt_mono_s, 3),
                            "drift_s": round(drift_s, 3),
                        }
                    )

        # Intra-cell dispatch check (same boot cycle by construction)
        disp_dt_utc = None
        disp_dt_mono = None
        d_utc = parse_utc_ts(e.get("dispatch_utc"))
        d_ns = e.get("dispatch_ns")
        if d_utc is not None and t_utc is not None:
            disp_dt_utc = round(d_utc - t_utc, 4)
        if d_ns is not None and t_ns is not None and d_ns >= t_ns:
            disp_dt_mono = round((d_ns - t_ns) / 1e9, 4)

        row_flags.append(
            {
                "dt_utc_s": None if dt_utc is None else round(dt_utc, 4),
                "dt_mono_s": None if dt_mono_s is None else round(dt_mono_s, 4),
                "drift_s": None if drift_s is None else round(drift_s, 4),
                "cross_boot": cross_boot,
                "overlap": overlap,
                "disp_dt_utc_s": disp_dt_utc,
                "disp_dt_mono_s": disp_dt_mono,
            }
        )
        prev_utc = t_utc
        prev_ns = t_ns
        prev_cost = cost

    return {
        "n_entries": len(entries),
        "boot_cycles": boot_cycles,
        "missing_utc": missing_utc,
        "missing_ns": missing_ns,
        "n_overlaps": len(overlaps),
        "overlaps": overlaps,
        "n_utc_mono_jumps": len(utc_mono_jumps),
        "utc_mono_jumps": utc_mono_jumps,
        "row_flags": row_flags,
    }


def audit_sync_wire_run(run_dir: Path, fork_tick: int, d_summary: dict[str, Any]) -> dict[str, Any]:
    """Audit Stage D wire sends vs events.csv, feed.bin, busy flag, and termination."""
    ws = d_summary.get("wire_sends") or []
    post_p = d_summary.get("post_proposals") or []
    st = d_summary.get("state") or {}
    phys = d_summary.get("physical") or {}

    evs: list[dict[str, str]] = []
    ev_p = run_dir / "events.csv"
    if ev_p.exists():
        with ev_p.open(encoding="utf-8", newline="") as fh:
            evs = list(csv.DictReader(fh))
    post_evs = [
        e
        for e in evs
        if int(e["tick"]) >= fork_tick
        and e["event"] in ("submit", "grip", "walk", "cancel", "release")
    ]
    ev_by_cid = {int(e["id"]): e for e in post_evs}

    ws_cids = [int(w["cid"]) for w in ws]
    ev_cids = [int(e["id"]) for e in post_evs]
    wtk_counts = Counter(int(w["wire_tick"]) for w in ws)
    multi_pkt_ticks = [tk for tk, c in wtk_counts.items() if c > 1]
    dup_cids = len(ws_cids) != len(set(ws_cids))
    unaccepted_cids = [c for c in ws_cids if c not in ev_by_cid]
    unexpected_ev_cids = [c for c in ev_cids if c not in set(ws_cids)]
    wire_mono_ok = all(int(w["wire_end_ns"]) >= int(w["wire_send_ns"]) for w in ws)
    wire_seq_ok = all(
        int(ws[i]["wire_send_ns"]) >= int(ws[i - 1]["wire_end_ns"]) for i in range(1, len(ws))
    )
    wire_tick_ge_prop = all(int(w["wire_tick"]) >= int(w["propose_tick"]) for w in ws)
    withdrawals = sum(1 for p in post_p if p.get("withdrawn") or p.get("state") == "withdrawn")

    # Separate FEED-derived monotonic time vs real wire time
    feed_p = run_dir / "feed.bin"
    feed_map: dict[int, tuple[float, int, int, int]] = {}
    if feed_p.exists():
        raw = feed_p.read_bytes()
        for i in range(len(raw) // FEED_BIN_SIZE):
            f = FEED_BIN_FMT.unpack_from(raw, i * FEED_BIN_SIZE)
            feed_map[int(round(f[0]))] = (f[1], int(f[3]), int(f[52]), int(round(f[7])))

    first_wire_cid = ws_cids[0] if ws_cids else None
    first_wire_tick = int(ws[0]["wire_tick"]) if ws else None
    first_propose_tick = int(ws[0]["propose_tick"]) if ws else None
    first_rx_tick = int(ev_by_cid[first_wire_cid]["tick"]) if first_wire_cid in ev_by_cid else None
    first_busy_at_prop = feed_map[first_propose_tick][3] if first_propose_tick in feed_map else None
    first_feed_to_wire_ms = None
    if first_wire_tick is not None and first_wire_tick in feed_map:
        first_feed_to_wire_ms = round(
            (int(ws[0]["wire_send_ns"]) - feed_map[first_wire_tick][2]) / 1e6, 3
        )

    term_p = run_dir / "termination.json"
    term_ok = term_p.exists() and (run_dir / "physical.json").exists()
    term_data = json.loads(term_p.read_text(encoding="utf-8")) if term_p.exists() else {}
    term_rc = term_data.get("exit_code", st.get("exit_code"))

    verdict, verdict_detail = classify_sync_termination(
        exit_code=term_rc,
        prefix_exact_match=bool(st.get("prefix_exact_match")),
        prefix_mismatch_detail=str(st.get("prefix_mismatch_detail", "")),
        clock_monotonic_ok=bool(st.get("clock_monotonic_ok")),
        bad_token_events=int(st.get("bad_token_events", 0)),
        active_accept_at_or_after_4200=int(st.get("active_accept_at_or_after_4200", 0)),
        has_complete_terminal=term_ok,
        safety_stop=bool(phys.get("safety_stop")),
        collision=bool(phys.get("collision")),
        eof_or_exception=False,
    )

    return {
        "n_wire_sends": len(ws),
        "n_post_events": len(post_evs),
        "n_withdrawals": withdrawals,
        "multi_pkt_same_wire_tick": len(multi_pkt_ticks),
        "dup_cid": int(dup_cids),
        "n_unaccepted_wire_cids": len(unaccepted_cids),
        "n_unexpected_event_cids": len(unexpected_ev_cids),
        "wire_mono_ok": int(wire_mono_ok),
        "wire_seq_ok": int(wire_seq_ok),
        "wire_tick_ge_propose": int(wire_tick_ge_prop),
        "first_wire_cid": first_wire_cid,
        "first_propose_tick": first_propose_tick,
        "first_wire_tick": first_wire_tick,
        "first_rx_tick": first_rx_tick,
        "first_busy_at_propose": first_busy_at_prop,
        "first_feed_to_wire_ms": first_feed_to_wire_ms,
        "exit_code": term_rc,
        "sync_verdict": verdict,
        "sync_verdict_detail": verdict_detail,
    }


def run_full_host_audit(exp_root: Path, out_dir: Path) -> dict[str, Any]:
    """Execute complete A0 host audit across all 412 R45 runs and write sanitized public artifacts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    not_before_ts = parse_utc_ts(R45_NOT_BEFORE_UTC)
    assert not_before_ts is not None

    # 0. R44 STOP raw bytes verification
    r44_stop_p = exp_root / "r44-agy-v1-STOP.json"
    r44_stop_exists = r44_stop_p.is_file()
    r44_stop_sha = sha256_file(r44_stop_p) if r44_stop_exists else None
    r44_stop_bytes = r44_stop_p.stat().st_size if r44_stop_exists else None
    r45_stop_exists = (exp_root / "r45-agy-v1-STOP.json").exists()

    # 1. Collect all 412 entries in exact chronological order M -> T -> D
    all_entries: list[dict[str, Any]] = []
    stage_summaries: dict[str, dict[str, Any]] = {}
    wg_records: list[dict[str, Any]] = []
    sync_records: list[dict[str, Any]] = []

    for st in ("M", "T", "D"):
        sdir = exp_root / f"r45-agy-v1-{st}"
        with (sdir / "ledger.csv").open(encoding="utf-8", newline="") as fh:
            lrows = list(csv.DictReader(fh))
        summ = json.loads((sdir / "summary.json").read_text(encoding="utf-8"))
        stage_entries: list[dict[str, Any]] = []

        for r in lrows:
            rid = r["run_id"]
            cdir = sdir / rid
            tp = sdir / f"started-{rid}.json"
            tk = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
            dp = cdir / "dispatch.json"
            dj = json.loads(dp.read_text(encoding="utf-8")) if dp.exists() else {}
            sp = cdir / "start.json"
            sj = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}

            # WG audit
            if st in ("M", "T"):
                rec_p = cdir / "record.json"
                rec = json.loads(rec_p.read_text(encoding="utf-8")) if rec_p.exists() else {}
                sh = rec.get("shadow") if rec_p.exists() else None
                props = rec.get("proposals") if rec_p.exists() else None
                wg_res = audit_wg_retracts(sh, props, r.get("abort_reason", ""))
                sync_res = None
            else:
                ds_p = cdir / "d_summary.json"
                ds = json.loads(ds_p.read_text(encoding="utf-8")) if ds_p.exists() else {}
                sh = ds.get("shadow") if ds_p.exists() else None
                props = ds.get("post_proposals") if ds_p.exists() else None
                ab = ds.get("policy", {}).get("abort_reason", "") if ds_p.exists() else ""
                wg_res = audit_wg_retracts(sh, props, ab)
                sync_res = audit_sync_wire_run(cdir, int(r["fork_tick"]), ds)
                sync_records.append(
                    {"block_id": r["block_id"], "arm": r["arm"], "run_id": rid, **sync_res}
                )

            if (
                wg_res["retract_episodes"]
                or wg_res["unverified_status"] != "clean"
                or r["block_id"] in ("R45_M_042", "R45_M_054")
            ):
                wg_records.append(
                    {
                        "stage": st,
                        "block_id": r["block_id"],
                        "arm": r["arm"],
                        "run_id": rid,
                        "final_phase": r["final_phase"],
                        "abort_reason": r.get("abort_reason", ""),
                        **wg_res,
                    }
                )

            entry = {
                "stage": st,
                "order": int(r["order"]),
                "block_id": r["block_id"],
                "arm": r["arm"],
                "run_id": rid,
                "ticket_exists": int(tp.exists()),
                "utc": tk.get("utc"),
                "utc_tz": extract_utc_offset_str(tk.get("utc")),
                "start_ns": tk.get("start_ns"),
                "dispatch_exists": int(dp.exists()),
                "dispatch_utc": dj.get("utc"),
                "dispatch_ns": dj.get("ns"),
                "start_json_ns": sj.get("ns"),
                "cost_s": float(r["cost_s"]),
                "wg_shadow_present": int(wg_res["shadow_present"]),
                "wg_retract_episodes": "NA"
                if wg_res["retract_episodes"] is None
                else wg_res["retract_episodes"],
                "wg_lift_steps": "NA" if wg_res["lift_steps"] is None else wg_res["lift_steps"],
                "wg_verified_releases": "NA"
                if wg_res["verified_releases"] is None
                else wg_res["verified_releases"],
                "wg_unverified_status": wg_res["unverified_status"],
                "wg_unverified_episodes": "NA"
                if wg_res["unverified_episodes"] is None
                else wg_res["unverified_episodes"],
                "sync_verdict": sync_res["sync_verdict"] if sync_res else "NA",
                "sync_n_wire_sends": sync_res["n_wire_sends"] if sync_res else "NA",
                "sync_n_unaccepted": sync_res["n_unaccepted_wire_cids"] if sync_res else "NA",
                "sync_first_rx_lag": (
                    (sync_res["first_rx_tick"] - sync_res["first_wire_tick"])
                    if (
                        sync_res
                        and sync_res["first_rx_tick"] is not None
                        and sync_res["first_wire_tick"] is not None
                    )
                    else "NA"
                ),
                "sync_first_feed_to_wire_ms": sync_res["first_feed_to_wire_ms"]
                if sync_res
                else "NA",
            }
            stage_entries.append(entry)
            all_entries.append(entry)

        clk_st = audit_clock_sequence(stage_entries)
        first_utc = parse_utc_ts(stage_entries[0]["utc"])
        last_utc = parse_utc_ts(stage_entries[-1]["utc"])
        summ_utc = parse_utc_ts(summ.get("utc"))
        first_ns = stage_entries[0]["start_ns"]
        last_ns = stage_entries[-1]["start_ns"]
        sum_cost = sum(e["cost_s"] for e in stage_entries)
        last_cost = stage_entries[-1]["cost_s"]
        span_utc_first_to_summ = (summ_utc - first_utc) if (summ_utc and first_utc) else None
        span_utc_first_to_last = (last_utc - first_utc) if (last_utc and first_utc) else None
        span_mono_first_to_last = (
            (last_ns - first_ns) / 1e9
            if (first_ns is not None and last_ns is not None and clk_st["boot_cycles"] == 1)
            else None
        )
        stage_summaries[st] = {
            "n_rows": len(stage_entries),
            "first_ticket_utc": stage_entries[0]["utc"],
            "last_ticket_utc": stage_entries[-1]["utc"],
            "summary_utc": summ.get("utc"),
            "first_start_ns": first_ns,
            "last_start_ns": last_ns,
            "first_after_not_before_s": round(first_utc - not_before_ts, 3) if first_utc else None,
            "span_utc_first_to_summary_s": round(span_utc_first_to_summ, 3)
            if span_utc_first_to_summ is not None
            else None,
            "span_utc_first_to_last_ticket_s": round(span_utc_first_to_last, 3)
            if span_utc_first_to_last is not None
            else None,
            "span_mono_first_to_last_ticket_s": round(span_mono_first_to_last, 3)
            if span_mono_first_to_last is not None
            else None,
            "est_mono_total_incl_last_cost_s": round(span_mono_first_to_last + last_cost, 3)
            if span_mono_first_to_last is not None
            else None,
            "sum_cost_s": round(sum_cost, 3),
            "mono_overhead_s": round((span_mono_first_to_last + last_cost) - sum_cost, 3)
            if span_mono_first_to_last is not None
            else None,
            "utc_minus_mono_ticket_drift_s": round(
                span_utc_first_to_last - span_mono_first_to_last, 3
            )
            if (span_utc_first_to_last is not None and span_mono_first_to_last is not None)
            else None,
            "window_from_not_before_to_summary_s": round(summ_utc - not_before_ts, 3)
            if summ_utc
            else None,
            "sum_cost_minus_window_from_not_before_s": round(
                sum_cost - (summ_utc - not_before_ts), 3
            )
            if summ_utc
            else None,
            "boot_cycles": clk_st["boot_cycles"],
            "n_overlaps": clk_st["n_overlaps"],
            "n_utc_mono_jumps": clk_st["n_utc_mono_jumps"],
            "missing_tickets": sum(1 for e in stage_entries if not e["ticket_exists"]),
            "missing_dispatch": sum(
                1 for e in stage_entries if st in ("M", "T") and not e["dispatch_exists"]
            ),
        }

    # Global chronological audit across M -> T -> D
    clk_all = audit_clock_sequence(all_entries)
    total_cost = sum(e["cost_s"] for e in all_entries)
    d_summ_utc = parse_utc_ts(stage_summaries["D"]["summary_utc"])
    m_first_utc = parse_utc_ts(stage_summaries["M"]["first_ticket_utc"])
    m_first_ns = stage_summaries["M"]["first_start_ns"]
    d_last_ns = stage_summaries["D"]["last_start_ns"]
    d_last_cost = all_entries[-1]["cost_s"]

    # Write host_checks.csv (412 rows, zero private paths)
    csv_cols = [
        "stage",
        "order",
        "block_id",
        "arm",
        "run_id",
        "ticket_exists",
        "utc",
        "utc_tz",
        "start_ns",
        "dispatch_exists",
        "dispatch_utc",
        "dispatch_ns",
        "cost_s",
        "dt_utc_s",
        "dt_mono_s",
        "drift_s",
        "cross_boot",
        "overlap",
        "disp_dt_utc_s",
        "disp_dt_mono_s",
        "wg_shadow_present",
        "wg_retract_episodes",
        "wg_lift_steps",
        "wg_verified_releases",
        "wg_unverified_status",
        "wg_unverified_episodes",
        "sync_verdict",
        "sync_n_wire_sends",
        "sync_n_unaccepted",
        "sync_first_rx_lag",
        "sync_first_feed_to_wire_ms",
    ]
    csv_path = out_dir / "host_checks.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=csv_cols)
        w.writeheader()
        for e, fl in zip(all_entries, clk_all["row_flags"], strict=True):
            row = {k: e.get(k, "NA") for k in csv_cols}
            for fk, fv in fl.items():
                row[fk] = "NA" if fv is None else (int(fv) if isinstance(fv, bool) else fv)
            w.writerow(row)

    # Identify exact transition where UTC-vs-MONO stepping stopped!
    last_jump = clk_all["utc_mono_jumps"][-1] if clk_all["utc_mono_jumps"] else None

    summary = {
        "schema": "rua.r46a.host_audit.v1",
        "r45_campaign": "r45-agy-v1",
        "r45_not_before_utc": R45_NOT_BEFORE_UTC,
        "r44_stop_check": {
            "file_exists": r44_stop_exists,
            "raw_bytes": r44_stop_bytes,
            "actual_sha256": r44_stop_sha,
            "matches_archive_index": r44_stop_sha == R44_STOP_INDEX_SHA256,
            "report_typo_prefix": R44_STOP_REPORTED_TYPO_PREFIX,
            "r45_stop_exists": r45_stop_exists,
        },
        "global_clock_summary": {
            "total_cells": len(all_entries),
            "boot_cycles": clk_all["boot_cycles"],
            "missing_utc": clk_all["missing_utc"],
            "missing_ns": clk_all["missing_ns"],
            "n_overlaps": clk_all["n_overlaps"],
            "n_utc_mono_jumps": clk_all["n_utc_mono_jumps"],
            "last_utc_mono_jump": last_jump,
            "total_sum_cost_s": round(total_cost, 3),
            "window_not_before_to_d_summary_s": round(d_summ_utc - not_before_ts, 3)
            if d_summ_utc
            else None,
            "total_cost_minus_window_s": round(total_cost - (d_summ_utc - not_before_ts), 3)
            if d_summ_utc
            else None,
            "span_utc_m_first_to_d_summary_s": round(d_summ_utc - m_first_utc, 3)
            if (d_summ_utc and m_first_utc)
            else None,
            "est_mono_m_first_to_d_end_s": round((d_last_ns - m_first_ns) / 1e9 + d_last_cost, 3)
            if (m_first_ns and d_last_ns)
            else None,
            "total_utc_minus_mono_drift_s": round(
                (d_summ_utc - m_first_utc) - ((d_last_ns - m_first_ns) / 1e9 + d_last_cost), 3
            )
            if (d_summ_utc and m_first_utc and m_first_ns and d_last_ns)
            else None,
        },
        "stages": stage_summaries,
        "wg_audit": {
            "total_runs_checked": len(all_entries),
            "shadow_present_runs": sum(e["wg_shadow_present"] for e in all_entries),
            "shadow_missing_unknown_runs": sum(1 - e["wg_shadow_present"] for e in all_entries),
            "unverified_halt_runs": sum(
                1 for e in all_entries if e["wg_unverified_status"] == "unverified_halt"
            ),
            "runs_with_wg_retract": len(wg_records),
            "records": wg_records,
        },
        "sync_d_audit": {
            "total_runs": len(sync_records),
            "verdicts": dict(Counter(r["sync_verdict"] for r in sync_records)),
            "total_wire_sends": sum(r["n_wire_sends"] for r in sync_records),
            "total_post_events": sum(r["n_post_events"] for r in sync_records),
            "total_withdrawals": sum(r["n_withdrawals"] for r in sync_records),
            "multi_pkt_same_wire_tick_runs": sum(
                1 for r in sync_records if r["multi_pkt_same_wire_tick"] > 0
            ),
            "dup_cid_runs": sum(r["dup_cid"] for r in sync_records),
            "unaccepted_wire_cid_runs": sum(
                1 for r in sync_records if r["n_unaccepted_wire_cids"] > 0
            ),
            "unexpected_event_cid_runs": sum(
                1 for r in sync_records if r["n_unexpected_event_cids"] > 0
            ),
            "wire_mono_ok_runs": sum(r["wire_mono_ok"] for r in sync_records),
            "wire_seq_ok_runs": sum(r["wire_seq_ok"] for r in sync_records),
            "wire_tick_ge_propose_runs": sum(r["wire_tick_ge_propose"] for r in sync_records),
            "exit_code_0_runs": sum(1 for r in sync_records if r["exit_code"] == 0),
        },
    }
    (out_dir / "host_audit_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    return summary


if __name__ == "__main__":
    exp = Path.home() / "rua-experiments"
    out = Path(__file__).resolve().parents[2] / "reports/r46a"
    res = run_full_host_audit(exp, out)
    print(json.dumps(res, indent=2))
