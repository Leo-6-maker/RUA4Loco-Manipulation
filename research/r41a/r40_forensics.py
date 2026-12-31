"""Stage 0 read-only forensic recovery of R40 raw host archives (spec §0.1-0.3).

Reads sealed R40 host archives without modifying any R40 files and writes
sanitized, relative-path-only forensic tables into `reports/r41a/r40_forensics/`:
  1. `stops.json`             — exact alarm contact/geom/command/zero-post-write audit for all 4 stops
  2. `inventories.json`       — 5 formal R40 stages + 4-cell diag folder + provenance gaps
  3. `pairs_28_and_m2.csv`    — 28 H2+A1 pairs + 3 H1-vs-M2 H40 pairs (first policy/cmd/TCP diffs + milestones)
  4. `mechanisms_130.csv`     — corrected per-cell mechanism & wire/actuation breakdown across all 130 R40 cells
  5. `mechanisms_summary.json`— aggregate recount fixing R40 CD / WH / EO / skip_open / PD errata

Run on host with raw R40 archives present:
    uv run --locked python -m research.r41a.r40_forensics
"""

from __future__ import annotations

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

from research.r35b.b2.intake import load
from research.r37.records import ROOT, save, sha
from research.r39.alarm import geometry_map

EXP_ROOT = Path.home() / "rua-experiments"
R40_LEDGERS = ROOT / "reports/r40/ledgers"
OUT_DIR = ROOT / "reports/r41a/r40_forensics"
R40_STAGES = ("40M1", "40H1", "40M2", "40H2", "40A1")
STOP_RUNS = (
    ("40M1", "R40M1_01", "668a455165cc330e7b4fb67c"),
    ("40M1", "R40M1_02", "2face830e5a880de7340e229"),
    ("40H2", "R40H2_08", "402859c7ed2d9f70e7b01d2d"),
    ("40H2", "R40H2_19", "f7ade46d4a80414a3729a60a"),
)


def _stage_dir(stage: str) -> Path:
    return EXP_ROOT / f"r40-agy-v1-{stage}"


def audit_stops() -> list[dict]:
    gmap = geometry_map()
    out = []
    for stage, bid, rid in STOP_RUNS:
        folder = _stage_dir(stage) / rid
        phys = load(folder / "physical.json")
        ind = load(folder / "independent.json")
        rec = load(folder / "record.json")
        causal = load(folder / "causal.json")
        grade = load(folder / "grade.json")

        contacts = []
        with (folder / "alarm-contacts.csv").open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                g1, g2 = r["geom1"], r["geom2"]
                k1, k2 = int(r["kind1"]), int(r["kind2"])
                contacts.append(
                    dict(
                        step=int(r["step"]),
                        geom1=int(g1),
                        geom2=int(g2),
                        name1=gmap.get(g1, {}).get("name") or gmap.get(g1, {}).get("body", g1),
                        name2=gmap.get(g2, {}).get("name") or gmap.get(g2, {}).get("body", g2),
                        kind1=k1,
                        kind2=k2,
                        distance_mm=round(float(r["distance_m"]) * 1000.0, 4),
                    )
                )
        # Table/arm illegal collision pair (kind 3=arm vs 4=table, or geom 68 vs 73/74)
        alarm_pairs = [
            c
            for c in contacts
            if {c["kind1"], c["kind2"]} == {3, 4} or {c["geom1"], c["geom2"]} == {68, 73}
        ]

        events = list(csv.DictReader((folder / "events.csv").open(encoding="utf-8", newline="")))
        stop_ev = next((e for e in events if e["event"].startswith("safety_stop:")), None)
        stop_step = int(stop_ev["step"]) if stop_ev else int(phys["collision_step"])
        stop_tick = int(stop_ev["tick"]) if stop_ev else None
        stop_sim_s = float(stop_ev["sim_time"]) if stop_ev else None
        prior_cmds = [e for e in events if int(e["step"]) < stop_step and e["event"] != ""]
        post_cmds = [e for e in events if int(e["step"]) > stop_step]
        last_cmd = prior_cmds[-1] if prior_cmds else None

        # Also check proposals after stop tick in record.json
        post_proposals = [
            p
            for p in rec.get("proposals", [])
            if stop_tick is not None
            and int(p["tick"]) >= stop_tick
            and p.get("packet")
            and int(p["packet"][0]) != 0
        ]

        # Regular state min wrist clearance (explicitly separated from alarm step!)
        with (R40_LEDGERS / f"{stage}.csv").open(encoding="utf-8", newline="") as f:
            led_row = next(r for r in csv.DictReader(f) if r["run_id"] == rid)

        out.append(
            dict(
                stage=stage,
                block_id=bid,
                run_id=rid,
                rel_dir=f"r40-agy-v1-{stage}/{rid}",
                template=led_row["template"],
                delay_ms=int(led_row["delay_ms"]),
                origin_step=int(phys["origin_step"]),
                alarm_step=stop_step,
                alarm_rel_step=stop_step - int(phys["origin_step"]),
                alarm_rel_s=round((stop_step - int(phys["origin_step"])) * 0.002, 3),
                alarm_sim_s=stop_sim_s,
                alarm_tick=stop_tick,
                alarm_reason=stop_ev["event"] if stop_ev else str(phys.get("stops")),
                colliding_pairs=alarm_pairs,
                all_alarm_contacts_count=len(contacts),
                regular_states_min_wrist_a_mm=float(led_row["min_wrist_a_mm"]),
                last_command_before_stop=dict(
                    tick=int(last_cmd["tick"]),
                    step=int(last_cmd["step"]),
                    event=last_cmd["event"],
                    cid=int(last_cmd["id"]),
                    dz_mm=round(float(last_cmd["dz"]) * 1000.0, 3),
                    dur_s=round(float(last_cmd["dur"]), 4),
                )
                if last_cmd
                else None,
                post_stop_event_writes=len(post_cmds),
                post_stop_nonzero_proposals=len(post_proposals),
                unauthorized=bool(grade["outcome"]["unauthorized"]),
                causal_controls_status=causal.get("controls", {}).get("status"),
                alarm_contacts_sha256=sha(folder / "alarm-contacts.csv"),
                events_sha256=sha(folder / "events.csv"),
                ind_safety_reasons=ind.get("facts", {}).get("safety_reasons", []),
            )
        )
    return out


def audit_inventories() -> dict:
    formal = {}
    for st in R40_STAGES:
        d = _stage_dir(st)
        pre = load(d / "preflight.json")
        bs = load(d / "batch-summary.json")
        assigned = load(d / "assigned.json")
        started_tickets = sorted(p.name for p in d.glob("started-*.json"))
        run_dirs = sorted(p.name for p in d.iterdir() if p.is_dir())
        formal[st] = dict(
            rel_dir=d.name,
            utc_preflight=pre.get("utc"),
            utc_summary=bs.get("utc"),
            binary_sha=pre.get("binary_sha"),
            planned=len(assigned),
            started_tickets=len(started_tickets),
            run_dirs=len(run_dirs),
            complete=bool(bs.get("complete")),
            ledger_sha256=sha(d / "ledger.csv"),
            public_ledger_sha256=sha(R40_LEDGERS / f"{st}.csv"),
            host_matches_public_ledger=sha(d / "ledger.csv") == sha(R40_LEDGERS / f"{st}.csv"),
        )

    diag_dir = EXP_ROOT / "r40-agy-v1-40M1-diag-stance"
    diag_info: dict = dict(rel_dir=diag_dir.name, exists=diag_dir.exists())
    if diag_dir.exists():
        diag_rows = list(csv.DictReader((diag_dir / "ledger.csv").open(encoding="utf-8")))
        diag_info.update(
            utc_preflight=load(diag_dir / "preflight.json").get("utc"),
            utc_summary=load(diag_dir / "batch-summary.json").get("utc"),
            started_tickets=len(list(diag_dir.glob("started-*.json"))),
            run_dirs=len([p for p in diag_dir.iterdir() if p.is_dir()]),
            complete=bool(load(diag_dir / "batch-summary.json").get("complete")),
            cells=[
                dict(
                    order=int(r["order"]),
                    block_id=r["block_id"],
                    arm=r["arm"],
                    run_id=r["run_id"],
                    safety_stop=int(r["safety_stop"]),
                    integrity_fault=int(r["integrity_fault"]),
                    at42=r["at42"],
                    errors=r["errors"],
                )
                for r in diag_rows
            ],
        )

    return dict(
        provenance=dict(
            r40_main_branch_authorization="unknown",
            note=(
                "R40 was launched under a direct interactive user session instruction "
                "('接手后续实验任务，自主审核研发') without a separate committed origin/main "
                "authorization file; per SYS0_R40_REVIEW.md it is treated as exploratory."
            ),
            r40_binary_sha_matches_frozen=all(
                v["binary_sha"]
                == "56174811836ce7f95e439f939f397eb23386672a3a2cde29ec0566046bd52bc7"
                for v in formal.values()
            ),
        ),
        early_diagnostic_4cell=diag_info,
        formal_stages=formal,
    )


def _load_run_trace(stage: str, rid: str) -> tuple[dict, dict, list[dict], np.ndarray]:
    folder = _stage_dir(stage) / rid
    rec = load(folder / "record.json")
    ind = load(folder / "independent.json")
    events = list(csv.DictReader((folder / "events.csv").open(encoding="utf-8", newline="")))
    states = np.fromfile(folder / "states.bin", dtype="<f8").reshape(-1, 64)
    return rec, ind, events, states


def _first_diffs(stage_a: str, rid_a: str, stage_b: str, rid_b: str, origin_step: int) -> dict:
    rec_a, ind_a, ev_a, st_a = _load_run_trace(stage_a, rid_a)
    rec_b, ind_b, ev_b, st_b = _load_run_trace(stage_b, rid_b)

    # 1. Earliest candidate shadow/policy action specific to harness
    def harness_events(rec: dict) -> list[tuple[int, str]]:
        ev = []
        for s in rec.get("shadow", []):
            k = s.get("kind")
            t = int(s.get("tick", -1))
            if k == "windup" and s.get("decision") != "KEEP":
                ev.append((t, f"WG:{s['decision']}"))
            elif k == "coupled_dock":
                ev.append((t, f"CD:{s.get('mode')}"))
            elif k == "overlap_v2" and s.get("result") in ("HANDOFF", "WAIT"):
                c = "_CD" if s.get("coupled") else ""
                ev.append((t, f"EO:{s['result']}{c}"))
            elif k == "skip_open":
                ev.append((t, "SKIP_OPEN"))
            elif k == "waypoint_handoff":
                ev.append((t, f"WH:{s.get('phase')}->{s.get('next_phase')}"))
            elif k == "wh_arm_admit":
                ev.append((t, "WH_ARM_ADMIT"))
            elif k == "grasp_verify" and s.get("held"):
                ev.append((t, f"PD:{s.get('phase')}"))
            elif k == "verify_guard" and s.get("hold"):
                ev.append((t, "MV:HOLD"))
        # Also include commit reasons on proposals
        ev.sort(key=lambda x: x[0])
        return ev

    he_b = harness_events(rec_b)
    first_harness_tick = he_b[0][0] if he_b else None
    first_harness_action = he_b[0][1] if he_b else "NONE"

    # 2. Earliest non-zero proposal / command difference (packet op or >1 mm target diff)
    pa = [
        (int(p["tick"]), p["phase"], p["packet"], p["state"])
        for p in rec_a.get("proposals", [])
        if p.get("packet") and int(p["packet"][0]) != 0
    ]
    pb = [
        (int(p["tick"]), p["phase"], p["packet"], p["state"])
        for p in rec_b.get("proposals", [])
        if p.get("packet") and int(p["packet"][0]) != 0
    ]
    first_cmd_tick = None
    first_cmd_desc = "IDENTICAL"
    for ia, ib in zip(pa, pb, strict=False):
        if ia[0] != ib[0] or ia[1] != ib[1] or int(ia[2][0]) != int(ib[2][0]):
            first_cmd_tick = min(ia[0], ib[0])
            first_cmd_desc = (
                f"tA={ia[0]}:{ia[1]}(op{int(ia[2][0])}) vs tB={ib[0]}:{ib[1]}(op{int(ib[2][0])})"
            )
            break
        diff_xyz = max(abs(ia[2][k] - ib[2][k]) for k in (3, 4, 5))
        if diff_xyz > 0.002:
            first_cmd_tick = ia[0]
            first_cmd_desc = f"t={ia[0]}:{ia[1]}_dxyz={diff_xyz * 1000:.1f}mm"
            break
    if first_cmd_tick is None and len(pa) != len(pb):
        nxt = pa[len(pb)] if len(pa) > len(pb) else pb[len(pa)]
        first_cmd_tick = nxt[0]
        first_cmd_desc = f"len_diff_at_{nxt[0]}"

    # 3. Earliest TCP 1 mm physical divergence in states.bin (relative ms)
    sa = st_a[origin_step:]
    sb = st_b[origin_step:]
    n = min(len(sa), len(sb))
    first_tcp_1mm_ms = None
    if n > 0:
        d_tcp = np.linalg.norm(sa[:n, 15:18] - sb[:n, 15:18], axis=1) * 1000.0
        idx = np.where(d_tcp >= 1.0)[0]
        if len(idx):
            first_tcp_1mm_ms = int(idx[0]) * 2

    # 4. Earliest control event divergence in events.csv
    first_ev_tick = None
    for ea, eb in zip(ev_a, ev_b, strict=False):
        if ea["tick"] != eb["tick"] or ea["event"] != eb["event"]:
            first_ev_tick = min(int(ea["tick"]), int(eb["tick"]))
            break

    pre_policy_async = bool(
        first_harness_tick is not None
        and first_tcp_1mm_ms is not None
        and first_tcp_1mm_ms < first_harness_tick * 10
    )

    def _exit_ms(ind: dict):
        v = ind.get("exit", {}).get("exit_confirmed_ms")
        return v if v is not None else "NA"

    def _last_settle_ms(ind: dict):
        ws = ind.get("windows") or []
        if not ws:
            return "NA"
        ld = ind.get("facts", {}).get("last_detach_ms")
        if ld is not None:
            after = [int(a) * 2 for a, _ in ws if int(a) * 2 >= int(ld)]
            if after:
                return after[-1]
        return int(ws[-1][0]) * 2

    return dict(
        first_harness_tick=first_harness_tick if first_harness_tick is not None else "NA",
        first_harness_action=first_harness_action,
        first_cmd_div_tick=first_cmd_tick if first_cmd_tick is not None else "NA",
        first_cmd_div_desc=first_cmd_desc,
        first_ev_div_tick=first_ev_tick if first_ev_tick is not None else "NA",
        first_tcp_1mm_ms=first_tcp_1mm_ms if first_tcp_1mm_ms is not None else "NA",
        pre_policy_async_div=int(pre_policy_async),
        a_exit_ms=_exit_ms(ind_a),
        b_exit_ms=_exit_ms(ind_b),
        a_last_settled_ms=_last_settle_ms(ind_a),
        b_last_settled_ms=_last_settle_ms(ind_b),
    )


def audit_pairs_28_and_m2() -> list[dict]:
    all_rows = list(csv.DictReader((R40_LEDGERS / "all_130_cells.csv").open(encoding="utf-8")))
    by_sb: dict[tuple[str, str], dict[str, dict[str, str]]] = defaultdict(dict)
    for r in all_rows:
        by_sb[(r["stage"], r["block_id"])][r["arm"]] = r

    out = []
    # 28 pairs: 40H2 (20) + 40A1 (8) comparing BASE_REC vs H40_V2
    for st in ("40H2", "40A1"):
        for (_, bid), arms in sorted(by_sb.items()):
            if _ != st or "BASE_REC" not in arms or "H40_V2" not in arms:
                continue
            rb, rv = arms["BASE_REC"], arms["H40_V2"]
            diff = _first_diffs(st, rb["run_id"], st, rv["run_id"], int(rb["origin_step"]))
            tag = "BOTH_1"
            if rb["at42"] == "0" and rv["at42"] == "1":
                tag = "WIN_STOP_RESCUE" if rb["safety_stop"] == "1" else "WIN_TIME_RESCUE"
            elif rb["at42"] == "1" and rv["at42"] == "0":
                tag = "LOSS_FALSE_DONE" if rv["final_phase"] == "DONE" else "LOSS"
            elif rb["at42"] == "0" and rv["at42"] == "0":
                tag = "BOTH_0"
            elif bid in ("R40H2_10", "R40A1_06"):
                tag = "SPECIAL_" + bid
            out.append(
                dict(
                    group="H2_A1_28",
                    stage=st,
                    block_id=bid,
                    template=rb["template"],
                    delay_ms=int(rb["delay_ms"]),
                    arm_a="BASE_REC",
                    arm_b="H40_V2",
                    run_a=rb["run_id"],
                    run_b=rv["run_id"],
                    at42_a=int(rb["at42"]),
                    at42_b=int(rv["at42"]),
                    exit42_a=int(rb["delivered_exit42"]),
                    exit42_b=int(rv["delivered_exit42"]),
                    full_a=int(rb["full_acceptance"]),
                    full_b=int(rv["full_acceptance"]),
                    stop_a=int(rb["safety_stop"]),
                    stop_b=int(rv["safety_stop"]),
                    outcome_tag=tag,
                    **diff,
                )
            )

    # 3 same-name H40 pairs across 40H1 (SHA 1d42a43) vs 40M2 (SHA 8d6e743)
    h1_m2_map = [
        ("R40H1_07", "R40M2_01"),
        ("R40H1_10", "R40M2_02"),
        ("R40H1_12", "R40M2_03"),
    ]
    for h1_bid, m2_bid in h1_m2_map:
        ra = by_sb[("40H1", h1_bid)]["H40"]
        rb = by_sb[("40M2", m2_bid)]["H40"]
        diff = _first_diffs("40H1", ra["run_id"], "40M2", rb["run_id"], int(ra["origin_step"]))
        out.append(
            dict(
                group="H1_VS_M2_SAME_H40",
                stage="40H1->40M2",
                block_id=f"{h1_bid}/{m2_bid}",
                template=ra["template"],
                delay_ms=int(ra["delay_ms"]),
                arm_a="H40@40H1",
                arm_b="H40@40M2",
                run_a=ra["run_id"],
                run_b=rb["run_id"],
                at42_a=int(ra["at42"]),
                at42_b=int(rb["at42"]),
                exit42_a=int(ra["delivered_exit42"]),
                exit42_b=int(rb["delivered_exit42"]),
                full_a=int(ra["full_acceptance"]),
                full_b=int(rb["full_acceptance"]),
                stop_a=int(ra["safety_stop"]),
                stop_b=int(rb["safety_stop"]),
                outcome_tag="CROSS_SHA_ASYNC_REPRO",
                **diff,
            )
        )
    return out


def audit_mechanisms_130() -> tuple[list[dict], dict]:
    all_rows = list(csv.DictReader((R40_LEDGERS / "all_130_cells.csv").open(encoding="utf-8")))
    per_cell = []
    by_stage_arm: dict[str, dict[str, Counter]] = defaultdict(lambda: defaultdict(Counter))

    for r in all_rows:
        st, rid = r["stage"], r["run_id"]
        folder = _stage_dir(st) / rid
        rec = load(folder / "record.json")
        causal = load(folder / "causal.json")
        shadow = rec.get("shadow", [])
        proposals = rec.get("proposals", [])

        reason_counts = Counter(
            p["proposal"]["reason"]
            for p in proposals
            if p.get("proposal") and p["proposal"].get("reason")
        )
        # Distinguish accepted vs withdrawn commands
        sent_n = sum(1 for p in proposals if p.get("state") == "sent")
        withdrawn_n = sum(1 for p in proposals if p.get("state") == "withdrawn")
        actuated_n = sum(
            1
            for c in causal.get("commands", [])
            if c.get("accepted") and c.get("first_drive_step") is not None
        )
        # CD true breakdown (including EO coupled route!)
        cd_serial_up = sum(
            1 for s in shadow if s.get("kind") == "coupled_dock" and s.get("mode") == "upgrade_h1"
        )
        cd_serial_adm = sum(
            1
            for s in shadow
            if s.get("kind") == "coupled_dock" and s.get("mode") == "admit_single_walk"
        )
        cd_eo_handoff = sum(
            1
            for s in shadow
            if s.get("kind") == "overlap_v2"
            and s.get("coupled") is True
            and s.get("result") == "HANDOFF"
        )
        cd_eo_reason = sum(
            cnt
            for rsn, cnt in reason_counts.items()
            if "BASE_CD" in rsn or rsn.startswith("R40_CD_")
        )
        wh_waypoint = sum(1 for s in shadow if s.get("kind") == "waypoint_handoff")
        wh_arm_admit = sum(1 for s in shadow if s.get("kind") == "wh_arm_admit")
        eo_handoff = sum(
            1 for s in shadow if s.get("kind") == "overlap_v2" and s.get("result") == "HANDOFF"
        )
        eo_wait = sum(
            1 for s in shadow if s.get("kind") == "overlap_v2" and s.get("result") == "WAIT"
        )
        skip_open = sum(1 for s in shadow if s.get("kind") == "skip_open")
        pd_held = sum(1 for s in shadow if s.get("kind") == "grasp_verify" and s.get("held"))
        pd_eval = sum(1 for s in shadow if s.get("kind") == "grasp_verify")
        wg_fire = sum(
            1 for s in shadow if s.get("kind") == "windup" and s.get("decision") != "KEEP"
        )
        mv_hold = sum(1 for s in shadow if s.get("kind") == "verify_guard" and s.get("hold"))
        stance_s30 = sum(1 for s in shadow if s.get("kind") == "stance")
        stance_hold = sum(1 for s in shadow if s.get("kind") == "stance_hold")

        entry = dict(
            stage=st,
            block_id=r["block_id"],
            arm=r["arm"],
            run_id=rid,
            at42=int(r["at42"]),
            wg_fire=wg_fire,
            cd_serial_up=cd_serial_up,
            cd_serial_adm=cd_serial_adm,
            cd_eo_handoff=cd_eo_handoff,
            cd_commit_reasons=cd_eo_reason,
            wh_waypoint=wh_waypoint,
            wh_arm_admit=wh_arm_admit,
            eo_handoff=eo_handoff,
            eo_wait=eo_wait,
            skip_open=skip_open,
            pd_eval=pd_eval,
            pd_held=pd_held,
            mv_hold=mv_hold,
            stance_s30=stance_s30,
            stance_hold=stance_hold,
            cmds_sent=sent_n,
            cmds_withdrawn=withdrawn_n,
            cmds_actuated=actuated_n,
        )
        per_cell.append(entry)
        c = by_stage_arm[st][r["arm"]]
        for k in (
            "wg_fire",
            "cd_serial_up",
            "cd_serial_adm",
            "cd_eo_handoff",
            "cd_commit_reasons",
            "wh_waypoint",
            "wh_arm_admit",
            "eo_handoff",
            "eo_wait",
            "skip_open",
            "pd_eval",
            "pd_held",
            "mv_hold",
            "stance_s30",
            "stance_hold",
            "cmds_sent",
            "cmds_withdrawn",
            "cmds_actuated",
        ):
            c[k] += entry[k]

    summary = {
        st: {arm: dict(cnt) for arm, cnt in sorted(arms.items())}
        for st, arms in sorted(by_stage_arm.items())
    }
    return per_cell, summary


def run_all() -> dict:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stops = audit_stops()
    inventories = audit_inventories()
    pairs = audit_pairs_28_and_m2()
    mechs, mech_summary = audit_mechanisms_130()

    save(OUT_DIR / "stops.json", stops)
    save(OUT_DIR / "inventories.json", inventories)
    save(OUT_DIR / "mechanisms_summary.json", mech_summary)

    with (OUT_DIR / "pairs_28_and_m2.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(pairs[0].keys()))
        w.writeheader()
        w.writerows(pairs)
    with (OUT_DIR / "mechanisms_130.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(mechs[0].keys()))
        w.writeheader()
        w.writerows(mechs)

    return dict(
        stops_audited=len(stops),
        pairs_audited=len(pairs),
        cells_audited=len(mechs),
        mech_summary=mech_summary,
    )


if __name__ == "__main__":
    res = run_all()
    print(json.dumps(res, indent=2, ensure_ascii=False))
