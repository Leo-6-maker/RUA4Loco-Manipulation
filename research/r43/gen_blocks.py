"""Deterministic generator for disjoint R43 blocks.csv (132 pairs / 264 cells).

Guarantees 0 overlap with EVERY historical vision_seed in `research/` and `reports/`.
Stages:
  - Y (8 pairs = 16 cells): non-G1 wrist-yaw ±0.05 rad diagnostic (Y0 vs Y1, F1, balanced sign/delay/order)
  - S (8 pairs = 16 cells): SL safety & mechanism gate (V vs R, 4x0ms + 4x40ms, includes C51/A03/C40 stress configs)
  - M (32 pairs = 64 cells): SL marginal ablation (V vs R, 16x0ms + 16x40ms, balanced rel_rl_phase & order)
  - C (64 pairs = 128 cells): SL confirmatory primary test (B vs R, 32x0ms + 32x40ms, balanced rel_rl_phase & order)
  - X (20 pairs = 40 cells): Regular-template transfer check (B vs R, F1/F2/F3/F4/F6 x 4 pairs each)
"""

from __future__ import annotations

import csv
import hashlib
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_PATH = Path(__file__).resolve().parent / "blocks.csv"


def collect_historical_seeds() -> set[int]:
    used: set[int] = set()
    for base in (ROOT / "research", ROOT / "reports"):
        if not base.is_dir():
            continue
        for p in base.rglob("*.csv"):
            if p.resolve() == OUT_PATH.resolve():
                continue
            try:
                with p.open(encoding="utf-8", newline="") as fh:
                    reader = csv.DictReader(fh)
                    if not reader.fieldnames or "vision_seed" not in reader.fieldnames:
                        continue
                    for r in reader:
                        val = r.get("vision_seed", "").strip()
                        if val.isdigit():
                            used.add(int(val))
            except Exception:
                continue
    return used


def _valid_phase_shift(rng: random.Random, target_rel_rl: int) -> tuple[int, int]:
    # origin_step = (2300 + shift) * 5 // 2 requires shift even and in [-40, 40]
    # (phase - 2300 - shift) % 4 == target_rel_rl
    shifts = [s for s in range(-40, 42, 2)]
    rng.shuffle(shifts)
    for sh in shifts:
        ph = (target_rel_rl + 2300 + sh) % 4
        if ((2300 + sh) * 5) % 2 == 0 and (ph - 2300 - sh) % 4 == target_rel_rl:
            return ph, sh
    raise RuntimeError("failed to find valid phase/shift")


def generate() -> str:
    hist = collect_historical_seeds()
    rng = random.Random(2026123143)
    seen = set(hist)

    def next_seed() -> int:
        while True:
            s = rng.randint(100_000_000, 1_999_999_999)
            if s not in seen:
                seen.add(s)
                return s

    rows: list[dict[str, object]] = []

    # 1. Stage Y: 8 pairs (Y0 vs Y1), F1, balanced delay {0,40} x yaw_sign {-1,+1} x first_arm {Y0,Y1}
    y_specs = [(d, ys, fa) for d in (0, 40) for ys in (-1, 1) for fa in ("Y0", "Y1")]
    rng.shuffle(y_specs)
    for i, (delay_ms, yaw_sign, first_arm) in enumerate(y_specs, start=1):
        rel_rl = (i - 1) % 4
        ph, sh = _valid_phase_shift(rng, rel_rl)
        arm_1, arm_2 = (first_arm, "Y1" if first_arm == "Y0" else "Y0")
        rows.append(
            dict(
                stage="Y",
                block_id=f"R43_Y{i:02d}",
                template="F1",
                xr_added_ms=delay_ms,
                phase=ph,
                shift=sh,
                relative_rl_phase=rel_rl,
                vision_seed=next_seed(),
                n_arms=2,
                arm_1=arm_1,
                arm_2=arm_2,
                yaw_sign=yaw_sign,
            )
        )

    # 2. Stage S: 8 SL pairs (V vs R), 4x0ms + 4x40ms; first 3 preserve C51/A03/C40 stress geometry!
    s_stress = [
        (40, 3, 30, 1, "V", "R"),  # C51 stress config
        (40, 2, -16, 2, "R", "V"),  # A03 stress config
        (0, 1, 0, 1, "V", "R"),  # C40 Table A crash stress config
        (0, 3, -6, 1, "R", "V"),
        (0, 2, -24, 2, "V", "R"),
        (0, 0, 12, 0, "R", "V"),
        (40, 0, -14, 2, "V", "R"),
        (40, 1, 22, 3, "R", "V"),
    ]
    for i, (delay_ms, ph, sh, _rel, arm_1, arm_2) in enumerate(s_stress, start=1):
        rel_rl = (ph - 2300 - sh) % 4
        rows.append(
            dict(
                stage="S",
                block_id=f"R43_S{i:02d}",
                template="SL",
                xr_added_ms=delay_ms,
                phase=ph,
                shift=sh,
                relative_rl_phase=rel_rl,
                vision_seed=next_seed(),
                n_arms=2,
                arm_1=arm_1,
                arm_2=arm_2,
                yaw_sign=0,
            )
        )

    # 3. Stage M: 32 SL pairs (V vs R), 16x0ms + 16x40ms, perfectly balanced across delay x rel_rl x first_arm
    m_specs = [
        (d, rl, fa) for d in (0, 40) for rl in (0, 1, 2, 3) for fa in ("V", "R") for _ in range(2)
    ]
    rng.shuffle(m_specs)
    for i, (delay_ms, rel_rl, first_arm) in enumerate(m_specs, start=1):
        ph, sh = _valid_phase_shift(rng, rel_rl)
        arm_1, arm_2 = (first_arm, "R" if first_arm == "V" else "V")
        rows.append(
            dict(
                stage="M",
                block_id=f"R43_M{i:02d}",
                template="SL",
                xr_added_ms=delay_ms,
                phase=ph,
                shift=sh,
                relative_rl_phase=rel_rl,
                vision_seed=next_seed(),
                n_arms=2,
                arm_1=arm_1,
                arm_2=arm_2,
                yaw_sign=0,
            )
        )

    # 4. Stage C: 64 SL pairs (B vs R), 32x0ms + 32x40ms, perfectly balanced across delay x rel_rl x first_arm
    c_specs = [
        (d, rl, fa) for d in (0, 40) for rl in (0, 1, 2, 3) for fa in ("B", "R") for _ in range(4)
    ]
    rng.shuffle(c_specs)
    for i, (delay_ms, rel_rl, first_arm) in enumerate(c_specs, start=1):
        ph, sh = _valid_phase_shift(rng, rel_rl)
        arm_1, arm_2 = (first_arm, "R" if first_arm == "B" else "B")
        rows.append(
            dict(
                stage="C",
                block_id=f"R43_C{i:02d}",
                template="SL",
                xr_added_ms=delay_ms,
                phase=ph,
                shift=sh,
                relative_rl_phase=rel_rl,
                vision_seed=next_seed(),
                n_arms=2,
                arm_1=arm_1,
                arm_2=arm_2,
                yaw_sign=0,
            )
        )

    # 5. Stage X: 20 regular-template pairs (B vs R), 4 pairs each of F1/F2/F3/F4/F6, balanced delay x order
    x_specs = [
        (tmpl, d, fa)
        for tmpl in ("F1", "F2", "F3", "F4", "F6")
        for d in (0, 40)
        for fa in ("B", "R")
    ]
    rng.shuffle(x_specs)
    for i, (tmpl, delay_ms, first_arm) in enumerate(x_specs, start=1):
        rel_rl = (i - 1) % 4
        ph, sh = _valid_phase_shift(rng, rel_rl)
        arm_1, arm_2 = (first_arm, "R" if first_arm == "B" else "B")
        rows.append(
            dict(
                stage="X",
                block_id=f"R43_X{i:02d}",
                template=tmpl,
                xr_added_ms=delay_ms,
                phase=ph,
                shift=sh,
                relative_rl_phase=rel_rl,
                vision_seed=next_seed(),
                n_arms=2,
                arm_1=arm_1,
                arm_2=arm_2,
                yaw_sign=0,
            )
        )

    fields = [
        "stage",
        "block_id",
        "template",
        "xr_added_ms",
        "phase",
        "shift",
        "relative_rl_phase",
        "vision_seed",
        "n_arms",
        "arm_1",
        "arm_2",
        "yaw_sign",
    ]
    with OUT_PATH.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    new_seeds = {int(r["vision_seed"]) for r in rows}
    assert len(new_seeds) == len(rows) == 132
    assert len(new_seeds & hist) == 0
    digest = hashlib.sha256(OUT_PATH.read_bytes()).hexdigest()
    print(f"HISTORICAL_SEEDS={len(hist)} NEW_SEEDS={len(new_seeds)} OVERLAP=0 SHA256={digest}")
    return digest


if __name__ == "__main__":
    generate()
