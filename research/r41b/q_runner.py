"""Independent DEV runner for Stage Q (`r41b-q-v2`, 8 pairs = 16 cells, Q vs V).

Strictly isolated from sealed `r41b-agy-v1` (NEVER touches or clears
`r41b-agy-v1-STOP.json` or `r41b-agy-v1-C`!). Uses pre-locked `stage == "Q"`
rows from `research/r41b/blocks.csv` under identical frozen System0, native
protections, shared physical lock, and hard-stop discipline.
"""

from __future__ import annotations

import csv
import os
import time
from pathlib import Path

from research.r35b.b2.intake import load
from research.r37 import authority, deadline, island
from research.r37.records import check, save, sha
from research.r38 import tail
from research.r41a.runner import _git_head

from . import design, q_policy, runner

Q_CAMPAIGN = "r41b-q-v2"


def q_target() -> Path:
    return Path.home() / "rua-experiments" / f"{Q_CAMPAIGN}-Q"


def q_stop_marker() -> Path:
    return Path.home() / "rua-experiments" / f"{Q_CAMPAIGN}-STOP.json"


def expand_q() -> list[dict]:
    cells = design.expand_stage("Q")
    out: list[dict] = []
    for c in cells:
        c2 = dict(c)
        c2["campaign"] = Q_CAMPAIGN
        out.append(c2)
    return out


def run_q() -> bool:
    check(
        not q_stop_marker().exists(),
        f"Stage Q STOP active ({q_stop_marker()}); never clear STOP",
    )
    os.umask(0o077)
    proof = tail.verify_build()
    assets_expected = proof["original"]
    cells = expand_q()
    root = q_target()
    check(not root.exists(), f"Stage Q output already exists (never overwrite): {root}")

    rows_out: list[dict] = []
    stop_reason = ""
    with authority.exclusive() as fd:
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        save(root / "assigned.json", cells)
        save(
            root / "preflight.json",
            dict(
                stage="Q",
                campaign=Q_CAMPAIGN,
                parent_r41b_campaign=design.CAMPAIGN,
                parent_r41b_stop_intact=design.stop_marker().exists(),
                main_snapshot=design.MAIN_SNAPSHOT,
                parent_r41a=design.PARENT_R41A,
                exec_git_sha=_git_head(),
                blocks_sha256=design.BLOCKS_SHA256,
                utc=deadline.utc(time.time()),
                binary_sha=tail.BINARY_SHA,
                assets=assets_expected,
                n_cells=len(cells),
            ),
        )
        ok_all = True
        for c in cells:
            island.old.lock_fd(fd)
            print(
                f"[R41B-Q {c['order']:02d}/{len(cells)}] {c['block_id']} {c['template']} "
                f"delay={c['delay_ms']}ms arm={c['arm']} ...",
                flush=True,
            )
            row, proceed, halt_reason = runner.run_cell(
                fd, root, c, assets_expected, selector=q_policy.select
            )
            rec = load(root / c["run_id"] / "record.json")
            row["eo_rc_rescues"] = sum(
                1
                for s in rec.get("shadow", [])
                if s.get("kind") == "overlap_v2" and s.get("eo_rc_rescue")
            )
            rows_out.append(row)
            print(
                f"  -> at42={row['at42']} exit42={row['delivered_exit42']} "
                f"full={row['full_acceptance']} stop={row['safety_stop']} "
                f"eo={row['eo_handoffs']}(rc={row['eo_rc_rescues']}) "
                f"w={row['w_handoffs']} phase={row['final_phase']} ({row['cost_s']}s)",
                flush=True,
            )
            with (root / "ledger.csv").open("w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()))
                w.writeheader()
                w.writerows(rows_out)
            if not proceed:
                stop_reason = halt_reason
                ok_all = False
                save(
                    q_stop_marker(),
                    dict(
                        campaign=Q_CAMPAIGN,
                        stage="Q",
                        order=c["order"],
                        block_id=c["block_id"],
                        arm=c["arm"],
                        run_id=c["run_id"],
                        reason=halt_reason,
                        safety_stop=row["safety_stop"],
                        integrity_fault=row["integrity_fault"],
                        errors=row["errors"],
                        started_in_stage=len(rows_out),
                        unstarted_in_stage=len(cells) - len(rows_out),
                        utc=deadline.utc(time.time()),
                    ),
                )
                print(
                    f"  !! Stage Q HARD STOP on #{c['order']} "
                    f"({c['block_id']} {c['arm']}): {halt_reason}",
                    flush=True,
                )
                break

        save(
            root / "batch-summary.json",
            dict(
                stage="Q",
                campaign=Q_CAMPAIGN,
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
    if not run_q():
        raise SystemExit(1)
