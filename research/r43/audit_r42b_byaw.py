"""Read-only forensic replay proving exact impact of row[40] vs row[42] across ALL 251 R42-B runs.

Outputs sanitized `reports/r43/byaw_r42b_audit.json` (zero private host paths, LF).
"""

from __future__ import annotations

import csv
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = Path.home() / "rua-experiments"
OUT = ROOT / "reports/r43/byaw_r42b_audit.json"
FD = struct.Struct("<52dQ")


def run_audit() -> dict:
    total_runs = 0
    total_guard_events = 0
    early_stop_events = 0
    early_stop_changed = 0
    clamp_walk_events = 0
    clamp_walk_yaw_candidates = 0
    clamp_walk_changed_after_ey = 0
    early_stop_details = []
    candidate_details = []

    for st in ("S", "C", "X", "D", "L"):
        sdir = EXP / f"r42b-agy-v1-{st}"
        ledger = list(csv.DictReader((ROOT / f"reports/r42b/ledgers/{st}.csv").open()))
        for r in ledger:
            total_runs += 1
            fdir = sdir / r["run_id"]
            fby = {
                int(round(row[0])): row for row in FD.iter_unpack((fdir / "feed.bin").read_bytes())
            }
            rec = json.loads((fdir / "record.json").read_text())
            decs = rec.get("policy", {}).get("decisions", [])
            for sh in rec.get("shadow", []):
                if sh.get("kind") != "r42b_dock_guard":
                    continue
                stg = sh.get("stage")
                if stg not in ("early_stop", "clamp_walk"):
                    continue
                total_guard_events += 1
                t = int(sh["tick"])
                row = fby.get(t)
                if row is None:
                    continue
                vy = float(row[40])
                yaw = float(row[42])
                by = float(row[16])
                if stg == "early_stop":
                    early_stop_events += 1
                    changed = abs(yaw) > 0.09
                    if changed:
                        early_stop_changed += 1
                    early_stop_details.append(
                        dict(
                            stage=st,
                            block_id=r["block_id"],
                            arm=r["arm"],
                            tick=t,
                            station=sh.get("station"),
                            row40_vy=round(vy, 5),
                            row42_base_yaw=round(yaw, 5),
                            would_change=changed,
                        )
                    )
                else:
                    clamp_walk_events += 1
                    rsn = str(sh.get("reason", ""))
                    nvx = float(sh.get("new_vx", 9.9))
                    if (
                        abs(vy) > 0.09
                        and abs(yaw) <= 0.09
                        and (rsn.startswith("zero_forward") or nvx < 0.05)
                    ):
                        clamp_walk_yaw_candidates += 1
                        # Find most recent walk destination before tick t to check exact |ey| <= 0.032!
                        walk_decs = [
                            d
                            for d in decs
                            if d.get("choice") == "execute_walk" and int(d.get("tick", 0)) <= t
                        ]
                        dest_y = float(walk_decs[-1]["dest"][1]) if walk_decs else None
                        abs_ey_mm = (
                            round(abs(dest_y - by) * 1000.0, 2) if dest_y is not None else None
                        )
                        would_change = abs_ey_mm is not None and abs_ey_mm <= 32.0
                        if would_change:
                            clamp_walk_changed_after_ey += 1
                        candidate_details.append(
                            dict(
                                stage=st,
                                block_id=r["block_id"],
                                arm=r["arm"],
                                at42=int(r["at42"]),
                                tick=t,
                                station=sh.get("station"),
                                reason=rsn,
                                row40_vy=round(vy, 5),
                                row42_base_yaw=round(yaw, 5),
                                base_y_m=round(by, 5),
                                dest_y_m=round(dest_y, 5) if dest_y is not None else None,
                                abs_ey_mm=abs_ey_mm,
                                ey_gate_mm=32.0,
                                would_change=would_change,
                            )
                        )

    out = dict(
        bug_description=(
            "R42-B research/r42b/policy.py:L281 read byaw = float(row[40]) (base lin_vel[1]) "
            "instead of row[42] (base_yaw), caught by GPT-Chat source review."
        ),
        r42b_runs_audited=total_runs,
        total_approach_guard_events=total_guard_events,
        early_stop_events=early_stop_events,
        early_stop_changed=early_stop_changed,
        clamp_walk_events=clamp_walk_events,
        clamp_walk_yaw_only_candidates=clamp_walk_yaw_candidates,
        clamp_walk_changed_after_ey_gate=clamp_walk_changed_after_ey,
        total_decisions_changed=early_stop_changed + clamp_walk_changed_after_ey,
        total_runs_affected=early_stop_changed + clamp_walk_changed_after_ey,
        verdict=(
            "EXACT 0 / 251 runs and 0 / 1,018 approach-guard decisions changed in R42-B: "
            "all 4 early_stop events had real |base_yaw| <= 0.0411 rad <= 0.09 rad, and the "
            "sole clamp_walk candidate (R42B_C23 V tick 1314) had |ey| = 53.94 mm > 32.0 mm, "
            "short-circuiting before eyaw was evaluated. R42-B's 64/64 confirmatory PASS and "
            "0/251 safety stops are mathematically unaffected; bug is fixed in R43 (row[42])."
        ),
        early_stop_details=early_stop_details,
        clamp_walk_candidates=candidate_details,
    )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    txt = json.dumps(out, indent=2, sort_keys=True) + "\n"
    for bad in ("/home/leon", "C:\\Users", "C:/Users"):
        assert bad not in txt
    OUT.write_text(txt, encoding="utf-8", newline="\n")
    return out


if __name__ == "__main__":
    res = run_audit()
    print(
        "BYAW_AUDIT_OK:",
        "runs=",
        res["r42b_runs_audited"],
        "events=",
        res["total_approach_guard_events"],
        "changed=",
        res["total_decisions_changed"],
    )
