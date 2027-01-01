"""Generate deterministic locked R45 block matrices (M=96x3, T=20x3, D=16x4; 412 max cells).

Zero seed collisions with all prior R41/R42/R43/R44 experiments. Writes LF CSVs:
  - research/r45/blocks_m.csv (96 fresh SL blocks x 3 arms [V, V_Cap2, V_DS] = 288 cells:
    2 delays x 4 relative_rl_phases x 6 arm permutations x 2 replicates)
  - research/r45/blocks_t.csv (20 fresh nominal blocks x 3 arms [V, V_Cap2, V_DS] = 60 cells:
    5 templates [F1, F2, F3, F4, F6] x 2 delays x 2 replicates)
  - research/r45/states_d.csv (16 historical R44 G2 V states x 4 arms [V, V_Cap2, V_DS, V_DS_Ratio]
    = 64 cells; 8 at 0 ms + 8 at 40 ms across stalled_at42_0, stalled_at42_1, moving_n3, normal_n2)
"""

from __future__ import annotations

import csv
import hashlib
import itertools
import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = Path(__file__).resolve().parent
EXP = Path.home() / "rua-experiments"

# Exact 16 Stage D historical R44 G2 V states (all verified 0 multi-pkt & 0 in-flight across fork)
D_SPEC: list[tuple[str, str, str, str]] = [
    # (d_id, r44_g2_block_id, stratum, role_note)
    # --- 0 ms delay (8 states) ---
    ("R45_D_01", "R44_G2_018", "stalled_at42_0", "k3_cliff_rescue"),
    ("R45_D_02", "R44_G2_036", "stalled_at42_0", "k2_partial_stiction_ratio_diverge"),
    ("R45_D_03", "R44_G2_057", "stalled_at42_0", "k2_early_stall"),
    ("R45_D_04", "R44_G2_041", "stalled_at42_1", "bounce_back_counterexample"),
    ("R45_D_05", "R44_G2_109", "stalled_at42_1", "bounce_back_j1_guard"),
    ("R45_D_06", "R44_G2_019", "moving_n3", "moving_n3_cap2_vs_ds"),
    ("R45_D_07", "R44_G2_091", "moving_n3", "moving_n3_cap2_vs_ds"),
    ("R45_D_08", "R44_G2_005", "normal_n2", "null_control_n2"),
    # --- 40 ms delay (8 states) ---
    ("R45_D_09", "R44_G2_030", "stalled_at42_0", "k3_cliff_rescue"),
    ("R45_D_10", "R44_G2_062", "stalled_at42_0", "k3_borderline_gain_025"),
    ("R45_D_11", "R44_G2_110", "stalled_at42_0", "k2_early_stall"),
    ("R45_D_12", "R44_G2_001", "stalled_at42_1", "stalled_at42_1_j0_uplift"),
    ("R45_D_13", "R44_G2_013", "stalled_at42_1", "k2_partial_stiction_ratio_only"),
    ("R45_D_14", "R44_G2_094", "stalled_at42_1", "stalled_j1_guard"),
    ("R45_D_15", "R44_G2_047", "moving_n3", "moving_n3_cap2_vs_ds"),
    ("R45_D_16", "R44_G2_002", "normal_n2", "null_control_n2"),
]


def _prior_seeds() -> set[int]:
    seeds: set[int] = set()
    for p in ROOT.glob("research/r4*/blocks*.csv"):
        if p.parent.name == "r45":
            continue
        with p.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("vision_seed"):
                    seeds.add(int(row["vision_seed"]))
    return seeds


def _write_csv(path: Path, rows: list[dict]) -> str:
    fields = list(rows[0].keys())
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fresh_seed(rng: random.Random, used: set[int]) -> int:
    while True:
        s = rng.randrange(100_000_000, 999_999_999)
        if s not in used:
            used.add(s)
            return s


def build_m(used: set[int]) -> str:
    rng = random.Random(45_2027_0101_01)
    perms = list(itertools.permutations(("V", "V_Cap2", "V_DS")))
    assert len(perms) == 6
    raw_specs = []
    # Exact 2 delays x 4 relative_rl_phases x 6 arm permutations x 2 replicates = 96 blocks!
    for delay_ms in (0, 40):
        for rel_rl in (0, 1, 2, 3):
            for perm in perms:
                for rep in range(2):
                    shift = (-8, -6, -4, -2)[(rel_rl + rep) % 4]
                    phase = (rel_rl + 2300 + shift) % 4
                    assert (phase - 2300 - shift) % 4 == rel_rl
                    raw_specs.append((delay_ms, rel_rl, shift, phase, perm))
    assert len(raw_specs) == 96
    rng.shuffle(raw_specs)
    rows = []
    for idx, (delay_ms, rel_rl, shift, phase, perm) in enumerate(raw_specs, start=1):
        rows.append(
            dict(
                block_id=f"R45_M_{idx:03d}",
                stage="M",
                template="SL",
                xr_added_ms=delay_ms,
                phase=phase,
                shift=shift,
                relative_rl_phase=rel_rl,
                vision_seed=_fresh_seed(rng, used),
                n_arms=3,
                arm_1=perm[0],
                arm_2=perm[1],
                arm_3=perm[2],
            )
        )
    return _write_csv(OUT_DIR / "blocks_m.csv", rows)


def build_t(used: set[int]) -> str:
    rng = random.Random(45_2027_0101_02)
    perms = list(itertools.permutations(("V", "V_Cap2", "V_DS")))
    templates = ("F1", "F2", "F3", "F4", "F6")
    raw_specs = []
    k = 0
    # 5 templates x 2 delays x 2 replicates = 20 blocks
    for tmpl in templates:
        for delay_ms in (0, 40):
            for rep in range(2):
                rel_rl = (k + rep) % 4
                shift = (-8, -6, -4, -2)[k % 4]
                phase = (rel_rl + 2300 + shift) % 4
                perm = perms[k % 6]
                raw_specs.append((tmpl, delay_ms, rel_rl, shift, phase, perm))
                k += 1
    assert len(raw_specs) == 20
    rng.shuffle(raw_specs)
    rows = []
    for idx, (tmpl, delay_ms, rel_rl, shift, phase, perm) in enumerate(raw_specs, start=1):
        rows.append(
            dict(
                block_id=f"R45_T_{idx:02d}",
                stage="T",
                template=tmpl,
                xr_added_ms=delay_ms,
                phase=phase,
                shift=shift,
                relative_rl_phase=rel_rl,
                vision_seed=_fresh_seed(rng, used),
                n_arms=3,
                arm_1=perm[0],
                arm_2=perm[1],
                arm_3=perm[2],
            )
        )
    return _write_csv(OUT_DIR / "blocks_t.csv", rows)


def build_d() -> str:
    g2_ledger: dict[str, dict[str, str]] = {}
    with (ROOT / "reports/r44/ledgers/G2.csv").open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            if r["arm"] == "V":
                g2_ledger[r["block_id"]] = r

    rows = []
    for d_id, src_bid, stratum, role_note in D_SPEC:
        r = g2_ledger[src_bid]
        rid = r["run_id"]
        cdir = EXP / "r44-agy-v1-G2" / rid
        rec = json.loads((cdir / "record.json").read_text(encoding="utf-8"))
        tr = rec["policy"]["trace"]
        idxs = [i for i, (_, ph) in enumerate(tr) if ph == "REGRASP_B_DESCEND"]
        assert idxs, f"No REGRASP_B_DESCEND in {src_bid} V"
        i0 = idxs[-1]
        t_enter = int(tr[i0][0])
        t_exit = int(tr[i0 + 1][0]) if i0 + 1 < len(tr) else 4200
        fork_tick = max(1, t_enter - 1)
        d_cmds = [
            p
            for p in rec["proposals"]
            if p.get("state") == "sent"
            and p.get("phase") == "REGRASP_B_DESCEND"
            and t_enter <= int(p["tick"]) <= t_exit
        ]
        rows.append(
            dict(
                block_id=d_id,
                stage="D",
                selected_from_r44_history=1,
                source_stage="G2",
                source_block_id=src_bid,
                source_arm="V",
                source_run_id=rid,
                stratum=stratum,
                role_note=role_note,
                source_regrasp_cmds=len(d_cmds),
                source_at42=int(r["at42"]),
                source_J=int(r["J"]),
                fork_tick=fork_tick,
                template=r["template"],
                xr_added_ms=int(r["delay_ms"]),
                phase=int(r["phase"]),
                shift=int(r["shift"]),
                relative_rl_phase=int(r["relative_rl_phase"]),
                vision_seed=int(r["vision_seed"]),
                origin_step=int(r["origin_step"]),
                n_arms=4,
                arm_1="V",
                arm_2="V_Cap2",
                arm_3="V_DS",
                arm_4="V_DS_Ratio",
            )
        )
    return _write_csv(OUT_DIR / "states_d.csv", rows)


def main() -> None:
    used = _prior_seeds()
    sm = build_m(used)
    st = build_t(used)
    sd = build_d()
    print("M_SHA256:", sm)
    print("T_SHA256:", st)
    print("D_SHA256:", sd)


if __name__ == "__main__":
    main()
