"""Generate deterministic locked R44 block matrices (G1=16x4, G2=144x3, G3=20x3; 556 max cells).

Zero seed collisions with all prior R41/R42/R43 experiments. Writes LF CSVs:
  - research/r44/blocks_g1.csv  (16 historical R43 states x 4 arms = 64; selected_from_r43_history=1)
  - research/r44/blocks_g2.csv  (144 fresh SL blocks x 3 arms = 432: 2 delays x 4 RL phases x 6 perms x 3 reps)
  - research/r44/blocks_g3.csv  (20 fresh nominal blocks x 3 arms = 60: 5 templates x 2 delays x 2 reps)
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
R43_ROOT = Path.home() / "projects/rua-r43-agy"
EXP = Path.home() / "rua-experiments"

# Exact 16 G1 historical diagnostic states (4 GPT-Chat anchors + 12 fixed blocks stratified 2x4x2)
G1_SPEC: list[tuple[str, str, str, str, str]] = [
    # (g1_id, r43_stage, r43_block_id, source_arm, detach_bucket)
    ("R44_G1_01", "C", "R43_C05", "R2", "early_<39.4s"),
    ("R44_G1_02", "C", "R43_C08", "R2", "early_<39.4s"),
    ("R44_G1_03", "C", "R43_C04", "R2", "mid_39.4-40.5s"),
    ("R44_G1_04", "M", "R43_M24", "R2", "mid_39.4-40.5s"),  # Anchor
    ("R44_G1_05", "C", "R43_C21", "R2", "late_40.5-41.3s"),
    ("R44_G1_06", "C", "R43_C42", "B", "late_40.5-41.3s"),
    ("R44_G1_07", "C", "R43_C64", "R2", "edge_>=41.3s"),
    ("R44_G1_08", "M", "R43_M03", "V", "edge_>=41.3s"),
    ("R44_G1_09", "C", "R43_C01", "R2", "early_<39.4s"),
    ("R44_G1_10", "C", "R43_C62", "R2", "early_<39.4s"),  # Anchor
    ("R44_G1_11", "C", "R43_C06", "R2", "mid_39.4-40.5s"),
    ("R44_G1_12", "M", "R43_M29", "R2", "mid_39.4-40.5s"),  # Anchor
    ("R44_G1_13", "C", "R43_C50", "R2", "late_40.5-41.3s"),
    ("R44_G1_14", "C", "R43_C61", "R2", "late_40.5-41.3s"),
    ("R44_G1_15", "C", "R43_C20", "B", "edge_>=41.3s"),
    ("R44_G1_16", "C", "R43_C57", "R2", "edge_>=41.3s"),  # Anchor
]
G1_ANCHORS = {"R43_M24", "R43_M29", "R43_C57", "R43_C62"}

# Shifts mapping cleanly to all 4 relative RL phases (0, 1, 2, 3):
# origin_step = (2300 + shift) * 5 // 2 (must be divisible by 5 -> shift even),
# rel_rl = (phase - 2300 - shift) % 4 -> with shift in (-8, -6, -4, -2) and phase in (0, 1, 2, 3)
SHIFTS_BY_REL = {0: (-8, 0), 1: (-6, 3), 2: (-4, 2), 3: (-2, 1)}  # (shift, phase) -> verify below!


def _prior_seeds() -> set[int]:
    seeds: set[int] = set()
    for base in (ROOT, R43_ROOT):
        for p in base.glob("research/r4*/blocks*.csv"):
            if p.parent.name == "r44":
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


def build_g1() -> str:
    ledgers: dict[str, dict[tuple[str, str], dict[str, str]]] = {}
    for st in ("M", "C"):
        m: dict[tuple[str, str], dict[str, str]] = {}
        with (R43_ROOT / f"reports/r43/ledgers/{st}.csv").open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                m[(r["block_id"], r["arm"])] = r
        ledgers[st] = m

    rows = []
    for g1_id, st, r43_bid, src_arm, bucket in G1_SPEC:
        r = ledgers[st][(r43_bid, src_arm)]
        rid = r["run_id"]
        cdir = EXP / f"r43-agy-v1-{st}" / rid
        causal = json.loads((cdir / "causal.json").read_text(encoding="utf-8"))
        # Fork tick = last RETRACT phase entry tick minus 2 ticks (guaranteed strictly before any RT/TV diff!)
        stages = causal["replay"]["stages"]
        ret_entries = [int(t) for t, ph in stages if ph == "RETRACT"]
        assert ret_entries, f"No RETRACT entry in {r43_bid} {src_arm}"
        fork_tick = max(1, ret_entries[-1] - 2)
        rows.append(
            dict(
                block_id=g1_id,
                stage="G1",
                selected_from_r43_history=1,
                is_anchor=int(r43_bid in G1_ANCHORS),
                source_stage=st,
                source_block_id=r43_bid,
                source_arm=src_arm,
                source_run_id=rid,
                detach_bucket=bucket,
                source_last_detach_ms=r["last_detach_ms"],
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
                arm_2="V_RT",
                arm_3="V_TV_MF",
                arm_4="R2",
            )
        )
    return _write_csv(OUT_DIR / "blocks_g1.csv", rows)


def _fresh_seed(rng: random.Random, used: set[int]) -> int:
    while True:
        s = rng.randrange(100_000_000, 999_999_999)
        if s not in used:
            used.add(s)
            return s


def build_g2(used: set[int]) -> str:
    rng = random.Random(44_2026_1231_02)
    perms = list(itertools.permutations(("B", "V", "R2")))
    assert len(perms) == 6
    raw_specs = []
    # Exact 2 delays x 4 relative_rl_phases x 6 arm permutations x 3 replicates = 144 blocks!
    for delay_ms in (0, 40):
        for rel_rl in (0, 1, 2, 3):
            for perm in perms:
                for rep in range(3):
                    shift = (-8, -6, -4, -2)[(rel_rl + rep) % 4]
                    # Pick phase in {0,1,2,3} such that (phase - 2300 - shift) % 4 == rel_rl
                    phase = (rel_rl + 2300 + shift) % 4
                    assert (phase - 2300 - shift) % 4 == rel_rl
                    raw_specs.append((delay_ms, rel_rl, shift, phase, perm))
    assert len(raw_specs) == 144
    rng.shuffle(raw_specs)
    rows = []
    for idx, (delay_ms, rel_rl, shift, phase, perm) in enumerate(raw_specs, start=1):
        rows.append(
            dict(
                block_id=f"R44_G2_{idx:03d}",
                stage="G2",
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
    return _write_csv(OUT_DIR / "blocks_g2.csv", rows)


def build_g3(used: set[int]) -> str:
    rng = random.Random(44_2026_1231_03)
    perms = list(itertools.permutations(("B", "V", "R2")))
    templates = ("F1", "F2", "F3", "F4", "F6")
    raw_specs = []
    k = 0
    # 5 templates x 2 delays x 2 reps = 20 blocks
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
                block_id=f"R44_G3_{idx:02d}",
                stage="G3",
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
    return _write_csv(OUT_DIR / "blocks_g3.csv", rows)


def main() -> None:
    used = _prior_seeds()
    s1 = build_g1()
    s2 = build_g2(used)
    s3 = build_g3(used)
    print("G1_SHA256:", s1)
    print("G2_SHA256:", s2)
    print("G3_SHA256:", s3)


if __name__ == "__main__":
    main()
